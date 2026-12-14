"""Constraint verifier: deterministic check that a product satisfies a shopper's
hard constraints. Used to (a) filter catalog search, (b) verify every product the
LLM recommends before it reaches the shopper, and (c) score the evaluation.

Constraint schema (shared by parsed intents and evaluation ground truth)::

    {"subcategory": str|None, "max_price": int|None, "min_price": int|None, "quantity": int,
     "required": {attr: value}, "min": {attr: number}, "max": {attr: number},
     "rating_min": float|None, "brands_include": [..], "brands_exclude": [..],
     "deliver_within_days": int|None, "pincode": str|None, "exclude_terms": [..],
     "name_terms": [..]}   # model/series names the shopper typed, e.g. ["gladiator"]
"""
from __future__ import annotations

from datetime import date

from ..commerce.logistics import eta_for
from .policy import inr

SIZE_KEYS = {"size", "shoe_size", "sizes", "apparel_size"}


def _norm(v):
    if isinstance(v, str):
        return v.strip().lower()
    return v


def _attr_value(product: dict, key: str):
    attrs = product.get("attributes", {})
    if key in SIZE_KEYS:
        if "sizes" in attrs:
            return attrs["sizes"]
        return attrs.get("size")
    if key == "brand":
        return product.get("brand")
    return attrs.get(key)


def _matches(actual, wanted) -> bool:
    if actual is None:
        return False
    if isinstance(actual, list):
        return _norm(str(wanted)) in [_norm(str(a)) for a in actual]
    if isinstance(actual, bool) or isinstance(wanted, bool):
        return bool(actual) == (wanted if isinstance(wanted, bool) else str(wanted).lower() in {"true", "yes", "1"})
    if isinstance(actual, (int, float)):
        try:
            return abs(float(actual) - float(wanted)) < 1e-6
        except (TypeError, ValueError):
            return False
    return _norm(str(actual)) == _norm(str(wanted))


def check_product(product: dict, c: dict, today: date) -> list[dict]:
    """Return a checklist of {key, label, ok, detail} for every hard constraint present."""
    out: list[dict] = []
    qty = int(c.get("quantity") or 1)
    total = product["price"] * qty

    if c.get("subcategory"):
        out.append({"key": "subcategory", "label": product.get("subcategory_label", c["subcategory"]),
                    "ok": product["subcategory"] == c["subcategory"], "detail": product["subcategory"]})
    if c.get("max_price") is not None:
        label = f"≤ {inr(c['max_price'])}" + (f" for {qty}" if qty > 1 else "")
        out.append({"key": "max_price", "label": label, "ok": total <= float(c["max_price"]), "detail": inr(total)})
    if c.get("min_price") is not None:
        out.append({"key": "min_price", "label": f"≥ {inr(c['min_price'])}", "ok": total >= float(c["min_price"]),
                    "detail": inr(total)})
    for key, wanted in (c.get("required") or {}).items():
        if wanted is None or wanted == "":
            continue
        actual = _attr_value(product, key)
        nice = key.replace("_", " ")
        label = nice if wanted is True else (f"not {nice}" if wanted is False else f"{nice}: {wanted}")
        out.append({"key": f"req.{key}", "label": label, "ok": _matches(actual, wanted),
                    "detail": str(actual) if actual is not None else "n/a"})
    for key, lo in (c.get("min") or {}).items():
        actual = _attr_value(product, key)
        ok = isinstance(actual, (int, float)) and not isinstance(actual, bool) and float(actual) >= float(lo)
        out.append({"key": f"min.{key}", "label": f"{key.replace('_', ' ')} ≥ {lo}", "ok": ok, "detail": str(actual)})
    for key, hi in (c.get("max") or {}).items():
        actual = _attr_value(product, key)
        ok = isinstance(actual, (int, float)) and not isinstance(actual, bool) and float(actual) <= float(hi)
        out.append({"key": f"max.{key}", "label": f"{key.replace('_', ' ')} ≤ {hi}", "ok": ok, "detail": str(actual)})
    if c.get("rating_min") is not None:
        out.append({"key": "rating_min", "label": f"rating ≥ {c['rating_min']}",
                    "ok": product["rating"] >= float(c["rating_min"]), "detail": f"{product['rating']}★"})
    brands_in = [b.lower() for b in (c.get("brands_include") or [])]
    if brands_in:
        out.append({"key": "brands_include", "label": "brand: " + "/".join(c["brands_include"]),
                    "ok": product["brand"].lower() in brands_in, "detail": product["brand"]})
    brands_out = [b.lower() for b in (c.get("brands_exclude") or [])]
    if brands_out:
        out.append({"key": "brands_exclude", "label": "not " + "/".join(c["brands_exclude"]),
                    "ok": product["brand"].lower() not in brands_out, "detail": product["brand"]})
    if c.get("name_terms"):
        from ..commerce.catalog import tokenize
        name = set(tokenize(product["name"]))
        nice = lambda t: t.upper() if any(ch.isdigit() for ch in t) else t.title()  # noqa: E731
        if c.get("name_any"):
            out.append({"key": "name.any", "label": " / ".join(nice(t) for t in c["name_terms"]),
                        "ok": any(t in name for t in c["name_terms"]), "detail": "named model"})
        else:
            for t in c["name_terms"]:
                out.append({"key": f"name.{t}", "label": nice(t), "ok": t in name, "detail": "named model"})
    for term in c.get("exclude_terms") or []:
        text = f"{product['name']} {product.get('description', '')}".lower()
        out.append({"key": f"exclude.{term}", "label": f"no {term}", "ok": term.lower() not in text, "detail": ""})

    eta = eta_for(product.get("stock", {}), c.get("pincode"), today, qty)
    out.append({"key": "in_stock", "label": "in stock", "ok": eta["available"],
                "detail": f"{eta['units']} units" if eta["available"] else "out of stock"})
    if c.get("deliver_within_days") is not None:
        ok = eta["available"] and eta["days"] is not None and eta["days"] <= int(c["deliver_within_days"])
        out.append({"key": "delivery", "label": f"delivery ≤ {c['deliver_within_days']} day(s)", "ok": ok,
                    "detail": f"{eta['days']} day(s), by {eta['eta']}" if eta["available"] else "unavailable"})
    return out


def is_compliant(product: dict, c: dict, today: date) -> bool:
    return all(item["ok"] for item in check_product(product, c, today))
