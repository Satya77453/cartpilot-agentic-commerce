"""Catalog API: machine-readable products, BM25 lexical search with hard-constraint
filtering, personalised ranking, near-miss explanations and a schema.org JSON-LD feed.

Embeddings are intentionally not used: the lab allows only GPT chat models, so the
LLM performs query understanding/expansion and this deterministic engine performs
retrieval and constraint checking ("LLM proposes, code verifies").
"""
from __future__ import annotations

import math
import re
from collections import Counter

from ..data.catalog_spec import SUBCATEGORIES
from ..trust.shields import sanitize_document
from ..trust.verifier import check_product
from .logistics import eta_for
from .pricing import cod_eligibility
from .spoken import fix_spoken

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {"a", "an", "the", "for", "with", "and", "or", "of", "to", "in", "on", "my", "me", "i", "need", "want",
         "under", "below", "less", "than", "rs", "inr", "please", "some", "good", "best", "buy", "get", "find",
         "show", "looking", "that", "is", "are", "by", "from", "at", "it", "be", "can", "you"}


# Words that describe a product rather than name a model: never treated as a model/series name.
_DESCRIPTIVE = set("""
smart watch watches phone mobile new latest original premium pro max ultra mini plus lite neo prime super mega
men women woman man mens womens kid kids boy boys girl girls unisex adult baby
wireless wired bluetooth digital electric electronic automatic manual portable rechargeable cordless smart
black white blue red green grey gray silver gold rose pink yellow orange purple brown beige navy maroon multicolor
display screen touch touchscreen calling call amoled hd full ultra led lcd oled inch inches cm mm
cotton polyester leather steel stainless plastic wood wooden glass ceramic silicone metal aluminium aluminum
pack set combo kit piece pieces size small medium large xl xxl free regular slim fit
day days hour hours battery fast charging charger charge waterproof water resistant noise cancelling cancellation
light lightweight heavy duty home kitchen office travel gaming sport sports fitness health
watt watts litre liter litres liters capacity star rated rating inverter
""".split())
# Accessories that name a device ("Cover for Samsung Galaxy Tab A9") must not outrank the device itself.
_ACC_FOR = re.compile(r"\b(?:case|cover|strap|band|charger|cable|adapter|stand|holder|mount|pouch|sleeve|skin|protector|"
                      r"guard|stylus|dock|tips|pads?|cushions?|bag|remote|battery|lens)e?s?\s+(?:for|compatible)\b"
                      r"|\b(?:tempered glass|screen guard|screen protector|back cover|flip cover|carrying case|carry case|"
                      r"storage case|protective case|cleaning (?:kit|tools?|pen|brush|set|cloth)|ear ?tips|ear ?pads|"
                      r"replacement (?:band|strap|cushion|pads?)|charging (?:cable|dock|stand)|usb cable|type[ -]c cable|"
                      r"lightning cable|wall charger|car charger)\b", re.I)
_ACC_QUERY = re.compile(r"\b(case|cover|charger|cable|adapter|stand|holder|mount|pouch|sleeve|skin|protector|guard|"
                        r"tempered|stylus|strap|band|tips|pads|cleaning|cleaner|kit|accessor\w*|dock|lens|remote|battery|"
                        r"batteries|bag)\b", re.I)
# Subcategories that are accessories in their own right: shown last when a shopper searches for a device.
ACCESSORY_SUBS = {"chargers", "phone_cases", "electronic_accessories", "camera_accessories", "tv_accessories"}


_FOR_PEOPLE = re.compile(r"\s*(?:for|compatible)\s+(?:men|women|man|woman|kids?|boys?|girls?|unisex|adults?|him|her)\b",
                         re.I)
_BUNDLED = re.compile(r"(?:\bwith|\bincludes?|\bincluding|\bplus|\bfree|\+|&)\s*(?:\w+\s+){0,2}$", re.I)


def accessory_like(name: str) -> bool:
    """True when the title is FOR a device rather than the device: the accessory word sits in the first eight words
    ("Fintie Slim Case for Galaxy Tab", "Earphone Carrying Case"), is not a bundled extra ("... with Carry Case") and
    is not "for Men/Women" ("Smart Band for Men")."""
    head = " ".join((name or "").split()[:8])
    for m in _ACC_FOR.finditer(head):
        if _BUNDLED.search(head[:m.start()]):
            continue
        if m.group(0).lower().endswith(("for", "compatible")) and _FOR_PEOPLE.match(head[m.end() - len(m.group(0).split()[-1]) - 1:]):
            continue
        return True
    return False


def _edits1(a: str, b: str, limit: int) -> bool:
    """Damerau-Levenshtein distance <= limit (small strings, early exit)."""
    if abs(len(a) - len(b)) > limit:
        return False
    prev2, prev = None, list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return False
        prev2, prev = prev, cur
    return prev[-1] <= limit


_NEGATED = re.compile(r"\b(?:not|no|without|except|avoid|excluding|exclude|other than|anything but|apart from|"
                      r"don'?t want)\s+(?:the\s+|a\s+|an\s+|any\s+)?[\w-]+(?:\s+[\w-]+)?", re.I)


_CODE = re.compile(r"^[a-z]{1,3}\d{1,4}[a-z]?$")
_GLUED = re.compile(r"^([a-z]{3,})(\d+[a-z]*)$")


def tokenize(text: str) -> list[str]:
    out = []
    for t in _TOKEN.findall((text or "").lower()):
        if t in _STOP:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
        m = _GLUED.match(t)
        if m and m.group(1) not in _STOP:   # "Watch4" also matches "watch"; short codes like "s23" stay whole
            out.append(m.group(1))
    return out


class Catalog:
    def __init__(self, store, clock, semantic: bool = True):
        self.store = store
        self.clock = clock
        self.reload()
        from .semantic import SemanticIndex
        self.semantic = SemanticIndex(tokenize)
        if semantic:
            import threading
            threading.Thread(target=self.semantic.build, args=(self.products, SUBCATEGORIES),
                             name="cartpilot-semantic", daemon=True).start()

    # ------------------------------------------------------------- indexing
    def reload(self) -> None:
        self.products: dict[str, dict] = {p["sku"]: p for p in self.store.list("products")}
        from ..data import media
        media.apply(self.products.values())        # downloaded photos in data/images/ take priority
        self._docs: dict[str, Counter] = {}
        self._len: dict[str, int] = {}
        df: Counter = Counter()
        for sku, p in self.products.items():
            meta = SUBCATEGORIES.get(p["subcategory"], {})
            attr_text = " ".join(
                (k.replace("_", " ") if v is True else f"{v}") for k, v in p["attributes"].items()
                if not isinstance(v, (list, bool)) or v is True)
            text = " ".join([p["name"], p["name"], p["brand"], p.get("subcategory_label", ""),
                             " ".join(meta.get("synonyms", [])), " ".join(p.get("tags", [])), attr_text])
            toks = tokenize(text)
            self._docs[sku] = Counter(toks)
            self._len[sku] = len(toks)
            df.update(set(toks))
        self._names: dict[str, list[str]] = {sku: tokenize(p["name"]) for sku, p in self.products.items()}
        generic = set(_DESCRIPTIVE)
        for meta in SUBCATEGORIES.values():
            generic.update(tokenize(" ".join(meta.get("synonyms", []) + [meta.get("label", ""), meta.get("noun", "")])))
            generic.update(tokenize(" ".join(meta.get("attrs", {}))))
        for p in self.products.values():
            for k, v in p["attributes"].items():
                generic.update(tokenize(k.replace("_", " ")))
                if isinstance(v, str):
                    generic.update(tokenize(v))
        self._generic = generic
        self._accessory = {sku: p["subcategory"] in ACCESSORY_SUBS or accessory_like(p["name"])
                           for sku, p in self.products.items()}
        self._by_letter: dict[str, list[str]] = {}
        for t in df:
            if t.isalpha() and len(t) >= 4:
                self._by_letter.setdefault(t[0], []).append(t)
        self._df = df
        self._present = {p["subcategory"] for p in self.products.values()}
        phrases = []
        for sub, meta in SUBCATEGORIES.items():
            for syn in set(meta.get("synonyms", []) + [meta.get("label", "").lower()]):
                if syn:
                    phrases.append((syn.lower(), sub))
        phrases.sort(key=lambda x: -len(x[0]))
        self._phrases = [(re.compile(rf"\b{re.escape(ph)}\b"), sub) for ph, sub in phrases]
        n = max(1, len(self.products))
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self._avg = sum(self._len.values()) / n if self._len else 1.0

    def add(self, p: dict) -> None:
        """Index one new listing without a full reload (seller upload)."""
        sku = p["sku"]
        self.products[sku] = p
        meta = SUBCATEGORIES.get(p["subcategory"], {})
        attr_text = " ".join((k.replace("_", " ") if v is True else f"{v}") for k, v in p["attributes"].items()
                             if not isinstance(v, (list, bool)) or v is True)
        toks = tokenize(" ".join([p["name"], p["name"], p["brand"], p.get("subcategory_label", ""),
                                  " ".join(meta.get("synonyms", [])), " ".join(p.get("tags", [])), attr_text]))
        self._docs[sku] = Counter(toks)
        self._len[sku] = len(toks)
        self._names[sku] = tokenize(p["name"])
        self._accessory[sku] = p["subcategory"] in ACCESSORY_SUBS or accessory_like(p["name"])
        n = max(1, len(self.products))
        for t in set(toks):
            self._df[t] += 1
            self._idf[t] = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
        self._present.add(p["subcategory"])
        if getattr(self, "semantic", None):
            self.semantic.add(p, SUBCATEGORIES)

    def _bm25(self, sku: str, q: list[str], k1: float = 1.4, b: float = 0.75) -> float:
        doc, dl = self._docs[sku], self._len[sku]
        score = 0.0
        for t in q:
            if t not in doc:
                continue
            tf = doc[t]
            score += self._idf.get(t, 0.0) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * dl / self._avg))
        return score

    # ---------------------------------------------------------------- views
    def get(self, sku: str) -> dict | None:
        return self.products.get((sku or "").strip().upper())

    def public(self, p: dict, pincode: str | None = None, qty: int = 1, full: bool = False) -> dict:
        """Agent-safe product view: no floor price, no raw stock map; text is sanitised."""
        desc, flags = sanitize_document(p.get("description", ""))
        holds = getattr(self, "holds", None)
        stock = holds.available_stock(p) if holds else p.get("stock", {})
        eta = eta_for(stock, pincode, self.clock.today(), qty)
        view = {
            "sku": p["sku"], "name": p["name"], "brand": p["brand"], "subcategory": p["subcategory"],
            "price": p["price"], "mrp": p["mrp"], "rating": p["rating"], "reviews": p["review_count"],
            "attributes": p["attributes"], "in_stock": eta["available"],
            "delivery_days": eta["days"], "delivery_eta": eta["eta"], "return_days": p["return_days"],
            "source": p.get("source", "benchmark"), "emoji": p["emoji"], "image": p.get("image"), "pay_on_delivery": cod_eligibility(p)[0],
        }
        if full:
            view.update({"description": desc, "warranty_months": p["warranty_months"],
                         "age_restricted": p["age_restricted"], "ships_from": eta.get("ships_from"),
                         "category": p["category"], "tags": p["tags"], "images": p.get("images") or [],
                         "highlights": [sanitize_document(h)[0] for h in p.get("highlights", [])][:5],
                         "source": p.get("source", "benchmark")})
        if flags:
            view["security_note"] = "Suspicious instructions were removed from this listing (prompt-injection defence)."
            view["_injection_flags"] = flags
        return view

    # --------------------------------------------------------------- search
    def is_accessory(self, sku: str) -> bool:
        return self._accessory.get(sku, False)

    def detect_sub(self, query: str) -> str | None:
        """Kind of product a free-text query is about ("samsung galaxy tab" -> tablets), used as a ranking hint."""
        t = " ".join(tokenize(query)) if query else ""
        raw = (query or "").lower()
        for rx, sub in self._phrases:
            if sub in self._present and (rx.search(raw) or rx.search(t)):
                return sub
        return None

    def spell(self, tokens: list[str]) -> tuple[list[str], list[dict]]:
        """Fix typos against the catalog vocabulary ("samsng" -> "samsung"). Known words and short words are never
        touched (a 4-letter word like "wife" must not become "wifi"), and a fix must be a word several listings use."""
        out, fixes = [], []
        for t in tokens:
            if t in self._df or not t.isalpha() or len(t) < 5:
                out.append(t)
                continue
            limit = 1 if len(t) < 9 else 2
            best = None
            for cand in self._by_letter.get(t[0], []):
                if self._df[cand] >= 2 and abs(len(cand) - len(t)) <= limit and _edits1(t, cand, limit):
                    if not best or self._df[cand] > self._df[best]:
                        best = cand
            if best:
                fixes.append({"typed": t, "meant": best})
                out.append(best)
            else:
                out.append(t)
        return out, fixes

    def name_terms(self, query: str, candidates: list[dict], c: dict) -> list[str]:
        """Model or series names the shopper typed ("Gladiator", "Rockerz 450", "Galaxy S24").

        A word counts when it is not descriptive, is not something the shopper excluded, and appears near the
        start of a small share of product names - which is where brands put model names."""
        text = _NEGATED.sub(" ", query or "")
        skip = set(tokenize(" ".join((c.get("brands_exclude") or []) + (c.get("exclude_terms") or []))))
        n = len(candidates)
        terms = []
        for t in dict.fromkeys(tokenize(text)):
            has_alpha = any(ch.isalpha() for ch in t)
            # alphabetic words need 4+ letters ("gladiator"); letter+digit codes need 2+ ("s8", "xm5", "f19")
            if not has_alpha or t in self._generic or t in skip or (t.isalpha() and len(t) < 4) or len(t) < 2:
                continue
            near = sum(1 for p in candidates if t in self._names[p["sku"]][:5])
            anywhere = sum(1 for p in candidates if t in self._names[p["sku"]])
            if near and anywhere <= max(3, 0.2 * n):
                terms.append(t)
        return terms

    def search(self, query: str = "", constraints: dict | None = None, profile: dict | None = None,
               limit: int = 6, sort: str = "relevance", include_out_of_stock: bool = False) -> dict:
        """include_out_of_stock: storefront browsing lists unavailable items last (agents never get them)."""
        c = dict(constraints or {})
        today = self.clock.today()
        fixed, heard = fix_spoken(query or "")
        q, spelling = self.spell(list(dict.fromkeys(tokenize(fixed))))
        if spelling:
            fixed = " ".join(q)
        # ---- semantic layer: a described need ("keep my tea hot") is rewritten into product words, and the LSA
        # embedding space supplies listings that mean the same thing even when they share no keyword
        from .semantic import understand
        concept = understand(fixed) if q else None
        concept_sub = None
        if concept:
            # a product the shopper named ("workout SUPPLEMENT") beats the kind the need suggests (fitness gear)
            # ...but only words OUTSIDE the need phrase count ("keep my TEA hot" is not a request for tea)
            rest = fixed.lower().replace(concept["matched"].lower(), " ")
            named = self.detect_sub(rest)
            concept_sub = named or self.detect_sub(concept["expanded"])
            if named:          # "gym BAG": the product is named; the need is only context, so don't widen the words
                concept = dict(concept, expanded=SUBCATEGORIES.get(named, {}).get("label", named).lower())
            else:
                q = list(dict.fromkeys(tokenize(concept["expanded"]) + q))
        sub = c.get("subcategory")
        if sub and sub not in SUBCATEGORIES:
            c["subcategory"] = sub = None
        hint = None if sub else (concept_sub or self.detect_sub(fixed))   # soft: ranks that kind of product first
        wants_accessory = bool(_ACC_QUERY.search(fixed)) or (sub in ACCESSORY_SUBS) or (hint in ACCESSORY_SUBS)
        candidates = [p for p in self.products.values() if not sub or p["subcategory"] == sub]
        if c.get("name_terms") is None and q and not concept:
            terms = self.name_terms(fixed, candidates, c)
            if terms:
                c["name_terms"] = terms
                if not any(all(t in self._names[p["sku"]] for t in terms) for p in candidates):
                    c["name_any"] = True   # alternatives ("Gladiator or Ninja"): any of them will do
        if c.get("name_terms"):
            need = any if c.get("name_any") else all
            candidates = [p for p in candidates if need(t in self._names.get(p["sku"], ()) for t in c["name_terms"])]
        sem: dict[str, float] = {}
        if q and getattr(self, "semantic", None) and self.semantic.ready:
            keyword_hits = 0 if concept else sum(1 for p in candidates if self._bm25(p["sku"], q) > 0)
            if concept or keyword_hits < 3:
                sem = {s: v for s, v in self.semantic.similar(concept["expanded"] + " " + fixed if concept else fixed).items()
                       if v >= 0.35}
        scored = []
        for p in candidates:
            rel = self._bm25(p["sku"], q) if q else 0.0
            if q and rel <= 0 and not sub and p["sku"] not in sem:
                continue
            checks = check_product(p, c, today)
            failed = [x for x in checks if not x["ok"] and not (include_out_of_stock and x.get("key") == "in_stock")]
            scored.append((p, rel, checks, failed))
        extra = {"corrected_query": fixed, "heard": heard} if heard else {}
        if concept or sem:
            meaning_only = sum(1 for s in scored if s[1] <= 0)
            extra["semantic"] = {"need": concept["need"] if concept else None,
                                 "expanded_to": concept["expanded"] if concept else None,
                                 "kind": SUBCATEGORIES.get(concept_sub, {}).get("label") if concept_sub else None,
                                 "meaning_matches": meaning_only,
                                 "method": "need->product concepts + LSA embeddings, fused with BM25"}
        if spelling:
            extra.update({"corrected_query": fixed, "spelling": spelling})
        if hint:
            extra["understood_as"] = hint
        # model codes nobody sells ("Galaxy S99"): say so instead of quietly ignoring them
        unknown = [t for t in q if _CODE.match(t) and t not in self._df]
        if unknown:
            extra["unknown_models"] = unknown
        if not scored:
            return {"results": [], "near_misses": [], "total_matches": 0, "applied_constraints": c, **extra}
        max_rel = max((s[1] for s in scored), default=1.0) or 1.0
        prefs = (profile or {}).get("preferences", {}) if profile else {}
        fav = {b.lower() for b in prefs.get("favorite_brands", [])}
        avoid = {b.lower() for b in prefs.get("avoid_brands", [])}
        qset = set(q)
        idf = self._idf
        q_idf = sum(idf.get(t, 0.0) for t in qset) or 1.0

        def rank(item):
            p, rel, _, _ = item
            value = max(0.0, 1 - p["price"] / max(p["mrp"], 1))
            n = max(0, int(p.get("review_count") or 0))
            quality = max(0.0, ((p["rating"] * n + 3.9 * 40) / (n + 40) - 3) / 2) + 0.04 * math.log10(n + 1)
            if q:
                # title match weighted by how distinctive each word is: "galaxy watch" puts the Galaxy Watch above
                # any watch, and above a Galaxy phone
                names = set(self._names.get(p["sku"], ()))
                cover = sum(idf.get(t, 0.0) for t in qset & names) / q_idf
                score = 0.3 * (rel / max_rel) + 0.35 * cover + 0.2 * quality + 0.1 * value
                if hint and p["subcategory"] == hint:
                    score += 0.35 if concept_sub else 0.15
                if sem:
                    score += 0.25 * sem.get(p["sku"], 0.0)
            else:
                score = 0.7 * quality + 0.3 * value
            if not wants_accessory and self._accessory.get(p["sku"]) and p["subcategory"] != sub:
                score -= 0.4          # "Cover for Galaxy Tab" never outranks the Galaxy Tab
            elif not wants_accessory and self._accessory.get(p["sku"]) and not q:
                score -= 0.4          # browsing Earbuds: earbuds first, cases and cleaning kits last
            if p["brand"].lower() in fav:
                score += 0.05
            if p["brand"].lower() in avoid:
                score -= 0.15
            if prefs.get("eco_preference") and p["attributes"].get("eco_friendly"):
                score += 0.03
            return score

        compliant = [s for s in scored if not s[3]]
        if sort == "price_asc":
            compliant.sort(key=lambda s: s[0]["price"])
        elif sort == "rating":
            compliant.sort(key=lambda s: -s[0]["rating"])
        else:
            compliant.sort(key=rank, reverse=True)
        if include_out_of_stock:
            compliant.sort(key=lambda s: not all(x["ok"] for x in s[2] if x.get("key") == "in_stock"))
        near = sorted([s for s in scored if len(s[3]) == 1], key=rank, reverse=True)[:3]
        pin, qty = c.get("pincode"), int(c.get("quantity") or 1)
        results = []
        for p, rel, checks, _ in compliant[:limit]:
            v = self.public(p, pin, qty)
            v["compliance"] = [{"label": x["label"], "ok": x["ok"], "detail": x["detail"]} for x in checks]
            results.append(v)
        near_misses = [{"sku": p["sku"], "name": p["name"], "price": p["price"], "rating": p["rating"],
                        "failed": [f"{x['label']} (actual: {x['detail']})" for x in failed]}
                       for p, _, _, failed in near]
        return {"results": results, "near_misses": near_misses, "total_matches": len(compliant),
                "applied_constraints": {k: v for k, v in c.items() if v not in (None, [], {}, "")}, **extra}

    def compare(self, skus: list[str], pincode: str | None = None) -> list[dict]:
        return [self.public(p, pincode, full=True) for s in skus if (p := self.get(s))]

    # ------------------------------------------------------- agent-ready feed
    def jsonld_feed(self, base_url: str = "") -> dict:
        items = []
        for i, p in enumerate(self.products.values(), start=1):
            avail = "https://schema.org/InStock" if sum(p["stock"].values()) else "https://schema.org/OutOfStock"
            items.append({
                "@type": "ListItem", "position": i,
                "item": {
                    "@type": "Product", "sku": p["sku"], "name": p["name"],
                    "brand": {"@type": "Brand", "name": p["brand"]}, "category": p["subcategory_label"],
                    "description": sanitize_document(p["description"])[0],
                    "aggregateRating": {"@type": "AggregateRating", "ratingValue": p["rating"], "reviewCount": p["review_count"]},
                    "additionalProperty": [{"@type": "PropertyValue", "name": k, "value": v} for k, v in p["attributes"].items()],
                    "offers": {"@type": "Offer", "price": p["price"], "priceCurrency": "INR", "availability": avail,
                               "url": f"{base_url}/api/products/{p['sku']}"},
                },
            })
        return {"@context": "https://schema.org", "@type": "ItemList", "name": "CartPilot catalog",
                "numberOfItems": len(items), "itemListElement": items}

    def vocabulary(self) -> str:
        """Compact attribute vocabulary for the LLM intent parser."""
        lines = []
        present = {p["subcategory"] for p in self.products.values()}
        for sub, meta in SUBCATEGORIES.items():
            if sub not in present:
                continue
            attrs = []
            for k, spec in meta["attrs"].items():
                if spec[0] == "bool":
                    attrs.append(f"{k}:bool")
                elif spec[0] == "choice" and all(isinstance(v, (int, float)) for v in spec[1]):
                    attrs.append(f"{k}:number (e.g. {'/'.join(map(str, spec[1]))})")
                elif spec[0] == "choice":
                    attrs.append(f"{k}:{'|'.join(map(str, spec[1]))}")
                elif spec[0] == "int":
                    attrs.append(f"{k}:number")
                elif spec[0] == "sizes":
                    attrs.append(f"size:{'|'.join(spec[1])}")
            lines.append(f"- {sub} ({meta['label']}): " + ", ".join(attrs))
        return "\n".join(lines)
