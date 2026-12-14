"""Long-term shopper memory: preferences the shopper states once and the agents keep using.

"Always show me critical reviews first", "never show me boAt", "my shoe size is 9", "I'm vegetarian",
"I prefer express delivery", "I'm on a budget". Each statement is parsed into a typed memory (deterministic rules, no
model call), stored on the shopper's profile, shown on the Account page where it can be deleted, and applied:

- brand likes / dislikes feed the search ranker (favourite brands up, avoided brands down);
- "critical reviews" reorders every product's reviews lowest-rating first;
- a shopping style (budget / value / premium / top rated) becomes the default goal of the shortlist;
- express delivery becomes the cart default;
- sizes and diet are given to every agent as context and pre-fill size filters.
Every write is recorded in the audit ledger.
"""
from __future__ import annotations

import re
import uuid

from .commerce.service import CommerceError

SIZE_KIND = {"shoe": "shoe", "shoes": "shoe", "sneaker": "shoe", "footwear": "shoe", "shirt": "shirt", "t-shirt": "shirt",
             "tshirt": "shirt", "tee": "shirt", "dress": "dress", "jeans": "jeans", "pant": "jeans", "pants": "jeans",
             "trouser": "jeans", "trousers": "jeans", "ring": "ring", "": "general"}

TRIGGER_RX = re.compile(
    r"^\s*(?:please\s+|pls\s+|hey\s+pilot,?\s+)?(?:remember|note\s+that|keep\s+in\s+mind|from\s+now\s+on|going\s+forward|"
    r"always|never|don'?t\s+(?:ever\s+)?(?:show|recommend|suggest)|do\s+not\s+(?:show|recommend|suggest)|"
    r"i(?:\s+am|'m|\s+m)\s+(?:allergic|vegetarian|vegan|lactose|diabetic|gluten|on\s+a\s+budget|budget[- ]conscious|a\s+premium)|"
    r"i\s+(?:usually\s+|generally\s+|always\s+|really\s+)?(?:prefer|hate|dislike|love|trust|wear|don'?t\s+like)|my\s+(?:\w+[- ]?)?size\s+is)\b", re.I)
LIST_RX = re.compile(r"\bwhat\s+(?:do\s+)?you\s+(?:remember|know)\s+about\s+me\b|\b(?:show|list)\s+(?:my\s+)?(?:memory|memories|"
                     r"preferences)\b|\bwhat\s+have\s+you\s+remembered\b", re.I)
FORGET_RX = re.compile(r"^\s*(?:please\s+)?forget\s+(?:that\s+|about\s+|my\s+)?(?P<what>.*)$", re.I)
SEARCHY_RX = re.compile(r"\b(?:under|below|within|less\s+than)\s*(?:rs\.?|₹|inr)?\s*\d|\b(?:find|search|buy|order|add)\b", re.I)


class ShopperMemory:
    def __init__(self, commerce, catalog, audit):
        self.c = commerce
        self.catalog = catalog
        self.audit = audit

    # --------------------------------------------------------------- parse
    def _brand(self, text: str) -> str | None:
        t = re.sub(r"\b(products?|brand|stuff|items?|anything|from|by|the|any|again|ever|please)\b", " ", text.lower())
        t = re.sub(r"[^\w&' -]", " ", t).strip()
        if not t:
            return None
        brands = {}
        for p in self.catalog.products.values():
            b = (p.get("brand") or "").strip()
            if b and len(b) > 1:
                brands.setdefault(b.lower(), b)
        if t in brands:
            return brands[t]
        for word in sorted(set(t.split()), key=len, reverse=True):
            if len(word) >= 2 and word in brands:
                return brands[word]
        return None

    @staticmethod
    def _typed_brand(text: str) -> str | None:
        """A brand the catalogue doesn't carry yet ("never show me boAt"): keep it as typed if it looks like a name."""
        t = re.sub(r"\b(products?|brand|stuff|items?|anything|from|by|the|any|again|ever|please|me|stuff)\b", " ", text)
        words = re.sub(r"[^\w&' -]", " ", t).split()
        if 1 <= len(words) <= 2 and not any(w.lower() in ("it", "this", "that", "them", "those", "these") for w in words):
            return " ".join(words)
        return None

    def parse(self, text: str) -> dict | None:
        """Typed memory from one sentence, or None when it is not a statement about the shopper's preferences."""
        raw = (text or "").strip().rstrip(".!")
        t = raw.lower()
        if not raw or len(raw) > 160:
            return None
        if re.search(r"\b(critical|negative|bad|worst|low[- ]rated|1[- ]?star|honest)\s+reviews?\b", t):
            return {"kind": "reviews_critical", "value": True, "text": "Show critical reviews first"}
        m = re.search(r"\bmy\s+(?P<what>[\w-]+)?\s*size\s+is\s+(?P<v>[\w./-]+)|\bi\s+wear\s+(?:a\s+)?(?:size\s+)?(?P<v2>(?:uk\s*)?[\w./-]+)"
                      r"(?:\s+(?:in\s+)?(?P<what2>shoes?|shirts?|t-shirts?|jeans|dress(?:es)?))?", t)
        if m and (m.group("v") or m.group("what2") or re.search(r"\bsize\b", t)):
            what = (m.group("what") or m.group("what2") or "").rstrip("s") if (m.group("what") or m.group("what2")) else ""
            what = what if what in SIZE_KIND else ""
            val = (m.group("v") or m.group("v2") or "").upper().replace("UK", "UK ").strip()
            if val:
                kind = SIZE_KIND.get(what, "general")
                return {"kind": "size", "value": {"for": kind, "size": val},
                        "text": f"{'Shoe' if kind == 'shoe' else kind.title() if kind != 'general' else 'Usual'} size {val}"}
        m = re.search(r"\bi(?:\s+am|'m|\s+m)\s+(?P<d>vegetarian|vegan|lactose[- ]intolerant|gluten[- ]free|diabetic)|"
                      r"\ballergic\s+to\s+(?P<a>[\w ,-]{2,40})", t)
        if m:
            if m.group("d"):
                d = m.group("d").replace("-", " ")
                return {"kind": "diet", "value": d, "text": f"Diet: {d}"}
            a = m.group("a").strip()
            return {"kind": "diet", "value": f"allergic to {a}", "text": f"Allergic to {a}"}
        if re.search(r"\b(express|fast(?:est)?|quick(?:est)?|same[- ]day|next[- ]day)\s+delivery\b", t) and \
                re.search(r"\b(always|prefer|usually|default|remember)\b", t):
            return {"kind": "delivery", "value": "express", "text": "Prefers express delivery"}
        for goal, rx, label in (
                ("budget", r"\bon\s+a\s+budget\b|budget[- ]conscious|\bcheap(?:est)?\b|\baffordable\b|save\s+money", "Budget-conscious shopper"),
                ("premium", r"\bpremium\b|\bluxury\b|\bhigh[- ]end\b|best\s+quality", "Prefers premium products"),
                ("value", r"value\s+for\s+money|best\s+value", "Looks for value for money"),
                ("top_rated", r"\b(?:best|top|highest)[- ]rated\b", "Prefers top-rated products")):
            if re.search(rx, t) and re.search(r"\b(i(?:\s+am|'m|\s+prefer|\s+usually|\s+always|\s+like)|always|remember|from\s+now\s+on)\b", t) \
                    and not re.search(r"\breviews?\b", t):
                return {"kind": "goal", "value": goal, "text": label}
        m = re.search(r"(?i)\b(?:never\s+|don'?t\s+(?:ever\s+)?|do\s+not\s+)(?:show|recommend|suggest)(?:\s+me)?\s+(?P<b>.+)$|"
                      r"\bi\s+(?:hate|dislike|don'?t\s+like|do\s+not\s+like)\s+(?P<b2>.+)$|\bavoid\s+(?P<b3>.+)$", raw)
        if m:
            said = m.group("b") or m.group("b2") or m.group("b3") or ""
            brand = self._brand(said) or self._typed_brand(said)
            if brand:
                return {"kind": "brand_avoid", "value": brand, "text": f"Avoid {brand}"}
        m = re.search(r"(?i)\bi\s+(?:really\s+|usually\s+|always\s+)?(?:love|prefer|trust|like)\s+(?P<b>.+)$|\b(?:favou?rite)\s+brand\s+is\s+(?P<b2>.+)$", raw)
        if m:
            brand = self._brand(m.group("b") or m.group("b2") or "")
            if brand:
                return {"kind": "brand_like", "value": brand, "text": f"Likes {brand}"}
        if re.match(r"^\s*(?:please\s+)?(?:remember|note\s+that|keep\s+in\s+mind|from\s+now\s+on)\b", t):
            note = re.sub(r"^\s*(?:please\s+)?(?:remember|note|keep\s+in\s+mind)\s*(?:that|:)?\s*", "", raw, flags=re.I).strip()
            if len(note) >= 4:
                return {"kind": "note", "value": note, "text": note[:1].upper() + note[1:]}
        return None

    def is_memory_statement(self, text: str) -> bool:
        if not TRIGGER_RX.search(text or ""):
            return False
        mem = self.parse(text)
        return bool(mem) and (mem["kind"] in ("size", "diet", "reviews_critical") or not SEARCHY_RX.search(text))

    # --------------------------------------------------------------- store
    def items(self, cid: str) -> list[dict]:
        return list(self.c.customer(cid).get("memory") or [])

    def _apply(self, cust: dict, mem: dict, on: bool) -> str:
        """Change the profile fields the rest of the platform already uses. Returns what changed, in words."""
        prefs = cust.setdefault("preferences", {})
        kind, val = mem["kind"], mem["value"]
        if kind in ("brand_avoid", "brand_like"):
            key, other = ("avoid_brands", "favorite_brands") if kind == "brand_avoid" else ("favorite_brands", "avoid_brands")
            lst = [b for b in prefs.get(key, []) if b.lower() != val.lower()]
            if on:
                lst.append(val)
                prefs[other] = [b for b in prefs.get(other, []) if b.lower() != val.lower()]
            prefs[key] = lst
            return (f"{val} will be ranked {'last' if kind == 'brand_avoid' else 'higher'} in every search"
                    if on else f"{val} is ranked normally again")
        if kind == "reviews_critical":
            prefs["critical_reviews_first"] = on
            return "every product now opens with its most critical reviews" if on else "reviews are back to most helpful first"
        if kind == "goal":
            prefs["shopping_goal"] = val if on else None
            words = {"budget": "cheapest good option", "premium": "premium picks", "value": "best value",
                     "top_rated": "best-rated"}[val]
            return f"shortlists will default to {words}" if on else "shortlists are back to balanced"
        if kind == "delivery":
            prefs["default_speed"] = "express" if on else "standard"
            return "new carts default to express delivery" if on else "carts default to standard delivery"
        if kind == "size":
            # the same profile fields the search planner already uses to pre-fill size filters
            key = "shoe_size_uk" if val["for"] == "shoe" else "apparel_size" if val["for"] in ("shirt", "dress", "jeans", "general") else None
            sizes = prefs.setdefault("sizes", {})
            if on:
                sizes[val["for"]] = val["size"]
                if key:
                    prefs[key] = re.sub(r"^UK\s*", "", val["size"])
            else:
                sizes.pop(val["for"], None)
            return f"size filters will start at {val['size']}" if on else "size is no longer pre-filled"
        if kind == "diet":
            notes = [d for d in prefs.get("diet_notes", []) if d != val]
            if on:
                notes.append(val)
            prefs["diet_notes"] = notes
            if val in ("vegetarian", "vegan"):
                prefs["diet"] = val if on else "none"
            return "food suggestions will respect this" if on else "diet note removed"
        return "every agent will see this note" if on else "note removed"

    def remember(self, cid: str, text: str, source: str = "chat") -> dict:
        mem = self.parse(text)
        if not mem:
            raise CommerceError("not_a_preference", "I couldn't turn that into a preference. Try e.g. \"always show "
                                                    "critical reviews first\" or \"never show me <brand>\".")
        cust = self.c.customer(cid)
        items = list(cust.get("memory") or [])
        replaced = None
        for old in items:    # one memory per brand / per size slot / per single-valued kind
            same = old["kind"] == mem["kind"] and (
                mem["kind"] in ("reviews_critical", "goal", "delivery")
                or (mem["kind"] == "size" and old["value"]["for"] == mem["value"]["for"])
                or (mem["kind"] in ("brand_avoid", "brand_like", "diet", "note") and old["value"] == mem["value"]))
            opposite = {mem["kind"], old["kind"]} == {"brand_avoid", "brand_like"} and old["value"] == mem["value"]
            if same or opposite:
                replaced = old
        if replaced:
            items.remove(replaced)
            if replaced["kind"] != mem["kind"]:
                self._apply(cust, replaced, False)
        item = {"id": "mem_" + uuid.uuid4().hex[:8], **mem, "said": text.strip()[:160], "source": source,
                "created_at": self.c.clock.now().isoformat()}
        effect = self._apply(cust, item, True)
        item["effect"] = effect
        items.append(item)
        cust["memory"] = items[-30:]
        self.c.save_customer(cust)
        self.audit.record(f"user:{cid}", "memory.saved", {"kind": item["kind"], "text": item["text"], "source": source})
        return {"saved": item, "replaced": replaced["text"] if replaced else None, "effect": effect,
                "memory": cust["memory"]}

    def forget(self, cid: str, what: str = "") -> dict:
        cust = self.c.customer(cid)
        items = list(cust.get("memory") or [])
        w = (what or "").strip().lower()
        if w in ("", "everything", "all", "it all", "all of it", "everything about me"):
            gone = items
        else:
            gone = [m for m in items if m["id"] == what or w in m["text"].lower() or w in m.get("said", "").lower()
                    or (isinstance(m["value"], str) and m["value"].lower() in w)]
        for m in gone:
            self._apply(cust, m, False)
        cust["memory"] = [m for m in items if m not in gone]
        self.c.save_customer(cust)
        if gone:
            self.audit.record(f"user:{cid}", "memory.forgotten", {"items": [m["text"] for m in gone]})
        return {"forgotten": [m["text"] for m in gone], "memory": cust["memory"]}

    def prompt_text(self, cid: str) -> str:
        items = self.items(cid)
        if not items:
            return ""
        return "- Shopper memory (stated by the shopper earlier; respect it): " + "; ".join(m["text"] for m in items)
