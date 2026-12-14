"""Pricing: coupons, best-coupon optimiser and the merchant's negotiation policy.

The merchant agent may be conversational, but the price it can concede is bounded
by deterministic rules and a hidden margin floor per SKU. No prompt can push a
price below the floor.
"""
from __future__ import annotations

from datetime import timedelta

from ..trust.policy import inr

COUPONS = [
    {"code": "AGENT5", "label": "5% off agent-assisted orders (max ₹400) on ₹1,500+", "kind": "pct", "value": 5,
     "cap": 400, "min_subtotal": 1500},
    {"code": "SAVE300", "label": "₹300 off on orders of ₹3,000+", "kind": "flat", "value": 300, "min_subtotal": 3000},
    {"code": "ECO10", "label": "10% off eco-friendly items (max ₹300)", "kind": "eco_pct", "value": 10, "cap": 300,
     "min_subtotal": 0},
    {"code": "BULK8", "label": "8% off lines with 3+ units", "kind": "bulk_pct", "value": 8, "cap": 1000,
     "min_subtotal": 0},
    {"code": "GOLD7", "label": "7% off for Gold members (max ₹700)", "kind": "tier_pct", "value": 7, "cap": 700,
     "min_subtotal": 1000, "tier": "gold"},
    # Department vouchers: every product in the store has at least one voucher it qualifies for.
    {"code": "TECH10", "label": "10% off Mobiles & Electronics (max ₹1,500) on ₹3,000+", "kind": "dept_pct", "value": 10,
     "cap": 1500, "min_subtotal": 3000, "departments": ["mobiles", "electronics"]},
    {"code": "HOME12", "label": "12% off Appliances and Home & Kitchen (max ₹1,200) on ₹2,000+", "kind": "dept_pct",
     "value": 12, "cap": 1200, "min_subtotal": 2000, "departments": ["appliances", "home_kitchen", "household"]},
    {"code": "STYLE15", "label": "15% off Fashion (max ₹600) on ₹999+", "kind": "dept_pct", "value": 15, "cap": 600,
     "min_subtotal": 999, "departments": ["fashion"]},
    {"code": "GLOW10", "label": "10% off Beauty & Personal care (max ₹300) on ₹499+", "kind": "dept_pct", "value": 10,
     "cap": 300, "min_subtotal": 499, "departments": ["beauty", "personal_care"]},
    {"code": "FRESH75", "label": "₹75 off Grocery on ₹599+", "kind": "dept_flat", "value": 75, "min_subtotal": 599,
     "departments": ["grocery"]},
    {"code": "PLAY10", "label": "10% off Sports, Toys, Baby and Pet (max ₹400) on ₹799+", "kind": "dept_pct",
     "value": 10, "cap": 400, "min_subtotal": 799, "departments": ["sports", "toys", "pet", "baby"]},
    {"code": "WELCOME100", "label": "₹100 off any order of ₹999+", "kind": "flat", "value": 100, "min_subtotal": 999},
]
COUPON_BY_CODE = {c["code"]: c for c in COUPONS}

# Pay on Delivery: Indian marketplaces cap cash/UPI-at-door orders; some sellers ship prepaid only.
COD_MAX_ORDER = 50000
COD_EXCLUDED = {"jewellery", "laptop", "large_appliances", "televisions"}


def cod_eligibility(product: dict) -> tuple[bool, str]:
    """Whether one product can be paid for at the door, and why not."""
    if product["price"] > COD_MAX_ORDER:
        return False, f"above the ₹{COD_MAX_ORDER:,} Pay on Delivery limit"
    if product.get("subcategory") in COD_EXCLUDED:
        return False, "high-value category: prepaid only"
    if sum(ord(ch) for ch in product["sku"]) % 9 == 0:
        return False, "this seller ships prepaid orders only"
    return True, "Pay on Delivery available (cash or UPI at your door)"


def _dept_base(coupon: dict, lines: list[dict], products: dict) -> int:
    depts = set(coupon.get("departments", []))
    return sum(li["unit_price"] * li["qty"] for li in lines if products.get(li["sku"], {}).get("category") in depts)


def coupon_saving(coupon: dict, lines: list[dict], products: dict, customer: dict) -> int:
    subtotal = sum(li["unit_price"] * li["qty"] for li in lines)
    kind = coupon["kind"]
    if kind in ("dept_pct", "dept_flat"):
        base = _dept_base(coupon, lines, products)
        if not base or base < coupon.get("min_subtotal", 0):
            return 0
        if kind == "dept_flat":
            return int(min(coupon["value"], base))
        return int(min(base * coupon["value"] / 100, coupon["cap"]))
    if subtotal < coupon.get("min_subtotal", 0):
        return 0
    if kind == "pct":
        return int(min(subtotal * coupon["value"] / 100, coupon["cap"]))
    if kind == "flat":
        return int(coupon["value"])
    if kind == "eco_pct":
        base = sum(li["unit_price"] * li["qty"] for li in lines
                   if products.get(li["sku"], {}).get("attributes", {}).get("eco_friendly"))
        return int(min(base * coupon["value"] / 100, coupon["cap"]))
    if kind == "bulk_pct":
        base = sum(li["unit_price"] * li["qty"] for li in lines if li["qty"] >= 3)
        return int(min(base * coupon["value"] / 100, coupon["cap"]))
    if kind == "tier_pct":
        if customer.get("loyalty_tier") != coupon.get("tier"):
            return 0
        return int(min(subtotal * coupon["value"] / 100, coupon["cap"]))
    return 0


def voucher_options(lines: list[dict], products: dict, customer: dict, applied: str | None = None) -> list[dict]:
    """Every voucher with what it saves on these lines, or why it does not apply yet (best first)."""
    subtotal = sum(li["unit_price"] * li["qty"] for li in lines)
    out = []
    for c in COUPONS:
        saving = coupon_saving(c, lines, products, customer) if lines else 0
        hint = ""
        if not saving:
            if c["kind"] in ("dept_pct", "dept_flat"):
                base = _dept_base(c, lines, products)
                hint = (f"Add {inr(c['min_subtotal'] - base)} more from these departments" if base
                        else "Not valid on these items")
            elif c["kind"] == "tier_pct" and customer.get("loyalty_tier") != c.get("tier"):
                hint = "Gold members only"
            elif c["kind"] == "eco_pct":
                hint = "Needs an eco-friendly item"
            elif c["kind"] == "bulk_pct":
                hint = "Needs 3+ units of one item"
            elif subtotal < c.get("min_subtotal", 0):
                hint = f"Add {inr(c['min_subtotal'] - subtotal)} more"
            else:
                hint = "Not valid on these items"
        out.append({"code": c["code"], "label": c["label"], "saving": saving, "eligible": saving > 0,
                    "hint": hint, "applied": c["code"] == applied})
    return sorted(out, key=lambda v: (-v["saving"], v["code"]))


def product_vouchers(product: dict, products: dict, customer: dict) -> list[dict]:
    """Vouchers a single unit of this product qualifies for (and the department one if it needs a bigger basket)."""
    line = [{"sku": product["sku"], "unit_price": product["price"], "qty": 1}]
    opts = voucher_options(line, products, customer)
    ok = [o for o in opts if o["eligible"]]
    dept = [o for o in opts if not o["eligible"] and "more from these departments" in o["hint"]]
    return (ok[:3] + dept[:1])[:4]


def delivery_fee(after_discount, express=False):
    return (49 if after_discount < 499 else 0) + (99 if express else 0)


def price_paths(lines, products, customer, express=False):
    """Compare mutually exclusive vouchers with the no-voucher baseline at the same speed."""
    subtotal = sum(li["unit_price"] * li["qty"] for li in lines)
    paths = []
    for coupon in [None, *COUPONS]:
        saving = coupon_saving(coupon, lines, products, customer) if coupon else 0
        if coupon and saving <= 0:
            continue
        fee = delivery_fee(subtotal - saving, express)
        paths.append({"code": coupon["code"] if coupon else None, "label": coupon["label"] if coupon else "No voucher",
                      "saving": saving, "shipping": fee, "total": subtotal - saving + fee})
    return sorted(paths, key=lambda path: path["total"])


def best_coupon(lines: list[dict], products: dict, customer: dict) -> dict | None:
    best = price_paths(lines, products, customer)[0]
    return best if best["code"] else None


class MerchantNegotiator:
    """Deterministic sell-side policy for agent-to-agent price negotiation."""

    MAX_PCT = 12.0

    def __init__(self, mandates, clock, max_rounds: int = 3, quote_ttl_min: int = 15):
        self.mandates = mandates
        self.clock = clock
        self.max_rounds = max_rounds
        self.quote_ttl_min = quote_ttl_min

    def allowance(self, lines: list[dict], products: dict, customer: dict, coupon_saving_amt: int) -> dict:
        subtotal = sum(li["unit_price"] * li["qty"] for li in lines)
        pct, reasons = 3.0, ["base agent-channel allowance 3%"]
        if subtotal >= 5000:
            pct += 2
            reasons.append("basket ≥ ₹5,000 (+2%)")
        if any(li["qty"] >= 3 for li in lines):
            pct += 3
            reasons.append("volume of 3+ units (+3%)")
        if customer.get("loyalty_tier") == "gold":
            pct += 2
            reasons.append("Gold loyalty (+2%)")
        if any(sum(products.get(li["sku"], {}).get("stock", {}).values()) >= 100 for li in lines):
            pct += 2
            reasons.append("overstocked item (+2%)")
        pct = min(pct, self.MAX_PCT)
        margin_room = sum((li["unit_price"] - products[li["sku"]]["floor_price"]) * li["qty"] for li in lines)
        room = max(0, margin_room - coupon_saving_amt)
        max_amount = int(min(subtotal * pct / 100, room))
        eff_pct = round(100 * max_amount / subtotal, 1) if subtotal else 0.0
        return {"pct": eff_pct, "amount": max_amount, "reasons": reasons, "subtotal": subtotal}

    def negotiate(self, lines: list[dict], products: dict, customer: dict, requested_pct: float,
                  round_no: int, coupon_saving_amt: int = 0) -> dict:
        allow = self.allowance(lines, products, customer, coupon_saving_amt)
        subtotal = allow["subtotal"]
        requested_pct = max(0.0, float(requested_pct or 0))
        if allow["amount"] <= 0:
            return {"status": "declined", "offer_pct": 0, "offer_amount": 0, "final": True,
                    "message": "Merchant agent: this basket is already at our best price; no further discount is possible."}
        if requested_pct <= allow["pct"]:
            amount = min(allow["amount"], int(subtotal * requested_pct / 100))
            status, final = "accepted", True
            msg = f"Merchant agent: accepted. {requested_pct:.1f}% off ({inr(amount)}) is approved."
        elif round_no >= self.max_rounds:
            amount, status, final = allow["amount"], "final_offer", True
            msg = (f"Merchant agent: final offer {allow['pct']:.1f}% ({inr(amount)}). "
                   f"Basis: {', '.join(allow['reasons'])}.")
        else:
            ladder = 0.6 + 0.2 * (round_no - 1)
            pct = round(min(allow["pct"], allow["pct"] * ladder) * 2) / 2
            amount, status, final = min(allow["amount"], int(subtotal * pct / 100)), "counter_offer", False
            msg = (f"Merchant agent: {requested_pct:.1f}% is above what we can do. Counter-offer {pct:.1f}% "
                   f"({inr(amount)}) — round {round_no} of {self.max_rounds}.")
        quote = None
        if amount > 0:
            now = self.clock.now()
            payload = {"iss": "merchant_cartpilot", "sub": customer["id"], "jti": f"q_{int(now.timestamp() * 1000)}",
                       "iat": int(now.timestamp()), "exp": int((now + timedelta(minutes=self.quote_ttl_min)).timestamp()),
                       "amount": amount, "basket": sorted((li["sku"], li["qty"]) for li in lines)}
            quote = self.mandates.sign(payload, "merchant")
        return {"status": status, "offer_pct": round(100 * amount / subtotal, 1) if subtotal else 0,
                "offer_amount": amount, "final": final, "message": msg, "quote": quote}


# ================================================================ GST (India)
# Indian retail prices are GST-inclusive, so the tax is *inside* every price: the bill shows how much of the total is
# GST, by slab, without changing the total. Indicative slabs by product kind (2025 rationalised structure: 0/5/18/40).
GST_BY_CATEGORY = {"electronics": 18, "mobiles": 18, "appliances": 18, "beauty": 18, "personal_care": 18,
                   "household": 18, "home_kitchen": 18, "pet": 18, "sports": 5, "fashion": 5, "baby": 5,
                   "grocery": 5, "books": 0}
GST_BY_SUB = {"groceries": 0, "vegetables": 0, "fruits": 0, "basmati_rice": 5, "green_tea": 5, "coffee_beans": 5,
              "beverages": 5, "protein_powder": 18, "watches": 18, "smartwatch": 18, "sunglasses": 18, "jewellery": 3,
              "fragrances": 18, "handbags": 18, "televisions": 18, "large_appliances": 18, "water_bottle": 5,
              "kitchen_tools": 5, "furniture": 18, "diapers": 5, "running_shoes": 5, "sneakers": 5}
SHIPPING_GST = 18


def gst_rate(p: dict | None) -> int:
    if not p:
        return 18
    sub = p.get("subcategory", "")
    if sub in GST_BY_SUB:
        r = GST_BY_SUB[sub]
    else:
        r = GST_BY_CATEGORY.get(p.get("category", ""), 18)
    if p.get("category") == "fashion" and sub in ("shirts", "dresses", "rain_jacket") and p.get("price", 0) > 2500:
        r = 18          # apparel above ₹2,500 a piece
    return r


def gst_breakdown(lines: list[dict], products: dict, discount: float = 0, shipping: float = 0) -> dict:
    """GST included in the amount payable. Discounts reduce the taxable value of every line pro rata."""
    subtotal = sum(li["line_total"] for li in lines) or 0
    factor = max(0.0, (subtotal - discount) / subtotal) if subtotal else 0.0
    slabs: dict[int, float] = {}
    per_line = []
    for li in lines:
        rate = gst_rate(products.get(li["sku"]))
        paid = li["line_total"] * factor
        tax = paid * rate / (100 + rate)
        slabs[rate] = slabs.get(rate, 0.0) + tax
        per_line.append({"sku": li["sku"], "rate": rate, "tax": round(tax, 2), "taxable": round(paid - tax, 2)})
    if shipping:
        t = shipping * SHIPPING_GST / (100 + SHIPPING_GST)
        slabs[SHIPPING_GST] = slabs.get(SHIPPING_GST, 0.0) + t
    total_tax = round(sum(slabs.values()), 2)
    return {"included": total_tax, "inclusive": True,
            "slabs": [{"rate": r, "amount": round(a, 2)} for r, a in sorted(slabs.items()) if a > 0],
            "lines": per_line, "note": "Prices include GST. Split shown for your invoice (indicative slabs)."}
