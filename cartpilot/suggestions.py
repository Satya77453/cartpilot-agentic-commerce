"""Context-aware suggestion chips (like ChatGPT / Copilot follow-ups), computed from the conversation state.

They are deterministic and cost no LLM tokens. Every prompt uses a phrasing the agents handle in both LLM and
offline mode, so a chip always does what its label says. Label = what the shopper reads; prompt = what is sent.
"""
from __future__ import annotations

import re

from .data.catalog_spec import ACTIVE_PACK, SUBCATEGORIES

PERSONA_STARTERS = {
    "cust_priya": [("👟", "Waterproof running shoes, size 7, under ₹4,000, in 3 days",
                    "I need waterproof running shoes in UK size 7 under ₹4,000, delivered within 3 days"),
                   ("💪", "Vegan protein powder, 1 kg+, 4★+, under ₹3,000",
                    "Vegan chocolate protein powder, at least 1 kg, rated 4 stars or more, under ₹3,000")],
    "cust_arjun": [("🎧", "ANC over-ear headphones, 30 h battery, under ₹10,000, not Sonique",
                    "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000, not Sonique"),
                   ("⌚", "GPS smartwatch with AMOLED under ₹12,000, 4.2★+",
                    "Smartwatch with GPS and an AMOLED display under ₹12,000, rating 4.2 or higher"),
                   ("🍟", "4 L+ air fryer under ₹7,000, delivered tomorrow",
                    "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow")],
    "cust_meera": [("👶", "2 packs of size M hypoallergenic diapers, ₹1,800 total",
                    "Get me 2 packs of size M hypoallergenic diapers, total budget ₹1,800"),
                   ("💧", "1 L BPA-free steel bottle in blue under ₹900",
                    "A BPA-free stainless steel water bottle, 1 litre, in blue, below ₹900"),
                   ("🧘", "Eco-friendly non-slip yoga mat, 6 mm+, under ₹1,500",
                    "Eco-friendly non-slip yoga mat, at least 6mm thick, under ₹1,500")],
}
# Live (real-product) catalog: candidates are checked against the catalog at runtime and only
# prompts that return at least one compliant product are shown.
LIVE_PERSONA_STARTERS = {
    "cust_priya": [("⌚", "AMOLED smartwatch with SpO2 under ₹5,000", "Smartwatch with an AMOLED display and SpO2 under ₹5,000"),
                   ("👟", "Nike or Puma sneakers in size 8", "Sneakers from Nike or Puma in size 8 under ₹15,000"),
                   ("🥗", "Lunch box rated 4.5★ or higher", "Lunch box under ₹1,000 rated 4.5 or higher"),
                   ("🎧", "Wireless earbuds under ₹3,000", "Wireless earbuds under ₹3,000 rated 4 or higher"),
                   ("🎾", "Tennis racket under ₹3,000", "Tennis racket under ₹3,000")],
    "cust_arjun": [("⌚", "Calling smartwatch with AMOLED under ₹3,000",
                    "Smartwatch with Bluetooth calling and an AMOLED display under ₹3,000"),
                   ("🎧", "Noise-cancelling over-ear headphones", "Noise-cancelling over-ear headphones under ₹50,000"),
                   ("📱", "Samsung phone with AMOLED under ₹60,000", "Samsung phone with an AMOLED display under ₹60,000"),
                   ("📺", "4K smart TV under ₹40,000", "4K smart TV under ₹40,000 rated 4 or higher"),
                   ("🎵", "Wireless earphones under ₹5,000", "Wireless earphones under ₹5,000")],
    "cust_meera": [("🍟", "4 L+ air fryer under ₹7,000", "Air fryer of 4 litres or more under ₹7,000"),
                   ("🍳", "Microwave oven under ₹5,000", "Microwave oven under ₹5,000"),
                   ("🫖", "Electric kettle under ₹1,500, 4★+", "Electric kettle under ₹1,500 rated 4 or higher"),
                   ("🧴", "Body wash under ₹1,000", "Body wash under ₹1,000"),
                   ("🍯", "Honey under ₹300", "Honey jar under ₹300")],
}
# Starters for shoppers created from the sign-up page or the console, by the shopping style they picked.
STYLE_STARTERS = {
    "gadgets": [("⌚", "Calling smartwatch under ₹3,000", "Smartwatch with Bluetooth calling under ₹3,000"),
                ("🎧", "ANC earbuds under ₹5,000", "Wireless earbuds with ANC under ₹5,000"),
                ("📱", "5G phone under ₹20,000", "5G smartphone under ₹20,000 rated 4 or higher"),
                ("🔋", "20000 mAh power bank", "Power bank under ₹2,000")],
    "home": [("🍟", "Air fryer under ₹7,000", "Air fryer of 4 litres or more under ₹7,000"),
             ("🫖", "Electric kettle under ₹1,500", "Electric kettle under ₹1,500 rated 4 or higher"),
             ("🥤", "Mixer grinder under ₹4,000", "Mixer grinder under ₹4,000"),
             ("🛏️", "Cotton bedsheet under ₹1,000", "Bedsheet under ₹1,000")],
    "fashion": [("👟", "Sneakers in my size", "Sneakers under ₹4,000 in my size"),
                ("🥻", "Kurta under ₹1,500", "Kurta under ₹1,500"),
                ("🕶️", "Sunglasses under ₹1,000", "Sunglasses under ₹1,000"),
                ("⌚", "Analog watch under ₹5,000", "Analog watch under ₹5,000")],
    "fitness": [("🧘", "Yoga mat under ₹800", "Yoga mat under ₹800"),
                ("💪", "Whey protein under ₹3,000", "Protein powder under ₹3,000"),
                ("⌚", "Fitness smartwatch with SpO2", "Smartwatch with SpO2 under ₹5,000"),
                ("👟", "Running shoes under ₹3,000", "Running shoes under ₹3,000")],
    "family": [("🍪", "Snacks under ₹300", "Snacks under ₹300"),
               ("☕", "Tea under ₹400", "Tea under ₹400"),
               ("🧸", "Toys under ₹1,000", "Toys under ₹1,000 rated 4 or higher"),
               ("🧴", "Body wash under ₹500", "Body wash under ₹500")],
}
OPEN = {"placed", "confirmed", "processing", "packed"}
MOVING = {"shipped", "in_transit", "out_for_delivery", "delayed"}


def _s(icon: str, label: str, prompt: str) -> dict:
    return {"icon": icon, "label": label, "prompt": prompt}


def short(name: str, words: int = 3) -> str:
    parts = re.sub(r"\(.*?\)", "", name).split()
    return " ".join(parts[:words])


def _item_name(order: dict, words: int = 3) -> str:
    first = (order.get("items") or ["your order"])[0]
    first = re.sub(r"^\S+\s+", "", first) if re.match(r"^[^\w\s]", first) else first   # drop the emoji
    return short(re.sub(r"\s+x\d+$", "", first), words)


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def starters(platform, cid: str, limit: int = 6) -> list[dict]:
    """Opening suggestions from the shopper's live state: late or moving orders, items running low, the cart."""
    out = []
    orders = platform.commerce.list_orders(cid, limit=10)
    late = next((o for o in orders if o["status"] == "delayed"), None)
    if late:
        out.append(_s("⏰", f"Why is my {_item_name(late, 4)} late?", f"Why is order {late['order_id']} delayed?"))
    moving = next((o for o in orders if o["status"] in MOVING - {"delayed"}), None)
    if moving:
        out.append(_s("📦", f"Track my {_item_name(moving)}", f"track {moving['order_id']}"))
    low = next((r for r in platform.commerce.predict_runout(cid) if r["running_low"]), None)
    if low:
        out.append(_s("🔁", f"Refill {short(low['name'], 4)} every month", f"Set up a refill of {low['sku']} every 30 days"))
    cart = platform.commerce.cart_view(cid)
    if cart["items"]:
        out.append(_s("💳", f"Check out my cart ({cart['item_count']} item{'s' if cart['item_count'] > 1 else ''})", "Checkout my cart"))
        out.append(_s("🧩", "What goes with my cart?", "What else goes with my cart?"))
    if ACTIVE_PACK["pack"] == "live":
        shown = 0
        style = (platform.commerce.customer(cid).get("preferences") or {}).get("style")
        for icon, label, prompt in LIVE_PERSONA_STARTERS.get(cid) or STYLE_STARTERS.get(style or "gadgets", []):
            if shown < 3 and platform.prompt_has_results(cid, prompt):
                out.append(_s(icon, label, prompt))
                shown += 1
    else:
        for icon, label, prompt in PERSONA_STARTERS.get(cid, []):
            out.append(_s(icon, label, prompt))
    out.append(_s("🔮", "Am I running low on anything?", "Am I running low on anything?"))
    return _dedupe(out, "")[:limit]


def followups(platform, cid: str, session: dict, blocks: list[dict], message: str, limit: int = 4) -> list[dict]:
    """Next steps that make sense after this answer."""
    out: list[dict] = []
    types = {b["type"] for b in blocks}
    if "approval" in types:
        return []                                   # the approval sheet is the next step
    for b in blocks:
        t = b["type"]
        if t == "products" and b.get("items") and b.get("browse"):
            veg = "vegetable" in _norm(message) or "fruit" in _norm(message)
            what = "vegetables" if "vegetable" in _norm(message) else "fruits" if "fruit" in _norm(message) else ""
            if veg:
                out.append(_s("🧺", f"A week's {what} for 2 under ₹500", f"{what} for 2 people under ₹500"))
                out.append(_s("🌱", f"Only organic {what}", f"organic {what}"))
            out.append(_s("⭐", "Show only 4.5★ and up", f"{what or 'these'} rated 4.5 or higher"))
            out.append(_s("💸", "Cheapest first", f"budget friendly {what or 'options'}"))
            continue
        if t == "products" and b.get("items"):
            items = b["items"]
            top = items[0]
            out.append(_s("⚡", f"Buy {short(top['name'])} now", f"buy {top['sku']}"))
            out.append(_s("⭐", f"Summarize reviews of {short(top['name'])}", f"summarize reviews for {top['sku']}"))
            if len(items) > 1:
                out.append(_s("⚖️", f"Compare the top {min(3, len(items))}", "compare " + " and ".join(i["sku"] for i in items[:3])))
            out.append(_s("🛒", f"Add {short(top['name'])} to cart", f"add {top['sku']} to my cart"))
            label = SUBCATEGORIES.get(top.get("subcategory"), {}).get("label", "similar items").lower()
            out.append(_s("💸", "Show cheaper options", f"{label} under ₹{int(min(i['price'] for i in items) * 0.85):,}"))
        elif t == "reviews":
            p = b["product"]
            out.append(_s("⚡", f"Buy {short(p['name'])} now", f"buy {p['sku']}"))
            out.append(_s("🛒", "Add it to my cart", f"add {p['sku']} to my cart"))
            prefix = p["sku"].split("-")[0]
            other = next((r["sku"] for r in session.get("last_recommendations") or []
                          if r["sku"] != p["sku"] and r["sku"].split("-")[0] == prefix), None)
            if other:
                out.append(_s("⚖️", f"Compare with {short(platform.catalog.get(other)['name'])}", f"compare {p['sku']} and {other}"))
            label = SUBCATEGORIES.get(p.get("subcategory"), {}).get("label", "similar items").lower()
            out.append(_s("🔎", "Show alternatives", f"{label} under ₹{int(p['price'] * 1.1):,}"))
        elif t == "compare":
            ps = b["products"]
            best = max(ps, key=lambda p: (p["rating"], p["reviews"]))
            cheap = min(ps, key=lambda p: p["price"])
            out.append(_s("⚡", f"Buy {short(best['name'])} (best rated)", f"buy {best['sku']}"))
            if cheap["sku"] != best["sku"]:
                out.append(_s("💰", f"Buy {short(cheap['name'])} (cheapest)", f"buy {cheap['sku']}"))
            out.append(_s("⭐", f"Reviews of {short(best['name'])}", f"summarize reviews for {best['sku']}"))
        elif t == "recs":
            items = b.get("items") or []
            if items:
                out.append(_s("🛒", f"Add {short(items[0]['name'])}", f"add {items[0]['sku']} to my cart"))
            if len(items) > 1:
                out.append(_s("⚖️", "Compare the top two", f"compare {items[0]['sku']} and {items[1]['sku']}"))
            out.append(_s("🤝", "Negotiate a better price", "Negotiate a better price for my cart"))
            out.append(_s("💳", "Check out", "Checkout my cart"))
        elif t == "budget":
            c = b.get("cart") or {}
            bud = c.get("budget") or {}
            if (b.get("swaps") or {}).get("plan") and bud.get("over"):
                out.append(_s("🔁", "Do the swaps", "do the swaps"))
            if bud:
                out.append(_s("💳", "Check out", "Checkout my cart"))
                out.append(_s("🧩", "What goes with my cart?", "What else goes with my cart?"))
                out.append(_s("✖️", "Remove the budget", "clear my budget"))
        elif t == "memory":
            out.append(_s("🧠", "What do you remember about me?", "what do you remember about me"))
            if not any(m.get("kind") == "reviews_critical" for m in b.get("memory") or []):
                out.append(_s("🔍", "Always show critical reviews first", "Always show me critical reviews first"))
            out.append(_s("🔎", "Find something for me", "Find wireless earbuds under ₹3,000"))
        elif t in ("cart", "negotiation"):
            cart = b.get("cart") or platform.commerce.cart_view(cid)
            if cart.get("items"):
                out.append(_s("🧩", "What goes with my cart?", "What else goes with my cart?"))
                if not cart.get("negotiated"):
                    out.append(_s("🤝", "Negotiate a better price", "Negotiate a better price for my cart"))
                out.append(_s("💳", f"Check out ({cart['item_count']} item{'s' if cart['item_count'] > 1 else ''})", "Checkout my cart"))
        elif t == "order":
            o = b["order"]
            oid, st = o["order_id"], o["status"]
            if st == "delayed" and "delay" not in _norm(message):
                out.append(_s("⏰", "Why is it delayed?", f"Why is order {oid} delayed?"))
            if st in OPEN:
                out.append(_s("✖️", f"Cancel {oid}", f"cancel {oid}"))
            if st == "delivered":
                out.append(_s("↩️", f"Return {oid}", f"return {oid}"))
                out.append(_s("📦", "Report a damaged item", f"My order {oid} arrived damaged"))
                out.append(_s("🔁", "Buy it again", f"reorder {oid}"))
            elif st in MOVING:
                out.append(_s("📦", "Track my other orders", "When will my orders arrive?"))
        elif t in ("return", "ticket"):
            out.append(_s("📦", "Track my other orders", "When will my orders arrive?"))
        elif t == "runout":
            for r in b["items"]:
                if r["running_low"]:
                    out.append(_s("🔁", f"Refill {short(r['name'])} monthly", f"Set up a refill of {r['sku']} every 30 days"))
                    out.append(_s("⚡", f"Reorder {short(r['name'])} now", f"buy {r['sku']}"))
    return _dedupe(out, message)[:limit]


def _dedupe(items: list[dict], message: str) -> list[dict]:
    seen, out = {_norm(message)}, []
    for s in items:
        key = _norm(s["prompt"])
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


# ---------------------------------------------------------------- page + conversation aware chips
def _label(sub: str) -> str:
    return SUBCATEGORIES.get(sub, {}).get("label", (sub or "products").replace("_", " ")).lower()


def _round(n: float) -> int:
    step = 100 if n < 5000 else 500 if n < 20000 else 1000
    return int(max(step, round(n / step) * step))


def clean_page(page) -> dict:
    """Validate what the browser says it is showing (never trusted beyond SKUs that exist in the catalog)."""
    if not isinstance(page, dict):
        return {}
    kind = str(page.get("kind") or "")[:20]
    out = {"kind": kind}
    for k in ("sku",):
        if page.get(k):
            out[k] = str(page[k])[:16].upper()
    if isinstance(page.get("skus"), list):
        out["skus"] = [str(s)[:16].upper() for s in page["skus"][:4]]
    for k in ("sub", "q", "cat"):
        if page.get(k):
            out[k] = re.sub(r"[^\w\s₹.,-]", "", str(page[k]))[:60]
    return out


def for_page(platform, cid: str, session: dict | None, page: dict | None, limit: int = 4) -> list[dict]:
    """Chips for what the shopper is looking at right now, blended with where the conversation is.
    Order: (1) the page in front of them, (2) the last thing we talked about, (3) live account state."""
    page = clean_page(page)
    session = session or {}
    cat = platform.catalog
    out: list[dict] = []
    kind = page.get("kind")
    if kind == "compare":
        items = [p for p in (cat.get(s) for s in page.get("skus") or []) if p]
        if len(items) >= 2:
            out += [_s("🏆", "Which has the best build quality?", "Which of these has the best quality?"),
                    _s("💰", "Which is the best value for money?", "Which of these is the cheapest good option?"),
                    _s("🚚", "Which arrives soonest?", "Which of these is the fastest to deliver?")]
            best = max(items, key=lambda p: (p["rating"], p["review_count"]))
            out.append(_s("⭐", f"What do buyers say about {short(best['name'])}?", f"summarize reviews for {best['sku']}"))
    elif kind == "product" and cat.get(page.get("sku", "")):
        p = cat.get(page["sku"])
        out += [_s("🤔", f"Is {short(p['name'])} worth it?", f"Tell me about {p['sku']} and whether it's a good deal"),
                _s("⭐", "Summarize the reviews", f"summarize reviews for {p['sku']}"),
                _s("🔎", f"Cheaper {_label(p['subcategory'])} like this", f"{_label(p['subcategory'])} under ₹{_round(p['price'] * 0.8):,}"),
                _s("🛒", "Add it to my cart", f"add {p['sku']} to my cart")]
    elif kind in ("search", "category") and (page.get("sub") or page.get("q")):
        from .commerce.semantic import understand
        need = understand(page.get("q", ""))      # "keep my tea hot" is about bottles, not tea
        sub = page.get("sub") or (cat.detect_sub(need["expanded"]) if need else cat.detect_sub(page.get("q", ""))) or ""
        pool = [p for p in cat.products.values() if p["subcategory"] == sub] if sub else []
        label = _label(sub) if sub else page.get("q", "")
        if pool:
            mid = sorted(p["price"] for p in pool)[len(pool) // 2]
            out += [_s("⭐", f"Best rated {label} under ₹{_round(mid):,}", f"{label} under ₹{_round(mid):,} rated 4.3 or higher"),
                    _s("⚡", f"{label.capitalize()} delivered by tomorrow", f"{label} delivered by tomorrow"),
                    _s("💸", f"Cheapest good {label}", f"{label} under ₹{_round(sorted(p['price'] for p in pool)[len(pool) // 5]):,} rated 4 or higher")]
        elif label:
            out.append(_s("🔎", f"Find the best {label}", f"Find the best {label}"))
    elif kind == "cart":
        cart = platform.commerce.cart_view(cid)
        if cart["items"]:
            out += [_s("🧩", "What goes with my cart?", "What else goes with my cart?"),
                    _s("🤝", "Negotiate a better price", "Negotiate a better price for my cart"),
                    _s("🎟️", "Apply the best voucher", "Apply the best voucher to my cart"),
                    _s("💳", f"Check out ({cart['item_count']})", "Checkout my cart")]
    elif kind == "orders":
        out += starters(platform, cid, 3)
    # the conversation so far: refine what we last searched for
    last = (session.get("last_search") or {}).get("constraints") or {}
    sub = last.get("subcategory")
    if sub and kind not in ("compare", "product"):
        lab = _label(sub)
        recs = session.get("last_recommendations") or []
        if len(recs) >= 2:
            out.append(_s("⚖️", f"Compare the {lab} you showed me", "compare " + " and ".join(r["sku"] for r in recs[:3])))
        out.append(_s("💸", f"Cheaper {lab}", "show me cheaper ones"))
        out.append(_s("🏷️", f"Other brands of {lab}", "show other brands"))
    focus = cat.get(session.get("focus_sku") or "")
    if focus and kind not in ("product", "compare"):
        out.append(_s("🛒", f"Add {short(focus['name'])} to cart", f"add {focus['sku']} to my cart"))
    if len(out) < limit:
        out += starters(platform, cid, limit)
    return _dedupe(out, "")[:limit]
