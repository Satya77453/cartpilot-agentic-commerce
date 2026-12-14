"""Demo identity: signed session tokens, roles and step-up one-time passcodes.

Production path: Microsoft Entra External ID for shoppers (with MFA / passkeys) and
Entra ID for staff; the token checks here would be replaced by JWT validation.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta


class AuthError(Exception):
    pass


class Identity:
    TOKEN_TTL_S = 8 * 3600

    def __init__(self, secret: str, store, clock, otp_ttl_min: int = 5, otp_max_attempts: int = 3):
        self.secret = (secret or secrets.token_hex(32)).encode()
        self.store = store
        self.clock = clock
        self.otp_ttl_min = otp_ttl_min
        self.otp_max_attempts = otp_max_attempts

    # -------------------------------------------------------------- sessions
    def issue_token(self, customer_id: str, role: str) -> str:
        body = {"sub": customer_id, "role": role, "exp": int(time.time()) + self.TOKEN_TTL_S,
                "sid": secrets.token_hex(6)}
        raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).rstrip(b"=")
        sig = base64.urlsafe_b64encode(hmac.new(self.secret, raw, hashlib.sha256).digest()).rstrip(b"=")
        return f"{raw.decode()}.{sig.decode()}"

    def verify_token(self, token: str) -> dict:
        try:
            raw, sig = token.split(".", 1)
        except ValueError as exc:
            raise AuthError("Malformed session token") from exc
        expected = base64.urlsafe_b64encode(hmac.new(self.secret, raw.encode(), hashlib.sha256).digest()).rstrip(b"=")
        if not hmac.compare_digest(expected.decode(), sig):
            raise AuthError("Invalid session token")
        body = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        if body["exp"] < time.time():
            raise AuthError("Session expired")
        return body

    # ------------------------------------------------------------------- otp
    def issue_otp(self, purpose: str) -> str:
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.store.kv_set(f"otp:{purpose}", {
            "hash": hashlib.sha256(code.encode()).hexdigest(),
            "expires": (self.clock.now() + timedelta(minutes=self.otp_ttl_min)).isoformat(),
            "attempts": 0,
        })
        return code

    def verify_otp(self, purpose: str, code: str) -> tuple[bool, str]:
        rec = self.store.kv_get(f"otp:{purpose}")
        if not rec:
            return False, "No passcode was issued for this approval."
        from ..store import parse_dt
        if parse_dt(rec["expires"]) < self.clock.now():
            return False, "The passcode has expired. Request a new one."
        if rec["attempts"] >= self.otp_max_attempts:
            return False, "Too many incorrect attempts. The approval is locked."
        rec["attempts"] += 1
        ok = hmac.compare_digest(rec["hash"], hashlib.sha256(str(code or "").strip().encode()).hexdigest())
        if ok:
            self.store.kv_set(f"otp:{purpose}", None)
            return True, "verified"
        self.store.kv_set(f"otp:{purpose}", rec)
        return False, f"Incorrect passcode ({self.otp_max_attempts - rec['attempts']} attempts left)."
