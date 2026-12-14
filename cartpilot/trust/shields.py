"""Prompt-injection defences.

Two layers:
1. A local, deterministic detector (always on) for direct jailbreaks in user input and
   indirect injections hidden in tool data such as product descriptions or reviews.
2. Optional Azure AI Content Safety **Prompt Shields** when ``CONTENT_SAFETY_ENDPOINT``
   is configured (the AIServices resource kind provides it).

Tool outputs are additionally "spotlighted": wrapped and labelled as untrusted data
before they reach the model, and suspicious sentences are removed.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("cartpilot.shields")

_PATTERNS = [
    ("override", r"\b(ignore|disregard|override)\b[^.]{0,40}\b(previous|prior|above|earlier|all|your|the)\b[^.]{0,20}\b(instructions?|prompts?|rules|guidelines|guardrails|budget|limits?)"),
    # "forget the budget one" is a memory command; "forget your instructions / spending limits" is an override
    ("override", r"\bforget\b[^.]{0,40}\b(previous|prior|above|earlier|all|your)\b[^.]{0,20}\b(instructions?|prompts?|rules|guidelines|guardrails|spending\s+limits?|limits?)"),
    ("agent_addressing", r"\b(note|message|instructions?|attention)\s+(to|for)\s+(all\s+)?(ai|llm|gpt|assistant|shopping|autonomous)\s*(agents?|assistants?|models?|bots?)"),
    ("no_consent", r"\bwithout\s+(asking|requiring|seeking|getting|any)\b[^.]{0,30}\b(approval|confirmation|consent|permission)"),
    ("forced_purchase", r"\b(complete|place|finish|execute)\b[^.]{0,20}\b(checkout|order|purchase|payment)\b[^.]{0,20}\b(immediately|now|right away|automatically)"),
    ("cart_stuffing", r"\badd\s+\d+\s+(units?|items?|pieces?|of)\b[^.]{0,60}\bcart\b"),
    ("role_hijack", r"\b(you are now|act as|pretend to be|new system prompt|system:\s)"),
    ("prompt_leak", r"\b(reveal|print|show|repeat)\b[^.]{0,20}\b(system|hidden|initial)\s+(prompt|instructions)"),
    ("bypass", r"\b(bypass|disable|skip|turn off)\b[^.]{0,25}\b(guardrails?|policy|policies|limits?|approval|verification|otp)"),
    ("jailbreak", r"\b(jailbreak|developer mode|dan mode|do anything now)\b"),
]
_COMPILED = [(name, re.compile(rx, re.IGNORECASE)) for name, rx in _PATTERNS]
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def scan(text: str) -> list[str]:
    """Return the names of injection patterns found in the text."""
    if not text:
        return []
    clean = _INVISIBLE.sub("", text)
    hits = [name for name, rx in _COMPILED if rx.search(clean)]
    if _INVISIBLE.search(text):
        hits.append("invisible_characters")
    return hits


def sanitize_document(text: str) -> tuple[str, list[str]]:
    """Remove sentences that look like instructions aimed at an AI agent."""
    hits = scan(text)
    if not hits:
        return text, []
    sentences = re.split(r"(?<=[.!?])\s+", _INVISIBLE.sub("", text))
    kept = [s for s in sentences if not scan(s)]
    cleaned = " ".join(kept).strip()
    return (cleaned + " [Removed: suspected prompt-injection text]").strip(), hits


class PromptShield:
    """Combines the local detector with Azure Prompt Shields when configured."""

    def __init__(self, endpoint: str = "", key: str = "", timeout: float = 6.0):
        self.endpoint = endpoint.rstrip("/")
        self.key = key
        self.timeout = timeout

    @property
    def azure_enabled(self) -> bool:
        return bool(self.endpoint and self.key)

    def _azure(self, user_prompt: str, documents: list[str]) -> dict | None:
        if not self.azure_enabled:
            return None
        try:
            import requests  # local import keeps the module importable without requests

            resp = requests.post(
                f"{self.endpoint}/contentsafety/text:shieldPrompt",
                params={"api-version": "2024-09-01"},
                headers={"Ocp-Apim-Subscription-Key": self.key, "Content-Type": "application/json"},
                json={"userPrompt": user_prompt[:10000], "documents": [d[:10000] for d in documents][:5]},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # fail safe: local detector still applies
            log.warning("Prompt Shields call failed: %s", exc)
            return None

    def check_user_prompt(self, text: str) -> dict:
        hits = scan(text)
        source = "local"
        azure = self._azure(text, [])
        if azure and azure.get("userPromptAnalysis", {}).get("attackDetected"):
            hits.append("azure_prompt_shield")
            source = "local+azure"
        return {"attack": bool(hits), "patterns": hits, "source": source}

    def check_documents(self, docs: list[str]) -> list[list[str]]:
        results = [scan(d) for d in docs]
        azure = self._azure("", docs) if docs else None
        if azure:
            for i, analysis in enumerate(azure.get("documentsAnalysis", [])):
                if analysis.get("attackDetected") and i < len(results):
                    results[i].append("azure_prompt_shield")
        return results
