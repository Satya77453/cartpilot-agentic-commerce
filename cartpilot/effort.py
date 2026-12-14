"""Shopper-effort model used for the ">= 30% effort reduction" success criterion.

Effort is measured in *interactions* (clicks, typed fields, page views) and *time*
using Keystroke-Level-Model style operator times. The manual baseline is simulated
against the same catalog: a shopper types a keyword search, applies facet filters for
every facetable constraint, opens product pages in ranking order until three compliant
products are found (or the list runs out), compares them and checks out.

Assumptions (documented in docs/TESTING.md):
  K  typing          0.28 s / character
  P+B click          1.2 s
  M  decision        1.35 s per decision point
  PDP read           12 s per product page (reading specs, delivery, reviews)
  results scan       6 s per results page
  page load          1.5 s
"""
from __future__ import annotations

from .commerce.catalog import tokenize
from .trust.verifier import check_product

TYPE_S, CLICK_S, MENTAL_S, PDP_S, SCAN_S, LOAD_S = 0.28, 1.2, 1.35, 12.0, 6.0, 1.5
READ_AGENT_REPLY_S = 12.0
FACETABLE_REQUIRED = {"color", "size", "brand", "waterproof", "anc", "type", "display", "vegan", "organic", "flavour",
                      "material", "gps", "fragrance_free", "hypoallergenic", "bpa_free", "non_slip", "eco_friendly",
                      "spf", "bags", "style", "form", "roast"}


def _facets(c: dict) -> int:
    n = 1 if c.get("subcategory") else 0
    n += 1 if c.get("max_price") or c.get("min_price") else 0
    n += 1 if c.get("rating_min") else 0
    n += len(c.get("brands_exclude") or []) + len(c.get("brands_include") or [])
    n += sum(1 for k in (c.get("required") or {}) if k in FACETABLE_REQUIRED)
    return n


def manual_baseline(c: dict, catalog, today, query: str, otp: bool = False, coupon: bool = False) -> dict:
    """Simulate a conventional storefront journey for constraints c."""
    actions, seconds, log = 0, 0.0, []

    def add(n_actions: int, secs: float, what: str):
        nonlocal actions, seconds
        actions += n_actions
        seconds += secs
        log.append({"step": what, "actions": n_actions, "seconds": round(secs, 1)})

    q = query or (c.get("subcategory") or "").replace("_", " ")
    add(1, len(q) * TYPE_S + MENTAL_S + LOAD_S, f"type search '{q}'")
    nf = _facets(c)
    add(2 * nf, nf * (2 * CLICK_S + MENTAL_S + LOAD_S), f"apply {nf} facet filter(s)")
    # facet-filtered listing in relevance order; non-facetable constraints need product-page checks
    facet_only = {k: v for k, v in c.items() if k in {"subcategory", "max_price", "min_price", "rating_min",
                                                      "brands_include", "brands_exclude", "quantity", "pincode"}}
    facet_only["required"] = {k: v for k, v in (c.get("required") or {}).items() if k in FACETABLE_REQUIRED}
    qt = tokenize(q)
    listing = [p for p in catalog.products.values()
               if (not c.get("subcategory") or p["subcategory"] == c["subcategory"])
               and all(x["ok"] for x in check_product(p, facet_only, today) if x["key"] not in {"in_stock", "delivery"})]
    listing.sort(key=lambda p: (-catalog._bm25(p["sku"], qt), -p["rating"]))
    add(0, SCAN_S, "scan results page")
    found, opened = 0, 0
    for p in listing:
        opened += 1
        if all(x["ok"] for x in check_product(p, c, today)):
            found += 1
        if found >= 3:
            break
    add(2 * opened, opened * (CLICK_S + LOAD_S + PDP_S + CLICK_S), f"open {opened} product page(s) to verify specs & delivery")
    add(0, max(found, 1) * MENTAL_S * 2, "compare shortlisted products")
    if coupon:
        add(3, 3 * (CLICK_S + 8 * TYPE_S) + 10, "hunt for and try coupon codes")
    checkout_steps = ["add to cart", "open cart", "proceed to checkout", "confirm address", "choose delivery option",
                      "choose payment method", "enter CVV", "place order"]
    add(len(checkout_steps), len(checkout_steps) * (CLICK_S + MENTAL_S) + 5 * LOAD_S + 3 * TYPE_S,
        "checkout (" + ", ".join(checkout_steps) + ")")
    if otp:
        add(1, 6 * TYPE_S + 8, "enter OTP")
    return {"actions": actions, "seconds": round(seconds, 1), "pages_opened": opened, "steps": log}


def agentic_effort(utterances: list[str], approvals: int = 1, otp: bool = False) -> dict:
    chars = sum(len(u) for u in utterances)
    actions = len(utterances) + approvals + (1 if otp else 0)
    seconds = chars * TYPE_S + len(utterances) * (MENTAL_S + READ_AGENT_REPLY_S) + approvals * (CLICK_S + 6) \
        + ((6 * TYPE_S + 8) if otp else 0)
    return {"actions": actions, "seconds": round(seconds, 1)}


def reduction(manual: dict, agentic: dict) -> dict:
    return {"actions_pct": round(100 * (1 - agentic["actions"] / max(manual["actions"], 1)), 1),
            "time_pct": round(100 * (1 - agentic["seconds"] / max(manual["seconds"], 1)), 1),
            "actions_saved": manual["actions"] - agentic["actions"],
            "seconds_saved": round(manual["seconds"] - agentic["seconds"], 1)}
