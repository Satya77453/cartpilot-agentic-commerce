"""Photo -> product listing (Seller Central "add a product" with AI).

The seller uploads one photo. A vision model (Azure OpenAI gpt-5.4-mini, which reads images) returns a structured
draft: title, brand, product kind (only kinds this store sells), attributes, highlights, description, tags and a
price estimate. The store then grounds that draft in its own data, deterministically:

- price guidance from the real price distribution of that kind in the catalogue (25th / 50th / 75th percentile), so
  the suggested price is never a model guess alone;
- a duplicate check against existing listings using the semantic (LSA) index;
- policy checks (title length, price within the kind's range, MRP >= price).
The seller edits anything and presses Publish; the product gets a SKU, stock in a warehouse, is searchable at once and
the change is written to the audit ledger. Without an LLM (offline mode) the draft is built from the file name and
the catalogue, and says so.
"""
from __future__ import annotations

import base64
import re
import statistics
import uuid

from .commerce.service import CommerceError
from .data.catalog_spec import SUBCATEGORIES, WAREHOUSES
from .data.media import media_dir

MAX_IMAGE_BYTES = 2_500_000
TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def _price_round(x: float) -> int:
    """Retail price points: 499, 1,299, 4,999..."""
    x = max(49, float(x))
    if x < 1000:
        return int(round(x / 50) * 50) - 1
    if x < 10000:
        return int(round(x / 100) * 100) - 1
    return int(round(x / 500) * 500) - 1


class ListingStudio:
    def __init__(self, platform):
        self.p = platform

    # ---------------------------------------------------------------- helpers
    def _kinds(self) -> dict[str, dict]:
        present = {p["subcategory"] for p in self.p.catalog.products.values()}
        return {k: v for k, v in SUBCATEGORIES.items() if k in present}

    def _guidance(self, sub: str) -> dict:
        prices = sorted(p["price"] for p in self.p.catalog.products.values() if p["subcategory"] == sub and p["price"] > 0)
        if not prices:
            return {}
        q = lambda f: prices[min(len(prices) - 1, int(f * (len(prices) - 1)))]   # noqa: E731
        return {"p10": q(0.1), "p25": q(0.25), "median": int(statistics.median(prices)), "p75": q(0.75), "p90": q(0.9),
                "count": len(prices)}

    def _save_image(self, data: bytes, mime: str) -> tuple[str, str]:
        d = media_dir()
        d.mkdir(parents=True, exist_ok=True)
        token = "draft_" + uuid.uuid4().hex[:12]
        name = token + TYPES[mime]
        (d / name).write_bytes(data)
        return token, "/media/" + name

    # ------------------------------------------------------------------ draft
    def draft(self, image_b64: str, mime: str = "image/jpeg", filename: str = "", hint: str = "") -> dict:
        mime = (mime or "image/jpeg").lower()
        if mime not in TYPES:
            raise CommerceError("bad_image", "Upload a JPG, PNG or WebP photo.")
        try:
            raw = base64.b64decode(image_b64.split(",", 1)[-1], validate=False)
        except Exception as exc:
            raise CommerceError("bad_image", "That file is not a readable image.") from exc
        if len(raw) < 500 or len(raw) > MAX_IMAGE_BYTES:
            raise CommerceError("bad_image", "Use a photo between 1 KB and 2.5 MB.")
        token, url = self._save_image(raw, mime)
        kinds = self._kinds()
        source, model_note, d = "rules", None, None
        if self.p.llm.available:
            try:
                d = self._vision(raw, mime, kinds, hint)
                source = "vision"
            except Exception as exc:                       # fall back, and say why
                model_note = f"Vision model unavailable ({str(exc)[:80]}), so this draft is built from the file name."
        if d is None:
            d = self._offline(filename, hint, kinds)
            model_note = model_note or ("Offline mode: the photo was not read by a model, so this draft is a guess from the "
                                        "file name and the catalogue. Set LLM_PROVIDER=azure to read photos.")
        sub = d.get("subcategory") if d.get("subcategory") in kinds else None
        if not sub:
            sub = self.p.catalog.detect_sub(f"{d.get('name', '')} {hint} {filename}") or next(iter(kinds))
        meta = kinds[sub]
        g = self._guidance(sub)
        est = d.get("price_estimate_inr") or g.get("median") or 999
        price = _price_round(min(max(est, g.get("p10", est)), g.get("p90", est)) if g else est)
        draft = {
            "token": token, "image": url, "source": source, "note": model_note,
            "name": (d.get("name") or f"{meta['label']} item").strip()[:120],
            "brand": (d.get("brand") or "Generic").strip()[:40],
            "subcategory": sub, "subcategory_label": meta.get("label", sub),
            "category": next((p["category"] for p in self.p.catalog.products.values() if p["subcategory"] == sub), "general"),
            "attributes": {k: v for k, v in (d.get("attributes") or {}).items() if v not in (None, "", "unknown")},
            "highlights": [h for h in (d.get("highlights") or []) if h][:5],
            "description": (d.get("description") or "").strip()[:800],
            "tags": [t.lower() for t in (d.get("tags") or [])][:8],
            "colour": d.get("colour"),
            "price": price, "mrp": _price_round(price * 1.25), "units": 50,
            "warehouse": "BLR", "warehouses": [{"id": k, "city": v["city"]} for k, v in WAREHOUSES.items()],
            "confidence": round(float(d.get("confidence") or (0.3 if source == "rules" else 0.7)), 2),
            "price_guidance": g, "kinds": [{"id": k, "label": v.get("label", k)} for k, v in sorted(kinds.items(), key=lambda x: x[1].get("label", x[0]))],
        }
        draft["duplicates"] = self._duplicates(draft)
        draft["checks"] = self.checks(draft)
        self.p.audit.record("seller_agent", "listing.drafted", {"token": token, "source": source, "name": draft["name"],
                                                                 "subcategory": sub})
        return draft

    def _vision(self, raw: bytes, mime: str, kinds: dict, hint: str) -> dict:
        kind_list = "; ".join(f"{k} ({v.get('label', k)})" for k, v in sorted(kinds.items()))
        schema = {
            "type": "object", "additionalProperties": False,
            "properties": {
                "name": {"type": "string"}, "brand": {"type": "string"},
                "subcategory": {"type": "string", "enum": sorted(kinds)},
                "attributes": {"type": "object", "additionalProperties": False,
                               "properties": {"colour": {"type": "string"}, "material": {"type": "string"},
                                              "size_or_capacity": {"type": "string"}, "style": {"type": "string"},
                                              "pack_size": {"type": "string"}},
                               "required": ["colour", "material", "size_or_capacity", "style", "pack_size"]},
                "highlights": {"type": "array", "items": {"type": "string"}},
                "description": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}},
                "colour": {"type": "string"}, "price_estimate_inr": {"type": "number"},
                "confidence": {"type": "number"}},
            "required": ["name", "brand", "subcategory", "attributes", "highlights", "description", "tags", "colour",
                         "price_estimate_inr", "confidence"]}
        prompt = (
            "You are a catalogue specialist for an Indian online store. Look at the product photo and write a listing. "
            "Only describe what is visible or clearly implied; use 'unknown' for anything you cannot see (never invent "
            "specs like battery life or wattage). Read the brand from the product/packaging if visible, else 'Generic'. "
            "Title: Amazon style, brand + product + key variant, max 90 characters. 3-5 short factual highlights. "
            "Description: 2 sentences. price_estimate_inr: a typical Indian retail price for this item. confidence 0-1. "
            f"Choose subcategory from: {kind_list}." + (f" Seller's hint: {hint[:200]}" if hint else ""))
        data_url = f"data:{mime};base64," + base64.b64encode(raw).decode()
        messages = [{"role": "user", "content": [{"type": "text", "text": prompt},
                                                 {"type": "image_url", "image_url": {"url": data_url, "detail": "low"}}]}]
        out, _ = self.p.llm.json(messages, schema, "listing_draft", max_tokens=900)
        out["attributes"] = {k: v for k, v in (out.get("attributes") or {}).items() if v and str(v).lower() != "unknown"}
        return out

    def _offline(self, filename: str, hint: str, kinds: dict) -> dict:
        words = re.sub(r"[_\-.]+", " ", re.sub(r"\.(jpe?g|png|webp)$", "", filename or "", flags=re.I))
        words = re.sub(r"\b(img|image|photo|dsc|pxl|screenshot|whatsapp|\d{3,})\b", " ", words, flags=re.I).strip()
        text = f"{hint} {words}".strip()
        sub = self.p.catalog.detect_sub(text)
        if not sub and text and self.p.catalog.semantic.ready:
            near = sorted(self.p.catalog.semantic.similar(text, 20).items(), key=lambda x: -x[1])
            for sku, _ in near:
                p = self.p.catalog.get(sku)
                if p and p["subcategory"] in kinds:
                    sub = p["subcategory"]
                    break
        meta = kinds.get(sub or "", {})
        name = " ".join(w.capitalize() for w in words.split()[:8]) or meta.get("noun") or meta.get("label", "New product")
        return {"name": name, "brand": "Generic", "subcategory": sub,
                "highlights": [f"{meta.get('label', 'Product')} listed from a seller photo", "Edit the details before publishing"],
                "description": "", "tags": list(meta.get("synonyms", []))[:4], "confidence": 0.3}

    def _duplicates(self, d: dict) -> list[dict]:
        S = self.p.catalog.semantic
        if not S.ready:
            return []
        out = []
        for sku, sim in sorted(S.similar(f"{d['brand']} {d['name']}", 30).items(), key=lambda x: -x[1]):
            p = self.p.catalog.get(sku)
            if p and p["subcategory"] == d["subcategory"] and sim >= 0.8 and p["brand"].lower() == d["brand"].lower():
                out.append({"sku": sku, "name": p["name"], "price": p["price"], "similarity": round(sim, 2), "image": p.get("image")})
            if len(out) >= 3:
                break
        return out

    def checks(self, d: dict) -> list[dict]:
        g = d.get("price_guidance") or {}
        price, mrp = float(d.get("price") or 0), float(d.get("mrp") or 0)
        out = [
            {"label": "Title 10-120 characters", "ok": 10 <= len(d.get("name", "")) <= 120},
            {"label": "Brand given", "ok": bool((d.get("brand") or "").strip())},
            {"label": "Price above zero", "ok": price > 0},
            {"label": "MRP at or above price", "ok": mrp >= price > 0},
            {"label": "At least 2 highlights", "ok": len([h for h in d.get("highlights", []) if h.strip()]) >= 2},
        ]
        if g:
            out.append({"label": f"Price within this kind's usual range (₹{g['p10']:,}-₹{g['p90']:,})",
                        "ok": g["p10"] * 0.5 <= price <= g["p90"] * 1.5, "warn_only": True})
        return out

    # ---------------------------------------------------------------- publish
    def _new_sku(self, sub: str) -> str:
        prefixes = [s.split("-")[0] for s, p in self.p.catalog.products.items() if p["subcategory"] == sub and "-" in s]
        prefix = max(set(prefixes), key=prefixes.count) if prefixes else re.sub(r"[^A-Z]", "", sub.upper())[:3].ljust(3, "X")
        taken = {s for s in self.p.catalog.products if s.startswith(prefix + "-")}
        for n in range(999, 0, -1):          # sellers' new listings count down from 999, away from the seeded range
            sku = f"{prefix}-{n:03d}"
            if sku not in taken:
                return sku
        raise CommerceError("sku_space_full", f"No free SKU left for {sub}.")

    def publish(self, d: dict, actor: str) -> dict:
        kinds = self._kinds()
        sub = d.get("subcategory")
        if sub not in kinds:
            raise CommerceError("bad_kind", "Choose a product kind this store sells.")
        failed = [c["label"] for c in self.checks({**d, "price_guidance": self._guidance(sub)}) if not c["ok"] and not c.get("warn_only")]
        if failed:
            raise CommerceError("listing_checks", "Fix before publishing: " + "; ".join(failed))
        token = str(d.get("token") or "")
        if not re.fullmatch(r"draft_[0-9a-f]{12}", token):
            raise CommerceError("bad_draft", "Upload the photo again - the draft expired.")
        src = next((f for f in media_dir().glob(token + ".*")), None)
        if not src:
            raise CommerceError("bad_draft", "Upload the photo again - the draft photo is missing.")
        sibling = next(p for p in self.p.catalog.products.values() if p["subcategory"] == sub)
        sku = self._new_sku(sub)
        dest = src.with_name(sku + src.suffix)
        dest.write_bytes(src.read_bytes())       # copy + delete: works on every filesystem (network drives, OneDrive)
        try:
            src.unlink()
        except OSError:
            pass
        url = "/media/" + dest.name
        price, mrp = int(round(float(d["price"]))), int(round(float(d["mrp"])))
        units = max(0, min(10000, int(d.get("units") or 0)))
        wh = d.get("warehouse") or next(iter(sibling.get("stock") or {"BLR": 0}))
        attrs = {k: v for k, v in (d.get("attributes") or {}).items() if v not in (None, "")}
        highlights = [str(h).strip()[:160] for h in d.get("highlights", []) if str(h).strip()][:5]
        p = {
            "sku": sku, "name": d["name"].strip()[:120], "brand": d["brand"].strip()[:40], "category": sibling["category"],
            "subcategory": sub, "subcategory_label": sibling.get("subcategory_label", sub), "emoji": sibling.get("emoji", "📦"),
            "price": price, "mrp": max(mrp, price), "rating": 0.0, "review_count": 0, "attributes": attrs,
            "tags": list(dict.fromkeys([t.lower() for t in d.get("tags", [])] + [sibling.get("subcategory_label", sub).lower()]))[:10],
            "description": (d.get("description") or " ".join(highlights))[:800], "warranty_months": sibling.get("warranty_months", 0),
            "return_days": sibling.get("return_days", 10), "consumable_days": sibling.get("consumable_days"),
            "age_restricted": sibling.get("age_restricted", False), "floor_price": int(price * 0.9),
            "stock": {wh: units}, "seller": "Your store (seller upload)", "images": [url], "image": url,
            "source": "seller_upload", "source_url": None, "real_reviews": [], "highlights": highlights,
            "full_title": d["name"].strip()[:200], "new_listing": True, "listed_at": self.p.clock.now().isoformat(),
            "listed_by": actor, "ai_drafted": d.get("source") == "vision",
        }
        self.p.store.put("products", sku, p)
        self.p.catalog.add(p)
        self.p.audit.record(actor, "listing.published", {"sku": sku, "name": p["name"], "price": price, "units": units,
                                                          "ai_drafted": p["ai_drafted"]})
        return {"sku": sku, "product": self.p.catalog.public(p, full=True)}
