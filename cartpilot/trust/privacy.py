"""PII redaction for logs, traces and the audit ledger."""
from __future__ import annotations

import re
from typing import Any

_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_PHONE = re.compile(r"(?<!\w)(\+?\d{1,3}[\s-]?)?(\d{5})[\s-]?(\d{2})(\d{3})(?!\w)")
_CARD = re.compile(r"(?<!\w)(?:\d[ -]?){9,15}(\d{4})(?!\w)")
_ID12 = re.compile(r"(?<!\w)\d{4}\s?\d{4}\s?(\d{4})(?!\w)")
_OTP = re.compile(r"(?i)\b(otp|one[- ]time (?:password|code))\D{0,12}(\d{6})\b")


def redact(text: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    text = _OTP.sub(lambda m: f"{m.group(1)} ******", text)
    text = _EMAIL.sub(lambda m: f"{m.group(1)}***@{m.group(2)}", text)
    text = _CARD.sub(lambda m: f"•••• {m.group(1)}", text)
    text = _ID12.sub(lambda m: f"•••• •••• {m.group(1)}", text)
    text = _PHONE.sub(lambda m: f"{(m.group(1) or '').strip()} ••••• •{m.group(4)}".strip(), text)
    return text


SENSITIVE_KEYS = {"token", "otp", "password", "api_key", "secret", "line1", "phone", "email"}


def redact_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in SENSITIVE_KEYS and isinstance(v, str) and v:
                out[k] = "[redacted]"
            else:
                out[k] = redact_obj(v)
        return out
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, str):
        return redact(obj)
    return obj
