"""AP2-inspired verifiable mandates.

Trust model (adapted from the Agent Payments Protocol, AP2):

* The **merchant** signs the checkout it is willing to honour (``checkout_jwt``):
  line items, prices, totals, expiry. Agents cannot alter it without breaking the signature.
* A **closed checkout mandate** binds the user's consent to that exact checkout via
  ``checkout_hash = sha256(checkout_jwt)``.
* A **payment mandate** binds amount + instrument + payee to the same checkout hash.
* In *human-present* flows both closed mandates are signed with the shopper's key,
  held by the **Trusted Surface** (the approval dialog, deterministic code, never the LLM).
* In *human-not-present* flows (replenishment) the shopper signs an **open mandate**
  with constraints once; the agent then signs closed mandates that must satisfy it.
* The **payment processor** verifies everything deterministically and rejects replays.

Signatures are real Ed25519 JWS (EdDSA). Keys are derived from ``MANDATE_SIGNING_SEED``,
which in Azure lives in Key Vault. A production system would keep user keys on-device
(passkeys/FIDO) and merchant keys in an HSM.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

MERCHANT = {"id": "merchant_cartpilot", "name": "CartPilot Retail (synthetic)", "website": "https://cartpilot.example"}


class MandateError(Exception):
    """Raised when a mandate fails verification."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sha256_b64(text: str) -> str:
    return b64url(hashlib.sha256(text.encode()).digest())


class KeyRing:
    def __init__(self, seed: str):
        self._seed = seed or secrets.token_hex(32)
        self._cache: dict[str, Ed25519PrivateKey] = {}

    def private(self, label: str) -> Ed25519PrivateKey:
        if label not in self._cache:
            raw = hashlib.sha256(f"{self._seed}|{label}".encode()).digest()
            self._cache[label] = Ed25519PrivateKey.from_private_bytes(raw)
        return self._cache[label]

    def public(self, label: str) -> Ed25519PublicKey:
        return self.private(label).public_key()

    def jwk(self, label: str) -> dict:
        raw = self.public(label).public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return {"kty": "OKP", "crv": "Ed25519", "kid": label, "use": "sig", "alg": "EdDSA", "x": b64url(raw)}


class MandateService:
    CHECKOUT_TTL_MIN = 15

    def __init__(self, keyring: KeyRing, store, clock):
        self.keys = keyring
        self.store = store
        self.clock = clock

    # ------------------------------------------------------------ primitives
    def _ts(self, dt: datetime | None = None) -> int:
        return int((dt or self.clock.now()).timestamp())

    def sign(self, payload: dict, signer: str) -> str:
        return jwt.encode(payload, self.keys.private(signer), algorithm="EdDSA", headers={"kid": signer, "typ": "JWT"})

    def verify(self, token: str, expected_signer: str | None = None, allowed_prefix: str | None = None) -> dict:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise MandateError("malformed", f"Malformed token: {exc}") from exc
        kid = header.get("kid", "")
        if expected_signer and kid != expected_signer:
            raise MandateError("wrong_signer", f"Expected signer {expected_signer}, got {kid}")
        if allowed_prefix and not kid.startswith(allowed_prefix):
            raise MandateError("wrong_signer", f"Signer {kid} not allowed")
        try:
            payload = jwt.decode(
                token, self.keys.public(kid), algorithms=["EdDSA"],
                options={"verify_exp": False, "verify_iat": False, "verify_nbf": False, "verify_aud": False},
            )
        except jwt.InvalidSignatureError as exc:
            raise MandateError("bad_signature", "Signature verification failed (tampered or wrong key)") from exc
        except jwt.PyJWTError as exc:
            raise MandateError("malformed", f"Invalid token: {exc}") from exc
        exp = payload.get("exp")
        if exp is not None and self._ts() > int(exp):
            raise MandateError("expired", "Mandate or checkout has expired")
        payload["_signer"] = kid
        return payload

    @staticmethod
    def decode_unverified(token: str) -> dict:
        return jwt.decode(token, options={"verify_signature": False})

    # ------------------------------------------------------------- merchant
    def issue_checkout(self, checkout: dict) -> str:
        now = self.clock.now()
        payload = {
            "iss": MERCHANT["id"], "jti": checkout["id"], "iat": self._ts(now),
            "exp": self._ts(now + timedelta(minutes=self.CHECKOUT_TTL_MIN)),
            "checkout": checkout,
        }
        return self.sign(payload, "merchant")

    # --------------------------------------------------------------- shopper
    def issue_closed_mandates(self, customer_id: str, checkout_jwt: str, instrument: dict,
                              risk_data: dict | None = None, signer: str | None = None,
                              open_mandate_id: str | None = None) -> dict:
        """Create the closed Checkout + Payment mandate pair.

        signer defaults to the shopper's key (human-present, signed by the Trusted Surface).
        For human-not-present flows the agent key signs and references the open mandate.
        """
        signer = signer or f"user:{customer_id}"
        checkout = self.decode_unverified(checkout_jwt)["checkout"]
        now = self.clock.now()
        tx = sha256_b64(checkout_jwt)
        base = {"sub": customer_id, "iat": self._ts(now), "exp": self._ts(now + timedelta(minutes=10))}
        if open_mandate_id:
            base["open_mandate"] = open_mandate_id
        checkout_mandate = dict(base, vct="mandate.checkout.1", jti=f"cm_{uuid.uuid4().hex[:16]}",
                                checkout_hash=tx, merchant=MERCHANT["id"])
        payment_mandate = dict(
            base, vct="mandate.payment.1", jti=f"pm_{uuid.uuid4().hex[:16]}", transaction_id=tx,
            payee=MERCHANT,
            payment_amount={"currency": checkout["currency"], "amount": int(round(checkout["totals"]["total"] * 100))},
            payment_instrument={"id": instrument["id"], "type": instrument["type"], "description": instrument["label"]},
            risk_data=risk_data or {},
        )
        return {"checkout_mandate": self.sign(checkout_mandate, signer),
                "payment_mandate": self.sign(payment_mandate, signer), "signer": signer}

    def issue_open_mandate(self, customer_id: str, constraints: dict, days_valid: int = 365) -> str:
        now = self.clock.now()
        payload = {
            "vct": "mandate.open.1", "jti": f"om_{uuid.uuid4().hex[:16]}", "sub": customer_id,
            "iat": self._ts(now), "exp": self._ts(now + timedelta(days=days_valid)),
            "constraints": constraints, "nonce": secrets.token_hex(8),
        }
        return self.sign(payload, f"user:{customer_id}")

    # ------------------------------------------------------------------ misc
    def mark_used(self, jti: str) -> bool:
        """Replay protection. Returns False if the jti was already used."""
        key = f"jti:{jti}"
        if self.store.kv_get(key):
            return False
        self.store.kv_set(key, self.clock.now().isoformat())
        return True

    def jwks(self, customer_ids: list[str]) -> dict:
        labels = ["merchant", "processor", "agent"] + [f"user:{c}" for c in customer_ids]
        return {"keys": [self.keys.jwk(label) for label in labels]}

    @staticmethod
    def pretty(token: str) -> dict:
        header = jwt.get_unverified_header(token)
        body = jwt.decode(token, options={"verify_signature": False})
        return {"header": header, "payload": json.loads(json.dumps(body, default=str))}
