"""Tamper-evident, hash-chained audit ledger.

Every consequential event (policy decision, approval, payment, refund, escalation,
guardrail trigger) is appended with ``hash = sha256(prev_hash | ts | actor | action | data)``.
Editing or deleting any past row breaks the chain, which ``verify()`` detects.
"""
from __future__ import annotations

import hashlib
import json

from .privacy import redact_obj


class AuditLedger:
    def __init__(self, store, clock):
        self.store = store
        self.clock = clock
        self._lock = store._lock  # same lock order during multi-step commerce operations

    @staticmethod
    def _digest(prev_hash: str, ts: str, actor: str, action: str, data: str) -> str:
        return hashlib.sha256(f"{prev_hash}|{ts}|{actor}|{action}|{data}".encode()).hexdigest()

    def record(self, actor: str, action: str, data: dict | None = None) -> dict:
        payload = json.dumps(redact_obj(data or {}), sort_keys=True, default=str)
        with self._lock:
            prev = self.store.audit_last_hash()
            ts = self.clock.now().isoformat()
            digest = self._digest(prev, ts, actor, action, payload)
            seq = self.store.audit_append(ts, actor, action, payload, prev, digest)
        return {"seq": seq, "ts": ts, "actor": actor, "action": action, "hash": digest}

    def recent(self, limit: int = 100) -> list[dict]:
        rows = self.store.audit_rows(limit=limit)
        for r in rows:
            r["data"] = json.loads(r["data"])
        return rows

    def verify(self) -> dict:
        prev = "GENESIS"
        rows = self.store.audit_rows(ascending=True)
        for r in rows:
            expected = self._digest(prev, r["ts"], r["actor"], r["action"], r["data"])
            if r["prev_hash"] != prev or r["hash"] != expected:
                return {"ok": False, "checked": len(rows), "broken_at": r["seq"],
                        "message": f"Chain broken at entry #{r['seq']} ({r['action']})"}
            prev = r["hash"]
        return {"ok": True, "checked": len(rows), "broken_at": None, "head": prev,
                "message": f"All {len(rows)} entries verified"}
