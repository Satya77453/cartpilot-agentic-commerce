"""Repair brand and model names that speech-to-text commonly mishears.

Shoppers dictate to the assistant, and browsers' speech recognition turns "Fire-Boltt" into "5 volt",
"OnePlus" into "one plus" and so on. These fixes run before search and before the agents read the message;
every change is reported so the UI and the activity log can say what was understood.
"""
from __future__ import annotations

import re

_WEARABLE = r"(?:watch|smart\s*watch|smartwatch|band|earbuds?|buds|headphones?|earphones?|speaker|neckband)"

# (pattern, replacement, condition) - condition is an optional regex the whole text must also match
ALIASES: list[tuple[str, str, str | None]] = [
    (r"\bfire[\s-]*(?:boltt?|volt|vault|bold|bolts|boult)\b", "Fire-Boltt", None),
    (r"\b(?:5|five|fiver|fair|fyre|phi?re)[\s-]*(?:boltt?|volt|vault|bold|bolts|boult)\b", "Fire-Boltt", _WEARABLE),
    (r"\bone\s*plus\b|\b1\s*plus\b", "OnePlus", None),
    (r"\breal\s+me\b", "realme", None),
    (r"\bred\s+(?:mi|me|mee)\b", "Redmi", None),
    (r"\b(?:i|eye)\s+phone\b|\beyephone\b", "iPhone", None),
    (r"\b(?:i|eye)\s+pad\b", "iPad", None),
    (r"\bmac\s+book\b", "MacBook", None),
    (r"\bsam\s+sung\b", "Samsung", None),
    (r"\bamaze\s*fit\b", "Amazfit", None),
    (r"\bj\s+b\s+l\b|\bjay\s*bee\s*el\b", "JBL", None),
    (r"\bfast\s+track\b", "Fastrack", None),
    (r"\bnoise\s+fit\b", "NoiseFit", None),
    (r"\bair\s+dopes\b", "Airdopes", None),
    (r"\bboat\s+rockers\b", "boAt Rockerz", None),
    (r"\bgalaxy\s+s\s+(\d{2})\b", r"Galaxy S\1", None),
    (r"\bwh\s*1000\s*x\s*m\s*(\d)\b", r"WH-1000XM\1", None),
    (r"\bair\s+pods\b", "AirPods", None),
    (r"\bplay\s+station\b", "PlayStation", None),
]
_COMPILED = [(re.compile(p, re.I), r, re.compile(c, re.I) if c else None) for p, r, c in ALIASES]


def fix_spoken(text: str) -> tuple[str, list[dict]]:
    """Return (repaired text, [{"heard": ..., "meant": ...}]). Text without known mishearings is unchanged."""
    out, notes = text or "", []
    for rx, repl, cond in _COMPILED:
        if cond and not cond.search(out):
            continue

        def sub(m: re.Match) -> str:
            meant = m.expand(repl)
            if re.sub(r"[\s-]", "", m.group(0)).lower() != re.sub(r"[\s-]", "", meant).lower():
                notes.append({"heard": m.group(0), "meant": meant})
            return meant
        out = rx.sub(sub, out)
    return out, notes
