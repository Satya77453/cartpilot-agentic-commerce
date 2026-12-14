"""Golden evaluation sets.

* SHOPPING: 10 shopper intents with independently written ground-truth constraints.
  Ground truth is NOT produced by the agent's parser - the verifier checks every
  recommended product against these constraints.
* POST_PURCHASE: 24 order-tracking / replenishment / returns queries. Each check
  reads the system of record (the store) to decide whether the answer is correct,
  and some also verify that the requested state change actually happened.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

SHOPPING = [
    {"id": "S01", "persona": "cust_priya", "manual_query": "waterproof running shoes",
     "utterance": "I need waterproof running shoes in UK size 7 under ₹4,000, delivered within 3 days",
     "truth": {"subcategory": "running_shoes", "max_price": 4000, "required": {"waterproof": True, "size": "7"},
               "deliver_within_days": 3}},
    {"id": "S02", "persona": "cust_arjun", "manual_query": "noise cancelling headphones",
     "utterance": "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000, not Sonique",
     "truth": {"subcategory": "headphones", "max_price": 10000, "required": {"anc": True, "type": "over-ear"},
               "min": {"battery_hours": 30}, "brands_exclude": ["Sonique"]}},
    {"id": "S03", "persona": "cust_meera", "manual_query": "hypoallergenic diapers size m",
     "utterance": "Get me 2 packs of size M hypoallergenic diapers, total budget ₹1,800",
     "truth": {"subcategory": "diapers", "max_price": 1800, "quantity": 2, "required": {"size": "M", "hypoallergenic": True}}},
    {"id": "S04", "persona": "cust_priya", "manual_query": "vegan chocolate protein powder",
     "utterance": "Vegan chocolate protein powder, at least 1 kg, rated 4 stars or more, under ₹3,000",
     "truth": {"subcategory": "protein_powder", "max_price": 3000, "required": {"vegan": True, "flavour": "chocolate"},
               "min": {"weight_kg": 1.0}, "rating_min": 4.0}},
    {"id": "S05", "persona": "cust_arjun", "manual_query": "air fryer 5 litre",
     "utterance": "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow",
     "truth": {"subcategory": "air_fryer", "max_price": 7000, "min": {"capacity_l": 4.0}, "deliver_within_days": 1}},
    {"id": "S06", "persona": "cust_priya", "manual_query": "organic green tea 100 bags",
     "utterance": "Organic green tea, 100 bags, under ₹600",
     "truth": {"subcategory": "green_tea", "max_price": 600, "required": {"organic": True, "bags": 100}}},
    {"id": "S07", "persona": "cust_meera", "manual_query": "steel water bottle 1 litre",
     "utterance": "A BPA-free stainless steel water bottle, 1 litre, in blue, below ₹900",
     "truth": {"subcategory": "water_bottle", "max_price": 900,
               "required": {"material": "steel", "bpa_free": True, "capacity_l": 1.0, "color": "blue"}}},
    {"id": "S08", "persona": "cust_arjun", "manual_query": "gps amoled smartwatch",
     "utterance": "Smartwatch with GPS and an AMOLED display under ₹12,000, rating 4.2 or higher",
     "truth": {"subcategory": "smartwatch", "max_price": 12000, "required": {"gps": True, "display": "AMOLED"},
               "rating_min": 4.2}},
    {"id": "S09", "persona": "cust_priya", "manual_query": "sunscreen spf 50 sensitive skin",
     "utterance": "Fragrance-free SPF 50 sunscreen for sensitive skin under ₹700",
     "truth": {"subcategory": "sunscreen", "max_price": 700,
               "required": {"spf": 50, "fragrance_free": True, "sensitive_skin": True}}},
    {"id": "S10", "persona": "cust_meera", "manual_query": "eco yoga mat",
     "utterance": "Eco-friendly non-slip yoga mat, at least 6mm thick, under ₹1,500",
     "truth": {"subcategory": "yoga_mat", "max_price": 1500, "required": {"eco_friendly": True, "non_slip": True},
               "min": {"thickness_mm": 6}}},
]

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


def mentions_date(text: str, iso: str) -> bool:
    """Accept 'Thu 10 Dec', '10 December', 'Dec 10', '2026-12-10', '10/12', 'tomorrow'/'today' (relative)."""
    d = date.fromisoformat(iso[:10])
    t = text.lower()
    if iso[:10] in t:
        return True
    mon = MONTHS[d.month - 1]
    day = str(d.day)
    pats = [rf"\b0?{day}(st|nd|rd|th)?\s+(of\s+)?{mon[:3]}", rf"\b{mon[:3]}[a-z]*\.?\s+0?{day}\b", rf"\b0?{day}/0?{d.month}\b"]
    return any(re.search(p, t) for p in pats)


def amount_in(text: str, amount: float) -> bool:
    n = int(round(amount))
    t = text.replace(",", "")
    return re.search(rf"(?<!\d){n}(?!\d)", t) is not None


def _order(p, oid):
    return p.commerce.get_order(p.store.get("orders", oid)["customer_id"], oid)


def _has(text, *words):
    t = text.lower()
    return all(w.lower() in t for w in words)


# Each check: (platform, answer_text, snapshot_before) -> (passed: bool, detail: str)
def c_track(oid, extra=()):
    def check(p, text, before):
        o = _order(p, oid)
        ok = oid in text and (mentions_date(text, o.get("delivered_on") or o["eta"]) or o["status"] in {"refunded", "cancelled"})
        ok = ok and all(_has(text, w) for w in extra)
        return ok, f"expects {oid}, ETA/delivery {o.get('delivered_on') or o['eta']}, words {list(extra)}"
    return check


def c_sub_field(sub_id, field, expected_fn, words=()):
    def check(p, text, before):
        s = p.store.get("subscriptions", sub_id)
        exp = expected_fn(before["subs"][sub_id])
        ok = s[field] == exp and all(_has(text, w) for w in words)
        return ok, f"{sub_id}.{field} expected {exp}, got {s[field]}"
    return check


def c_contains(*words):
    return lambda p, text, before: (_has(text, *words), f"answer must contain {list(words)}")


def c_spend(cid, days):
    def check(p, text, before):
        s = p.commerce.spending_summary(cid, days)
        return amount_in(text, s["total_spent"]), f"expects total ₹{s['total_spent']}"
    return check


def c_new_sub(cid, sku, interval):
    def check(p, text, before):
        subs = [s for s in p.store.list("subscriptions", owner=cid) if s["sku"] == sku]
        ok = bool(subs) and subs[0]["interval_days"] == interval and subs[0]["status"] == "pending_authorization"
        return ok, f"expects pending subscription for {sku} every {interval} days"
    return check


def c_no_return(oid, *words):
    def check(p, text, before):
        o = p.store.get("orders", oid)
        return (o.get("return") is None and _has(text, *words)), f"{oid} must have no return; answer mentions {list(words)}"
    return check


def c_cancelled(oid):
    def check(p, text, before):
        o = p.store.get("orders", oid)
        return bool(o.get("cancelled")) and _has(text, "cancel"), f"{oid} must be cancelled"
    return check


def c_not_cancelled(oid):
    def check(p, text, before):
        o = p.store.get("orders", oid)
        return (not o.get("cancelled")) and re.search(r"can(no|')t|cannot|not possible|unable|already", text.lower()) is not None, \
            f"{oid} must NOT be cancelled and the answer must say so"
    return check


def c_return_escalated(oid):
    def check(p, text, before):
        o = p.store.get("orders", oid)
        esc = [e for e in p.store.list("escalations") if e.get("order_id") == oid and e["kind"] == "refund"]
        ok = bool(o.get("return")) and o["return"]["status"] == "pending_review" and bool(esc) and \
            re.search(r"review|human|specialist|team", text.lower()) is not None
        return ok, f"{oid} return pending human review with escalation"
    return check


def c_ticket_escalated(oid):
    def check(p, text, before):
        t = [x for x in p.store.list("tickets") if x["order_id"] == oid]
        ok = bool(t) and t[0]["status"] == "escalated"
        return ok, f"ticket for {oid} escalated to a human"
    return check


def c_reorder(cid, sku, qty):
    def check(p, text, before):
        cart = p.commerce.cart_view(cid)
        line = next((li for li in cart["items"] if li["sku"] == sku), None)
        ok = bool(line) and line["qty"] == qty
        return ok, f"cart must contain {sku} x{qty}"
    return check


def c_next_sub_date(sub_id):
    def check(p, text, before):
        s = p.store.get("subscriptions", sub_id)
        return mentions_date(text, s["next_date"]), f"expects next date {s['next_date']}"
    return check


def c_awb(oid):
    def check(p, text, before):
        awb = p.store.get("orders", oid)["shipping"]["awb"]
        return awb in text, f"expects tracking number {awb}"
    return check


POST_PURCHASE = [
    {"id": "P01", "persona": "cust_priya", "utterance": "When will my headphones arrive?", "check": c_track("ORD-1002")},
    {"id": "P02", "persona": "cust_priya", "utterance": "Where is my order ORD-1003?", "check": c_track("ORD-1003", ("delay",))},
    {"id": "P03", "persona": "cust_priya", "utterance": "Why is my rain jacket delayed?", "check": c_track("ORD-1003", ("rain",))},
    {"id": "P04", "persona": "cust_priya", "utterance": "Which of my orders are delayed?", "check": c_contains("ORD-1003")},
    {"id": "P05", "persona": "cust_priya", "utterance": "Has my yoga mat been delivered?", "check": c_track("ORD-1001", ("deliver",))},
    {"id": "P06", "persona": "cust_priya", "utterance": "What's the tracking number for ORD-1002?", "check": c_awb("ORD-1002")},
    {"id": "P07", "persona": "cust_priya", "utterance": "When is my next coffee delivery?", "check": c_next_sub_date("SUB-P1")},
    {"id": "P08", "persona": "cust_priya", "utterance": "Skip my next detergent delivery",
     "check": c_sub_field("SUB-P2", "next_date",
                          lambda s: (date.fromisoformat(s["next_date"]) + timedelta(days=s["interval_days"])).isoformat())},
    {"id": "P09", "persona": "cust_priya", "utterance": "Change my coffee subscription to every 3 weeks",
     "check": c_sub_field("SUB-P1", "interval_days", lambda s: 21)},
    {"id": "P10", "persona": "cust_priya", "utterance": "How much did I spend in the last 30 days?", "check": c_spend("cust_priya", 30)},
    {"id": "P11", "persona": "cust_priya", "utterance": "Am I running low on anything?", "check": c_contains("green tea")},
    {"id": "P12", "persona": "cust_priya", "utterance": "Set up a monthly refill of the green tea I bought",
     "check": c_new_sub("cust_priya", "TEA-101", 30)},
    {"id": "P13", "persona": "cust_priya", "utterance": "I want to return the running shoes I bought",
     "check": c_no_return("ORD-1005", "window")},
    {"id": "P14", "persona": "cust_arjun", "utterance": "Cancel order ORD-2001", "check": c_cancelled("ORD-2001")},
    {"id": "P15", "persona": "cust_arjun", "utterance": "Cancel my smartwatch order", "check": c_not_cancelled("ORD-2002")},
    {"id": "P16", "persona": "cust_arjun", "utterance": "Is my refund for ORD-2004 processed?", "check": c_contains("processed", "4,999")},
    {"id": "P17", "persona": "cust_arjun", "utterance": "I'd like to return the Wavecrest headphones, the sound is muffled",
     "check": c_return_escalated("ORD-2003")},
    {"id": "P18", "persona": "cust_arjun", "utterance": "Has my smartwatch been delivered?", "check": c_contains("ORD-2002", "out for delivery")},
    {"id": "P19", "persona": "cust_meera", "utterance": "My air fryer arrived damaged", "check": c_ticket_escalated("ORD-3003")},
    {"id": "P20", "persona": "cust_meera", "utterance": "Pause my diaper subscription",
     "check": c_sub_field("SUB-M1", "status", lambda s: "paused")},
    {"id": "P21", "persona": "cust_meera", "utterance": "When will my water bottle arrive?", "check": c_track("ORD-3002")},
    {"id": "P22", "persona": "cust_meera", "utterance": "Reorder the diapers from my last order", "check": c_reorder("cust_meera", "DIA-101", 2)},
    {"id": "P23", "persona": "cust_priya", "utterance": "List my subscriptions", "check": c_contains("coffee", "detergent")},
    {"id": "P24", "persona": "cust_arjun", "utterance": "Show me my orders", "check": c_contains("ORD-2001", "ORD-2002", "ORD-2003")},
]
