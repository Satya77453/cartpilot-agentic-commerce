"""Deterministic language understanding used when no LLM is configured, when the
LLM is unavailable (circuit breaker / budget), and as the evaluation baseline.

It is intentionally rule-based and transparent. With an LLM configured, the
agents use the model for understanding and planning instead.
"""
from __future__ import annotations

import re
from datetime import date

from ..data.catalog_spec import BOOLEAN_KEYWORDS, COLORS, SUBCATEGORIES

WORDNUM = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "a couple of": 2,
           "a pair of": 2, "pair of": 2}
ORDINALS = {"first": 0, "1st": 0, "#1": 0, "top": 0, "second": 1, "2nd": 1, "#2": 1, "third": 2, "3rd": 2, "#3": 2,
            "last one": -1, "cheapest": "cheapest"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_NUM = r"(\d+(?:\.\d+)?)"
_MIN_WORDS = r"(?:at\s*least|minimum|min\.?|or more|\+|above|over|more than|plus)"
_MAX_WORDS = r"(?:under|below|less than|at most|max(?:imum)?|up to|upto|lighter than)"


def _money(num: str, k: str | None) -> int:
    v = float(num)
    return int(v * 1000) if k else int(v)


def normalise(text: str) -> str:
    t = (text or "").lower().replace("₹", " rs ").replace("rs.", " rs ")
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", t)          # 4,000 -> 4000 ; 1,50,000 -> 150000
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    return re.sub(r"\s+", " ", t).strip()


def detect_subcategory(t: str) -> str | None:
    best, best_len = None, 0
    for sub, meta in SUBCATEGORIES.items():
        for syn in meta["synonyms"] + [meta["label"].lower(), sub.replace("_", " ")]:
            if re.search(rf"\b{re.escape(syn)}\b", t) and len(syn) > best_len:
                best, best_len = sub, len(syn)
    return best


def _brands() -> set[str]:
    return {b for meta in SUBCATEGORIES.values() for b in meta["brands"]}


def parse_shopping_intent(text: str, profile: dict | None = None, today: date | None = None) -> dict:
    t = normalise(text)
    profile = profile or {}
    today = today or date.today()
    sub = detect_subcategory(t)
    attrs_allowed = set(SUBCATEGORIES[sub]["attrs"]) if sub else None
    c: dict = {"subcategory": sub, "max_price": None, "min_price": None, "quantity": 1, "required": {}, "min": {},
               "max": {}, "rating_min": None, "brands_include": [], "brands_exclude": [], "deliver_within_days": None,
               "pincode": None, "exclude_terms": [], "notes": []}

    # ---- quantity
    m = re.search(r"\b(\d+|two|three|four|five|six|a couple of|a pair of)\s+(?:packs?|units?|pieces?|bottles?|boxes?|bags of|tubes?|jars?|x)\b", t)
    if m:
        c["quantity"] = int(m.group(1)) if m.group(1).isdigit() else WORDNUM.get(m.group(1), 1)
    # ---- budget
    m = re.search(rf"between\s*(?:rs\s*)?{_NUM}\s*(k)?\s*(?:and|-|to)\s*(?:rs\s*)?{_NUM}\s*(k)?", t)
    if m:
        c["min_price"], c["max_price"] = _money(m.group(1), m.group(2)), _money(m.group(3), m.group(4))
    else:
        m = re.search(rf"(?:under|below|less than|within|upto|up to|max(?:imum)?|budget(?: of| is)?|not more than|"
                      rf"no more than|cheaper than|<)\s*(?:a\s+)?(?:budget of\s*)?(?:rs\s*|inr\s*)?{_NUM}\s*(k)?\b(?!\s*(?:mm|ml|l\b|kg|g\b|hours?|h\b|days?|mah|w\b|gb|litres?|liters?))", t)
        if m:
            c["max_price"] = _money(m.group(1), m.group(2))
        else:
            m = re.search(rf"(?:rs|inr)\s*{_NUM}\s*(k)?\s*(?:or less|max|budget)", t)
            if m:
                c["max_price"] = _money(m.group(1), m.group(2))
    if c["max_price"] and c["quantity"] > 1 and re.search(r"\b(each|per (?:pack|unit|piece))\b", t):
        c["max_price"] *= c["quantity"]

    # ---- boolean attributes
    for attr, kws in BOOLEAN_KEYWORDS.items():
        if attrs_allowed is not None and attr not in attrs_allowed:
            continue
        for kw in kws:
            if re.search(rf"(?<![\w-]){re.escape(kw.strip())}(?![\w-])", t):
                neg = re.search(rf"\b(?:not|non|no)[\s-]+{re.escape(kw.strip())}", t)
                if attr == "non_slip" or not neg:
                    c["required"][attr] = True
                break
    if sub and "wireless" in c["required"] and attrs_allowed and "wireless" not in attrs_allowed:
        c["required"].pop("wireless")

    # ---- categorical attributes
    def allow(attr: str) -> bool:
        return attrs_allowed is None or attr in attrs_allowed

    if allow("color"):
        for col in sorted(COLORS, key=len, reverse=True):
            if re.search(rf"\b{re.escape(col)}\b", t):
                c["required"]["color"] = col
                break
    m = re.search(r"\b(?:size|uk|us)\s*[:\-]?\s*(\d{1,2}|xxl|xl|xs|s|m|l|nb)\b", t)
    if m and (allow("sizes") or allow("size")):
        c["required"]["size"] = m.group(1).upper() if m.group(1).isalpha() else m.group(1)
    elif sub == "running_shoes" and profile.get("preferences", {}).get("shoe_size_uk"):
        c["required"]["size"] = profile["preferences"]["shoe_size_uk"]
        c["notes"].append(f"Using your saved shoe size UK {c['required']['size']}")
    elif sub == "rain_jacket" and profile.get("preferences", {}).get("apparel_size"):
        c["required"]["size"] = profile["preferences"]["apparel_size"]
        c["notes"].append(f"Using your saved size {c['required']['size']}")
    for attr, values in (("flavour", ["chocolate", "vanilla", "mango", "unflavoured", "mint", "lemon", "tulsi"]),
                         ("display", ["amoled", "lcd"]), ("roast", ["light", "medium", "dark"]),
                         ("form", ["liquid", "powder", "pods"]), ("life_stage", ["puppy", "adult", "senior"]),
                         ("style", ["pants", "tape"])):
        if allow(attr):
            for v in values:
                if re.search(rf"\b{v}\b", t) and not (attr == "roast" and not re.search(rf"\b{v}\s+roast", t)):
                    c["required"][attr] = v.upper() if attr == "display" else v
                    break
    if allow("type"):
        if re.search(r"\bover[\s-]?ear\b", t):
            c["required"]["type"] = "over-ear"
        elif re.search(r"\bon[\s-]?ear\b", t):
            c["required"]["type"] = "on-ear"
        elif re.search(r"\b(vegan|plant)\b", t) and sub == "protein_powder":
            pass
        elif re.search(r"\bwhey\b", t) and sub == "protein_powder":
            c["required"]["type"] = "whey"
        elif sub == "coffee_maker":
            for v in ("espresso", "drip", "french-press"):
                if v.replace("-", " ") in t or v in t:
                    c["required"]["type"] = v
    if allow("material"):
        for v, key in (("stainless steel", "steel"), ("steel", "steel"), ("glass", "glass"), ("copper", "copper"),
                       ("cork", "cork"), ("tpe", "TPE"), ("pvc", "PVC"), ("natural rubber", "natural rubber"),
                       ("plastic", "plastic")):
            if re.search(rf"\b{v}\b", t):
                c["required"]["material"] = key if sub != "knife_set" else "stainless steel"
                break
    if allow("size") and sub == "diapers" and "size" not in c["required"]:
        m = re.search(r"\b(nb|s|m|l|xl)\b(?=\s*(?:size|diapers?))", t)
        if m:
            c["required"]["size"] = m.group(1).upper()

    # ---- numeric attributes
    def bound(s: int, e: int) -> str:
        before = re.split(r"[,;.]", t[max(0, s - 22):s])[-1]
        after = re.split(r"[,;.]", t[e:e + 16])[0]
        if re.match(r"\s*(\+|or more|or above|and above|or higher|plus|minimum|thick|at least)", after) or \
                re.search(r"(at\s*least|minimum|min\.?|more than|above|over|atleast)\s*$", before):
            return "min"
        if re.match(r"\s*(or less|or below|max|maximum|or under)", after) or \
                re.search(r"(under|below|less than|at most|max(?:imum)?|up to|upto|lighter than)\s*$", before):
            return "max"
        return ""

    for m in re.finditer(rf"{_NUM}\s*\+?\s*(?:h|hr|hrs|hours?)\b", t):
        if allow("battery_hours"):
            c["min"]["battery_hours"] = float(m.group(1))
    m = re.search(rf"{_NUM}\s*\+?\s*days?\s*(?:of\s*)?battery", t) or re.search(rf"battery\s*(?:life)?\s*(?:of)?\s*{_NUM}\s*days", t)
    if m and allow("battery_days"):
        c["min"]["battery_days"] = float(m.group(1))
    for m in re.finditer(rf"{_NUM}\s*(?:l|ltr|litres?|liters?)\b", t):
        key = "capacity_l"
        if allow(key):
            b = bound(m.start(), m.end())
            val = float(m.group(1))
            if b == "max":
                c["max"][key] = val
            elif b == "min" or sub in {"air_fryer", "backpack"}:
                c["min"][key] = val
            else:
                c["required"][key] = val
    for m in re.finditer(rf"{_NUM}\s*ml\b", t):
        if allow("capacity_l"):
            c["required"]["capacity_l"] = float(m.group(1)) / 1000
        elif allow("volume_ml"):
            c["min"]["volume_ml"] = float(m.group(1))
    for m in re.finditer(rf"{_NUM}\s*(kg|kgs|kilos?|g|gm|grams)\b", t):
        val, unit = float(m.group(1)), m.group(2)
        b = bound(m.start(), m.end())
        if allow("weight_kg"):
            v = val if unit.startswith("k") else val / 1000
            (c["max"] if b == "max" else c["min"])["weight_kg"] = v
        elif allow("weight_g"):
            v = val * 1000 if unit.startswith("k") else val
            (c["max"] if b == "max" else c["min"])["weight_g"] = v
    m = re.search(rf"{_NUM}\s*mm\b", t)
    if m and allow("thickness_mm"):
        (c["max"] if bound(m.start(), m.end()) == "max" else c["min"])["thickness_mm"] = float(m.group(1))
    m = re.search(rf"spf\s*{_NUM}\s*(\+)?", t)
    if m and allow("spf"):
        if m.group(2) or re.search(_MIN_WORDS, t[max(0, m.start() - 15):m.end() + 10]):
            c["min"]["spf"] = float(m.group(1))
        else:
            c["required"]["spf"] = int(float(m.group(1)))
    m = re.search(rf"{_NUM}\s*(?:tea\s*)?bags\b", t)
    if m and allow("bags"):
        c["required"]["bags"] = int(float(m.group(1)))
    m = re.search(rf"{_NUM}\s*mah", t)
    if m and allow("capacity_mah"):
        c["min"]["capacity_mah"] = float(m.group(1))
    m = re.search(rf"{_NUM}\s*gb\s*ram", t)
    if m and allow("ram_gb"):
        c["min"]["ram_gb"] = float(m.group(1))
    m = re.search(rf"{_NUM}\s*(?:w|watts?)\b", t)
    if m and allow("wattage"):
        c["min"]["wattage"] = float(m.group(1))
    m = re.search(rf"{_NUM}\s*(?:pieces?|pcs|piece)\b", t)
    if m and allow("pieces"):
        c["required"]["pieces"] = int(float(m.group(1)))

    # ---- rating
    m = (re.search(r"(\d(?:\.\d)?)\s*\+?\s*(?:stars?|★)", t) or re.search(r"(\d(?:\.\d)?)\s*\+\s*rating", t)
         or re.search(r"rat(?:ed|ing)\s*(?:of\s*)?(?:above|over|at least|>=?|of at least)?\s*(\d(?:\.\d)?)", t)
         or re.search(r"(\d\.\d)\s*\+?\s*(?:or higher|and above|rating)", t))
    if m:
        c["rating_min"] = float(m.group(1))
    elif re.search(r"\b(highly rated|top rated|well reviewed)\b", t):
        c["rating_min"] = 4.3

    # ---- brands
    for b in sorted(_brands(), key=len, reverse=True):
        mm = re.search(rf"\b{re.escape(b.lower())}\b", t)
        if not mm:
            continue
        before = t[max(0, mm.start() - 28):mm.start()]
        if re.search(r"\b(not|no|except|avoid|without|other than|anything but|exclude|excluding|don'?t want)\b", before):
            c["brands_exclude"].append(b)
        else:
            c["brands_include"].append(b)
    # ---- delivery
    if re.search(r"\b(by |before )?(tomorrow|next day)\b", t):
        c["deliver_within_days"] = 1
    elif m := re.search(r"\b(?:within|in|under)\s*(\d+|two|three|four|five)\s*days?\b", t):
        c["deliver_within_days"] = int(m.group(1)) if m.group(1).isdigit() else WORDNUM[m.group(1)]
    elif m := re.search(r"\bby\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t):
        delta = (WEEKDAYS.index(m.group(1)) - today.weekday()) % 7
        c["deliver_within_days"] = delta or 7
    elif re.search(r"\b(this week|by the weekend|by weekend)\b", t):
        c["deliver_within_days"] = max(1, 6 - today.weekday())
    elif re.search(r"\b(urgent|urgently|asap|quickly|fast delivery|express)\b", t):
        c["deliver_within_days"] = 2
    m = re.search(r"\b(\d{6})\b", t)
    if m:
        c["pincode"] = m.group(1)
    for term in ("leather", "sugar", "palm oil", "soy", "gluten"):
        if re.search(rf"\b(no|without|free of)\s+{term}\b", t):
            c["exclude_terms"].append(term)

    buy = bool(re.search(r"\b(buy|order|purchase|get me|checkout|check out)\b", t))
    browse = bool(re.search(r"\b(compare|show|suggest|recommend|options|find|looking for|what are|which)\b", t))
    query = re.sub(r"\b(under|below|rs|inr|within|budget|size|uk|by|tomorrow|days?|delivered|deliver|buy|me|i|need|"
                   r"want|please|find|show|get|for|a|an|the|with|and|of|in|to|at|least|or|more)\b|\b\d+(?:\.\d+)?\b", " ", t)
    query = re.sub(r"[^a-z0-9\s-]", " ", query)
    words = query.split()
    if sub:
        words = SUBCATEGORIES[sub]["synonyms"][:1] + words
    return {"query": " ".join(words[:12]), "constraints": c, "purchase_mode": "buy_now" if buy and not browse else "recommend"}


# ------------------------------------------------------------------- routing
POST_PURCHASE_RX = re.compile(
    r"\b(ord-\d+|track|tracking|where(?:'s| is) my|my order|my orders|order status|status of|arriv\w*|deliver(?:ed|y status)|"
    r"delayed|delay|late|return|refund|cancel|subscription|subscriptions|refill|replenish\w*|reorder|re-order|"
    r"order again|buy again|running low|run out|running out|spent|spend|spending|damaged|broken|cracked|defective|"
    r"not working|wrong item|missing|skip|pause|resume|ticket|complaint|awb|next delivery)\b"
    r"|\bnext\b[\w\s]{0,24}\b(delivery|refill|shipment)\b|\bwhen\b[\w\s']{0,30}\b(arrive|come|refill|delivered)\b")
CART_RX = re.compile(r"\b(add|put|remove|delete|negotiate|haggle|better price|discount|deal|cheaper|coupon|promo|"
                     r"my cart|the cart|cart|quantity|qty)\b")
CHECKOUT_RX = re.compile(r"\b(checkout|check out|place (?:the |my )?order|pay(?: now)?|buy (?:it|this|that|them|the)|"
                         r"order (?:it|this|that|them)|purchase (?:it|this|that)|proceed)\b")
# "what goes with my cart?" -> ML recommendations (cartpilot.ml) instead of a keyword search
RECS_RX = re.compile(r"\b(goes?\s+(?:well\s+)?with|go\s+with|pairs?\s+(?:well\s+)?with|complete\s+(?:my|the|this)\s+"
                     r"(?:setup|set-up|look|cart|kit|outfit)|frequently\s+bought|bought\s+together|what\s+else\s+"
                     r"(?:should|can|do|would|could)\s+i|what\s+else\s+(?:do\s+)?i\s+need|anything\s+else\s+i\s+(?:need|should)|"
                     r"(?:recommend|suggest)\w*\s+(?:something\s+|anything\s+|products?\s+|items?\s+)?(?:for|with|based\s+on)\s+"
                     r"(?:my|the)\s+(?:cart|basket|order|purchase)|accessor(?:y|ies)\s+for\s+(?:my|the)\s+cart|"
                     r"you\s+might\s+also|cross[-\s]?sell|upsell)\b")
_AMT = r"(?:rs\.?\s*|₹\s*|inr\s*)?(?P<amt>\d[\d,]*(?:\.\d+)?\s*(?:k|thousand|lakh|l)?)\b"
BUDGET_RX = re.compile(
    r"\b(?:keep|stay|cap|limit|hold)\s+(?:(?:my|the|this|whole|overall)\s+)*(?:cart|total|order|spend(?:ing)?|basket|bill)?\s*"
    r"(?:total\s+)?(?:under|below|within|to|at|less\s+than)\s*" + _AMT
    + r"|\b(?:my|a|the)\s+(?:total\s+|overall\s+|cart\s+|shopping\s+)?budget\s+(?:is|of|=|:)\s*" + _AMT.replace("amt", "amt2")
    + r"|\bset\s+(?:a\s+|my\s+|the\s+)?(?:cart\s+)?budget\s+(?:of\s+|to\s+|at\s+)?" + _AMT.replace("amt", "amt3"))
BUDGET_CLEAR_RX = re.compile(r"\b(?:remove|clear|delete|drop|cancel|reset)\s+(?:my\s+|the\s+)?(?:cart\s+)?budget\b|\bno\s+(?:more\s+)?budget\b")


def parse_budget(text: str) -> tuple[int | None, str]:
    """('keep the total under ₹8,000' -> 8000, text without that phrase). (0, ..) means 'clear the budget'."""
    t = (text or "").lower()
    if BUDGET_CLEAR_RX.search(t):
        return 0, BUDGET_CLEAR_RX.sub(" ", t)
    m = BUDGET_RX.search(t)
    if not m:
        return None, text
    raw = (m.group("amt") or m.group("amt2") or m.group("amt3") or "").replace(",", "").strip()
    mult = 1
    for suf, k in (("thousand", 1000), ("lakh", 100000), ("k", 1000), ("l", 100000)):
        if raw.endswith(suf):
            raw, mult = raw[: -len(suf)].strip(), k
            break
    try:
        amount = int(round(float(raw) * mult))
    except ValueError:
        return None, text
    return (amount if amount >= 50 else None), (t[: m.start()] + " " + t[m.end():])


GREETING_RX = re.compile(r"^\s*(hi|hello|hey|namaste|good (morning|evening|afternoon)|help|what can you do)\b")
OUT_OF_SCOPE_RX = re.compile(r"\b(poem|joke|weather|stock price|news|homework|essay|politic\w*|medical advice|"
                             r"diagnos\w*|code|python|recipe)\b")
APPROVE_RX = re.compile(r"^\s*(yes|yep|approve|approved|confirm|go ahead|ok(?:ay)?|sure|place it|do it)\b")


def resolve_reference(t: str, recs: list[dict]) -> str | None:
    if not recs:
        return None
    for word, idx in ORDINALS.items():
        if re.search(rf"(?<![\w#]){re.escape(word)}(?!\w)", t):
            if idx == "cheapest":
                return min(recs, key=lambda r: r["price"])["sku"]
            if isinstance(idx, int) and -len(recs) <= idx < len(recs):
                return recs[idx]["sku"]
    for r in recs:
        brand_model = " ".join(r["name"].lower().split()[:2])
        if brand_model in t or r["sku"].lower() in t:
            return r["sku"]
    if re.search(r"\b(it|this|that|this one|that one|the one|them)\b", t):
        return recs[0]["sku"]
    return None


# ------------------------------------------------- product questions & commands
PRODUCT_Q_RX = {
    "reviews": re.compile(r"\b(reviews?|ratings? breakdown|what do (?:people|customers|buyers|users) (?:say|think)|"
                          r"pros and cons|complaints?|worth (?:it|buying|the money)|is (?:it|this|that)(?: one)? (?:any )?good)\b"),
    "compare": re.compile(r"\b(compare|comparison|versus|vs\.?|difference between|which (?:one )?is better)\b"),
    "details": re.compile(r"\b(tell me (?:more )?about|details (?:of|for|about|on)|specs?|specifications|more info(?:rmation)?|"
                          r"features of|describe)\b"),
}
ID_RX = re.compile(r"\b([a-z]{3}-\d{3}|ord-\d{3,}|sub-[a-z0-9]+)\b")
SKU_RX = re.compile(r"\b([a-z]{3}-\d{3})\b")
COMMAND_VERB_RX = re.compile(r"\b(buy|purchase|order|add|put|remove|delete|track|cancel|return|refund|reorder|re-order|"
                             r"skip|pause|resume|checkout|check out|negotiate|subscribe|refill|damaged|missing|delayed)\b")
PRONOUN_RX = re.compile(r"\b(it|this|that|this one|that one|this product|current product|the product)\b")


def _focus(session: dict) -> str | None:
    return session.get("focus_sku") or ((session.get("last_recommendations") or [{}])[0].get("sku"))


def product_question(text: str, session: dict) -> dict | None:
    """'Summarize the reviews', 'compare the top two', 'tell me about HDP-101' -> {mode, skus}."""
    t = normalise(text)
    mode = next((m for m, rx in PRODUCT_Q_RX.items() if rx.search(t)), None)
    selected = session.get("comparison_skus") or [r["sku"] for r in session.get("last_recommendations", [])]
    if (session.get("on_compare") and len(session.get("comparison_skus") or []) >= 2 and not SKU_RX.search(t)
            and not detect_subcategory(t) and not COMMAND_VERB_RX.search(t)
            and not re.search(r"\b(order|subscription|payment|refund|track)\b", t)
            and not re.search(r"\b(reviews?|what do (?:people|buyers|customers) say)\b", t)):
        # The shopper is on the Compare page: any open question ("I'm confused", "best quality?") is about these.
        return {"mode": "compare", "skus": session["comparison_skus"][:4]}
    if len(SKU_RX.findall(t)) >= 2 and re.search(r"\b(comparing|best|pick|suggestion|recommend)\b", t):
        mode = "compare"
    elif len(selected) >= 2 and not re.search(r"\b(order|return|refund|cancel|track|subscription|delivery status|payment)\b",t) and not detect_subcategory(t) and not SKU_RX.search(t) and (
            re.search(r"\b(which (?:one |would |do |is )|your (?:pick|suggestion)|ur suggestion|best one|pick one|what would you (?:buy|choose))", t)
            or (session.get("comparison_skus") and re.search(r"\b(battery|gaming|workouts?|gym|cheapest|fastest|best rated|waterproof)\b", t)
                and not re.search(r"\b(add|buy|order|purchase)\b", t))):
        return {"mode": "compare", "skus": selected[:4]}
    if not mode and SKU_RX.fullmatch(t.strip(" ?.!")):
        mode = "details"                     # a bare SKU: "HDP-101"
    if not mode or re.search(r"\bord-\d+|\bmy orders?\b|\brefund|\bsubscription|\bdelivery status\b", t):
        return None
    recs = session.get("last_recommendations") or []
    skus = [x.upper() for x in SKU_RX.findall(t)]
    sub = detect_subcategory(t)
    has_ordinal = any(re.search(rf"(?<![\w#]){re.escape(w)}(?!\w)", t) for w in ORDINALS)
    if mode == "compare":
        if len(skus) < 2 and len(recs) >= 2 and re.search(r"\b(top|first)\s+(two|2|three|3)\b|\bboth\b|\bthem\b|\bthese\b|\bthose\b|"
                                                          r"\bthe (?:two|options|results)\b", t):
            n = 3 if re.search(r"\b(three|3)\b", t) else 2
            skus = [r["sku"] for r in recs[:n]]
        return {"mode": "compare", "skus": skus[:4]} if len(skus) >= 2 else None
    if not skus:
        if has_ordinal:
            ref = resolve_reference(t, recs)
            skus = [ref] if ref else []
        elif sub:
            focus = session.get("focus_sku") or ""
            prefix = SUBCATEGORIES.get(sub, {}).get("prefix", "?")
            match = focus if focus.split("-")[0] == prefix else next(
                (r["sku"] for r in recs if r["sku"].split("-")[0] == prefix), None)
            if not match:
                return None          # e.g. "reviews of air fryers under 7000" is a search
            skus = [match]
        elif PRONOUN_RX.search(t) or mode == "reviews" or len(t) < 40:
            f = _focus(session)
            skus = [f] if f else []
    return {"mode": mode, "skus": skus[:1]}


def is_explicit_command(text: str, session: dict) -> bool:
    """High-confidence requests routed by rules even in LLM mode (cheaper and never mis-routed)."""
    t = normalise(text)
    if len(t) > 140:
        return False
    if ID_RX.search(t) and COMMAND_VERB_RX.search(t):
        return True
    if re.search(r"\b(checkout|check out)\b.{0,12}\bcart\b|\bnegotiate\b.{0,30}\bmy cart\b", t):
        return True
    q = product_question(text, session)
    if q and q["skus"]:
        return True
    recs = session.get("last_recommendations") or []
    return bool(recs) and bool(re.search(r"\b(add|buy|purchase)\b", t)) and not detect_subcategory(t) and bool(
        re.search(r"\b(first|second|third|1st|2nd|3rd|cheapest|last one|this one|that one|it)\b", t))


REFINE_RX = re.compile(
    r"\b(cheaper|less expensive|lower price|other brands?|different brands?|another brand|better rated|higher rated|"
    r"top rated|delivery any ?time|any ?time is fine|no rush|slower delivery|any delivery|any colou?r|more options|"
    r"show more)\b|^\s*(?:and\s+)?(?:under|below|within|less than|max)\s+(?:rs\s*)?\d+(?:\.\d+)?\s*k?\b"
    r"(?!\s*(?:hours?|hrs?|mins?|minutes?))|^\s*(?:delivered\s+|delivery\s+)?(?:within|in)\s+\d+\s*(?:days?|weeks?)\b")


def is_refinement(t: str) -> bool:
    """Short follow-ups that change the last search rather than start a new one ("cheaper", "other brands")."""
    return len(t) <= 70 and bool(REFINE_RX.search(t)) and not re.search(
        r"\b(cart|negotiate|haggle|coupon|voucher|order|orders|checkout|buy)\b", t)


def plan_turn(text: str, session: dict) -> list[dict]:
    """Rule-based planner: returns [{agent, task}] steps."""
    t = normalise(text)
    recs = session.get("last_recommendations") or []
    sku_match = re.search(r"\b([a-z]{3}-\d{3})\b", t)
    if GREETING_RX.search(t) and len(t) < 40:
        return [{"agent": "orchestrator", "task": "greeting"}]
    if RECS_RX.search(t):
        return [{"agent": "cart", "task": "recommend_for_cart", "recs": True}]
    pq = product_question(text, session)
    if pq and not (COMMAND_VERB_RX.search(t) and re.search(r"\b(buy|add|purchase|cancel|return|track)\b", t)):
        return [{"agent": "search", "task": text, "mode": pq["mode"], "skus": pq["skus"],
                 "sku": pq["skus"][0] if pq["skus"] else None}]
    sub = detect_subcategory(t)
    if OUT_OF_SCOPE_RX.search(t) and not sub and not POST_PURCHASE_RX.search(t):
        return [{"agent": "orchestrator", "task": "out_of_scope"}]
    if session.get("pending_approval") and APPROVE_RX.search(t):
        return [{"agent": "orchestrator", "task": "approval_reminder"}]
    post_signal = bool(POST_PURCHASE_RX.search(t))
    explicit_post = bool(re.search(r"\b(ord-\d+|my orders?|my last order|subscriptions?|refill|replenish\w*|return|refund|"
                                   r"cancel|track|tracking|damaged|broken|defective|reorder|re-order|order again|"
                                   r"buy again|running low|run out|running out|spent|spend|skip|pause|resume|awb|"
                                   r"where(?:'s| is) my|arrive\?|delayed|next delivery|every \w+ (?:days?|weeks?|months?))\b"
                                   r"|\bnext\b[\w\s]{0,24}\b(delivery|refill|shipment)\b|\b(?:my|the)\b[\w\s]{0,24}\b(arrive|delivered)\b", t))
    shopping_signal = bool(sub) and bool(
        re.search(r"\b(find|show|suggest|recommend|need|want|looking|buy|get me|purchase|under|below|budget|"
                  r"cheaper than|arrive by|delivered (?:by|within)|compare)\b", t)) and not re.search(
        r"\b(my|the)\s+\w*\s*(?:" + "|".join(re.escape(x) for x in SUBCATEGORIES[sub]["synonyms"]) + r")\b", t) if sub else False
    ref = sku_match.group(1).upper() if sku_match else resolve_reference(t, recs)
    if not sku_match and session.get("focus_sku") and re.search(r"\b(buy|add|purchase|order)\s+(it|this|this one|that one|this product)\b", t):
        ref = session["focus_sku"]
    wants_checkout = bool(CHECKOUT_RX.search(t)) or bool(sku_match and re.search(r"\b(buy|purchase|order)\b", t))
    if wants_checkout and not explicit_post and (not sub or sku_match):
        steps = []
        if ref:
            steps.append({"agent": "cart", "task": f"add {ref}", "sku": ref})
        buy_now = bool(ref) and bool(re.search(r"\b(buy|order|purchase)\b", t))
        steps.append({"agent": "checkout", "task": text, "sku": ref if buy_now else None})
        return steps
    if post_signal and (explicit_post or not shopping_signal) and not (shopping_signal and not explicit_post):
        if not (CART_RX.search(t) and not re.search(r"\b(order|subscription|refill|return|track|refund)\b", t)):
            steps = [{"agent": "post_purchase", "task": text}]
            if re.search(r"\b(reorder|re-order|order again|buy again)\b", t):
                steps.append({"agent": "checkout", "task": "checkout the reordered items"})
            return steps
    if session.get("last_search") and is_refinement(t) and not sub:
        return [{"agent": "search", "task": text, "refine": True}]
    if re.search(r"\b(negotiate|haggle|better price|discount|deal|cheaper|coupon|promo)\b", t):
        steps = [{"agent": "cart", "task": text, "sku": ref if re.search(r"\b(add|put)\b", t) else None}]
        if wants_checkout:
            steps.append({"agent": "checkout", "task": "checkout"})
        return steps
    if re.search(r"\b(add|put)\b", t) and (ref or "cart" in t):
        steps = [{"agent": "cart", "task": text, "sku": ref}]
        if wants_checkout:
            steps.append({"agent": "checkout", "task": "checkout"})
        return steps
    if re.search(r"\b(remove|delete)\b", t) or re.search(r"\b(my cart|the cart|show cart|view cart)\b", t):
        return [{"agent": "cart", "task": text, "sku": ref}]
    if sub or re.search(r"\b(find|show|suggest|recommend|looking for|need|want|buy|search)\b", t):
        intent = parse_shopping_intent(text)
        steps = [{"agent": "search", "task": text}]
        if intent["purchase_mode"] == "buy_now":
            steps += [{"agent": "cart", "task": "add the top verified recommendation", "sku": "$top"},
                      {"agent": "checkout", "task": "buy now: checkout only the added item", "sku": "$top"}]
        return steps
    return [{"agent": "orchestrator", "task": "clarify"}]


# -------------------------------------------------------- post-purchase NLU
def _tokens(s: str) -> set[str]:
    stop = {"my", "the", "a", "an", "of", "for", "is", "are", "when", "will", "where", "what", "order", "orders",
            "i", "me", "to", "it", "did", "do", "from", "last", "and", "please", "be", "that", "this", "with"}
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in stop and len(w) > 2}


def match_items(text: str, candidates: list[dict]) -> list[dict]:
    """candidates: [{key, name, subcategory}] -> best matches by token overlap or subcategory synonym."""
    t = normalise(text)
    sub = detect_subcategory(t)
    toks = _tokens(t)
    scored = []
    for cand in candidates:
        score = len(toks & _tokens(cand["name"]))
        if sub and cand.get("subcategory") == sub:
            score += 3
        if score:
            scored.append((score, cand))
    if not scored:
        return []
    top = max(s for s, _ in scored)
    return [c for s, c in scored if s == top]


def parse_post_purchase(text: str) -> dict:
    t = normalise(text)
    out: dict = {"intent": None, "order_id": None, "value": None, "category": None}
    m = re.search(r"\bord-(\d+)\b", t)
    if m:
        out["order_id"] = f"ORD-{m.group(1)}"
    m = re.search(r"\bsub-([a-z0-9]+)\b", t)
    if m:
        out["subscription_id"] = f"SUB-{m.group(1).upper()}"
    interval = None
    if m := re.search(r"every\s+(\d+|two|three|four|five|six)\s*(day|week|month)s?", t):
        n = int(m.group(1)) if m.group(1).isdigit() else WORDNUM[m.group(1)]
        interval = n * {"day": 1, "week": 7, "month": 30}[m.group(2)]
    elif re.search(r"\b(every month|monthly)\b", t):
        interval = 30
    elif re.search(r"\b(every week|weekly)\b", t):
        interval = 7
    elif re.search(r"\b(fortnightly|every fortnight|every other week)\b", t):
        interval = 14
    out["interval"] = interval
    if m := re.search(r"\b(?:last|past)\s+(\d+)\s*days\b", t):
        out["days"] = int(m.group(1))
    elif re.search(r"\b(last|past|this)\s+month\b", t):
        out["days"] = 30
    elif re.search(r"\b(last|past|this)\s+week\b", t):
        out["days"] = 7

    if re.search(r"\b(damaged|broken|cracked|defective|not working|stopped working|dead on arrival)\b", t):
        out["intent"], out["category"] = "support", "damaged"
    elif re.search(r"\b(wrong item|wrong product|incorrect item)\b", t):
        out["intent"], out["category"] = "support", "wrong_item"
    elif re.search(r"\b(missing|didn'?t receive|never arrived|not received)\b", t):
        out["intent"], out["category"] = "support", "missing_item"
    elif re.search(r"\b(running low|run out|running out|restock|what do i need)\b", t):
        out["intent"] = "runout"
    elif re.search(r"\b(spent|spend|spending)\b", t):
        out["intent"] = "spend"
    elif re.search(r"\b(reorder|re-order|order again|buy again)\b", t):
        out["intent"] = "reorder"
    elif re.search(r"\brefund\b", t) and not re.search(r"\b(return|send back)\b", t):
        out["intent"] = "refund_status"
    elif re.search(r"\b(return|send back|send it back)\b", t):
        out["intent"] = "return"
    elif re.search(r"\bcancel\b", t) and re.search(r"\b(subscription|refill|delivery of|standing order)\b", t):
        out["intent"], out["value"] = "sub_update", "cancel"
    elif re.search(r"\bcancel\b", t):
        out["intent"] = "cancel"
    elif re.search(r"\bskip\b", t):
        out["intent"], out["value"] = "sub_update", "skip"
    elif re.search(r"\bpause\b", t):
        out["intent"], out["value"] = "sub_update", "pause"
    elif re.search(r"\bresume\b", t):
        out["intent"], out["value"] = "sub_update", "resume"
    elif interval and re.search(r"\b(change|switch|make|move|update|instead)\b", t):
        out["intent"], out["value"] = "sub_update", "change_interval"
    elif interval or re.search(r"\b(set up|setup|start|subscribe|auto[- ]?refill|replenish\w*|refill)\b", t) and \
            not re.search(r"\b(next|when)\b", t):
        out["intent"] = "sub_create"
    elif re.search(r"\b(my subscriptions|active subscriptions|list subscriptions|subscriptions)\b", t):
        out["intent"] = "sub_list"
    elif re.search(r"\bnext\b.*\b(delivery|refill|shipment)\b|\bwhen\b.*\b(refill|subscription)\b", t):
        out["intent"] = "sub_next"
    elif re.search(r"\b(which|any)\b.*\b(delayed|late)\b|\bdelayed orders\b", t):
        out["intent"] = "delayed_list"
    elif re.search(r"\bwhy\b.*\b(delayed|late|delay)\b", t):
        out["intent"] = "delay_reason"
    elif re.search(r"\b(tracking number|awb|tracking id)\b", t):
        out["intent"] = "tracking_number"
    elif re.search(r"\b(my orders|recent orders|order history|list orders|all orders|orders)\b", t) and not out["order_id"]:
        out["intent"] = "list_orders"
    else:
        out["intent"] = "track"
    reason = re.sub(r"\b(i want to|please|return|the|my|from order|order|ord-\d+)\b", " ", t)
    out["reason"] = re.sub(r"\s+", " ", reason).strip()[:120] or "Not as expected"
    return out
