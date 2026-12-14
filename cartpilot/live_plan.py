"""Plan-first live mode: before the agent touches the store it proposes what it will do, in plain steps.
The shopper approves (or edits / cancels); only then does the live agent run. Rule-based, so it is instant and
costs no tokens, and it is built from the same planner and intent parser the agents use, so it matches what runs."""
from __future__ import annotations

import re

from .agents.specialists import chips
from .commerce.choice import detect_goal
from .data.catalog_spec import SUBCATEGORIES
from .llm.offline import detect_subcategory, normalise, parse_shopping_intent, plan_turn
from .trust.policy import inr

GOAL_STEP = {
    "budget": "Sort cheapest first, drop anything under 4★ or with too few ratings, keep the affordable band, rank by value",
    "value": "Compare price against trusted ratings across all matches and rank by value for money",
    "premium": "Keep only 4.3★+, rank by trusted rating",
    "top_rated": "Rank every match by rating weighted by how many buyers rated it",
}


def propose(platform, cid: str, message: str, session: dict | None) -> dict:
    session = session or {"last_recommendations": [], "history": []}
    t = normalise(message)
    customer = platform.commerce.customer(cid)
    steps: list[dict] = []
    agents = [s["agent"] for s in plan_turn(message, session)]
    writes = False

    def add(icon, text, kind="read"):
        steps.append({"icon": icon, "text": text, "kind": kind})

    if "search" in agents or (not agents and detect_subcategory(t)):
        intent = parse_shopping_intent(message, customer, platform.clock.today())
        c = intent["constraints"]
        sub = c.get("subcategory")
        label = SUBCATEGORIES.get(sub, {}).get("label", "") if sub else ""
        noise = {"friendly", "worth", "money", "budget", "cheap", "affordable", "value", "the", "for", "premium", "best", "normal"}
        words = list(dict.fromkeys(w for w in (intent["query"] or "").split() if w not in noise))
        what = " ".join(words) or label or message[:40]
        add("🔎", f"Search the store for “{what}”" + (f" in {label}" if label and label.lower() not in what else ""))
        f = [x for x in chips(c) if x.lower() not in ((label or "").lower(), (sub or "").replace("_", " "), (sub or "") + "s")]
        if f:
            add("🎛️", "Apply your filters: " + ", ".join(f))
        goal = detect_goal(message)
        add("🧮", GOAL_STEP.get(goal, "Check every match against all your requirements and rank the ones that pass"))
        add("📄", "Open the best match, check stock, delivery and what buyers say")
    if "cart" in agents:
        writes = True
        add("🛒", "Add it to your cart (skips anything already there)", "write")
        if re.search(r"negotiat|better price|discount|deal", t):
            add("🤝", "Negotiate with the seller's agent for a better price", "write")
    if "checkout" in agents:
        writes = True
        addr = next((a for a in platform.commerce.list_addresses(cid) if a.get("default")), None)
        add("💳", "Prepare checkout" + (f" to {addr.get('city') or addr.get('line1', '')}" if addr else "") +
            " with the best voucher", "write")
        add("✋", "Stop and wait for your approval. I never pay on my own", "gate")
    if "post_purchase" in agents:
        verb = next((v for v in ("return", "cancel", "track", "refund", "refill", "reorder") if v in t), "check")
        add("📦", f"Find the order and {verb} it" if verb != "check" else "Look up your orders", "write" if verb in ("return", "cancel", "refund", "refill", "reorder") else "read")
        writes = writes or verb in ("return", "cancel", "refund", "refill", "reorder")
    if not steps:
        add("💬", "Answer your question (no store actions)")
    limit = (customer.get("guardrails") or {}).get("max_order_value")
    safety = ["Payment always needs your approval" + (" with a one-time passcode above ₹10,000" if writes else "")]
    if limit:
        safety.append(f"Your per-order limit of {inr(limit)} applies")
    return {"message": message, "steps": steps, "writes": writes, "safety": safety,
            "summary": f"{len(steps)} step{'s' if len(steps) != 1 else ''}" + (" · changes your cart or orders" if writes else " · read-only")}
