"""Mock commerce back-end: cart, checkout, payments, orders, returns, subscriptions,
support, escalations and notifications. These are the "systems of record" the agents
act on through tools. All business rules here are deterministic.
"""
from __future__ import annotations

import json
import re
from ..store import serialized

import uuid
from datetime import datetime, timedelta

from ..store import IST, parse_dt
from ..trust.mandates import MERCHANT, MandateError, sha256_b64
from ..trust.policy import inr
from .logistics import CARRIER, best_fulfilment, build_timeline, current_status, delivered_at, STATUS_LABELS
from .holds import TTL_MIN as HOLD_TTL_MIN, HoldBook, HoldError
from .pricing import gst_breakdown
from .pricing import (COD_MAX_ORDER, COUPON_BY_CODE, COUPONS, MerchantNegotiator, best_coupon, cod_eligibility,
                      coupon_saving, delivery_fee, price_paths, product_vouchers, voucher_options)

CANCELLABLE = {"placed", "packed"}
# Every shopper can pay at the door for eligible orders; it is not a stored card, so it lives here.
COD_METHOD = {"id": "pm_cod", "type": "cod", "label": "Pay on Delivery (cash or UPI at your door)", "token": "tok_cod",
              "default": False}


class CommerceError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class CommerceService:
    def __init__(self, store, clock, catalog, mandates, guardian, audit):
        self.store = store
        self.clock = clock
        self.catalog = catalog
        self.mandates = mandates
        self.guardian = guardian
        self.audit = audit
        neg = guardian.policy.get("negotiation", {})
        self.holds = HoldBook(store, clock, audit)
        catalog.holds = self.holds
        self.negotiator = MerchantNegotiator(mandates, clock, neg.get("max_rounds", 3), neg.get("quote_ttl_minutes", 15))

    # ============================================================ customers
    def customer(self, cid: str) -> dict:
        c = self.store.get("customers", cid)
        if not c:
            raise CommerceError("not_found", f"Unknown customer {cid}")
        return c

    def save_customer(self, c: dict) -> None:
        self.store.put("customers", c["id"], c, c["id"])

    def address(self, c: dict, address_id: str | None) -> dict:
        addrs = c.get("addresses", [])
        if not address_id:
            return next((a for a in addrs if a.get("default")), addrs[0])
        a = next((a for a in addrs if a["id"] == address_id), None)
        if not a:
            raise CommerceError("bad_address", f"Address {address_id} not found on your profile.")
        return a

    @staticmethod
    def methods(c: dict) -> list[dict]:
        return list(c.get("payment_methods", [])) + [COD_METHOD]

    def payment_method(self, c: dict, pm_id: str | None) -> dict:
        pms = self.methods(c)
        if not pm_id:
            return next((p for p in pms if p.get("default")), pms[0])
        p = next((p for p in pms if p["id"] == pm_id), None)
        if not p:
            raise CommerceError("bad_payment_method", f"Payment method {pm_id} not found on your profile.")
        return p

    def list_addresses(self, cid: str) -> list[dict]:
        return [{"id": a["id"], "label": a["label"], "city": a["city"], "pincode": a["pincode"],
                 "default": a.get("default", False), "used_before": a.get("used_before", False)}
                for a in self.customer(cid)["addresses"]]

    # ------------------------------------------------------------ address book (shopper UI)
    ADDRESS_FIELDS = ("label", "name", "phone", "line1", "line2", "landmark", "city", "state", "pincode")

    def address_book(self, cid: str) -> list[dict]:
        c = self.customer(cid)
        out = []
        for a in c.get("addresses", []):
            v = {k: a.get(k, "") for k in self.ADDRESS_FIELDS}
            v.update({"id": a["id"], "default": bool(a.get("default")), "used_before": bool(a.get("used_before")),
                      "name": a.get("name") or c["name"], "phone": a.get("phone") or c.get("phone", "")})
            out.append(v)
        return out

    def _clean_address(self, data: dict, existing: dict | None = None) -> dict:
        d = {k: re.sub(r"\s+", " ", str(data.get(k, (existing or {}).get(k, "")) or "")).strip()
             for k in self.ADDRESS_FIELDS}
        phone = re.sub(r"[\s-]", "", d["phone"])
        phone = phone[3:] if phone.startswith("+91") else phone[1:] if len(phone) == 11 and phone.startswith("0") else phone
        problems = []
        if not 2 <= len(d["name"]) <= 60:
            problems.append("full name")
        if not re.fullmatch(r"[6-9]\d{9}", phone):
            problems.append("a 10-digit mobile number")
        if not 5 <= len(d["line1"]) <= 120:
            problems.append("flat / house and street")
        if not 2 <= len(d["city"]) <= 40:
            problems.append("town / city")
        if not re.fullmatch(r"[1-9]\d{5}", d["pincode"]):
            problems.append("a 6-digit PIN code")
        if problems:
            raise CommerceError("bad_address", "Please enter " + ", ".join(problems) + ".")
        d["phone"] = f"+91 {phone[:5]} {phone[5:]}"
        d["label"] = (d["label"] or "Home")[:20]
        for k in ("line2", "landmark", "state"):
            d[k] = d[k][:80]
        return d

    @serialized
    def add_address(self, cid: str, data: dict) -> list[dict]:
        c = self.customer(cid)
        addrs = c.setdefault("addresses", [])
        if len(addrs) >= 10:
            raise CommerceError("too_many", "You can save up to 10 addresses.")
        a = self._clean_address(data)
        a.update({"id": _id("addr"), "used_before": False, "default": not addrs or bool(data.get("default"))})
        if a["default"]:
            for x in addrs:
                x["default"] = False
        addrs.append(a)
        self.save_customer(c)
        self.audit.record(cid, "address.added", {"address_id": a["id"], "city": a["city"], "pincode": a["pincode"]})
        return self.address_book(cid)

    @serialized
    def update_address(self, cid: str, address_id: str, data: dict) -> list[dict]:
        c = self.customer(cid)
        a = self.address(c, address_id)
        new = self._clean_address(data, a)
        moved = (new["line1"], new["pincode"]) != (a.get("line1"), a.get("pincode"))
        a.update(new)
        if moved:
            a["used_before"] = False        # a different place: the first delivery needs a passcode again
        if data.get("default"):
            for x in c["addresses"]:
                x["default"] = x["id"] == a["id"]
        self.save_customer(c)
        self.audit.record(cid, "address.updated", {"address_id": a["id"], "moved": moved})
        return self.address_book(cid)

    @serialized
    def delete_address(self, cid: str, address_id: str) -> list[dict]:
        c = self.customer(cid)
        a = self.address(c, address_id)
        if len(c["addresses"]) == 1:
            raise CommerceError("last_address", "Keep at least one delivery address.")
        c["addresses"] = [x for x in c["addresses"] if x["id"] != a["id"]]
        if a.get("default"):
            c["addresses"][0]["default"] = True
        self.save_customer(c)
        self.audit.record(cid, "address.deleted", {"address_id": a["id"]})
        return self.address_book(cid)

    @serialized
    def set_default_address(self, cid: str, address_id: str) -> list[dict]:
        c = self.customer(cid)
        a = self.address(c, address_id)
        for x in c["addresses"]:
            x["default"] = x["id"] == a["id"]
        self.save_customer(c)
        return self.address_book(cid)

    def list_payment_methods(self, cid: str) -> list[dict]:
        return [{"id": p["id"], "type": p["type"], "label": p["label"], "default": p.get("default", False)}
                for p in self.methods(self.customer(cid))]

    def cod_check(self, lines: list[dict], total: float | None = None) -> dict:
        """Can these lines be paid for at the door? {available, reason, blocked_items}."""
        blocked = []
        for li in lines:
            p = self.catalog.get(li["sku"])
            ok, why = cod_eligibility(p) if p else (False, "unknown item")
            if not ok:
                blocked.append({"sku": li["sku"], "name": li["name"], "reason": why})
        total = sum(li["unit_price"] * li["qty"] for li in lines) if total is None else total
        if blocked:
            reason = "Not available for " + "; ".join(f"{b['name'][:40]} ({b['reason']})" for b in blocked[:2])
        elif total > COD_MAX_ORDER:
            reason = f"Order total is above the ₹{COD_MAX_ORDER:,} Pay on Delivery limit"
        else:
            reason = "Pay in cash or by UPI when the parcel arrives"
        return {"available": not blocked and total <= COD_MAX_ORDER, "reason": reason, "blocked_items": blocked}

    # ================================================================= cart
    def _cart(self, cid: str) -> dict:
        cart = self.store.get("carts", cid)
        if cart:
            return cart
        prefs = (self.store.get("customers", cid) or {}).get("preferences") or {}
        return {"customer_id": cid, "items": [], "coupon": None, "negotiation": None,
                "speed": "express" if prefs.get("default_speed") == "express" else "standard"}

    def _save_cart(self, cart: dict) -> None:
        self.store.put("carts", cart["customer_id"], cart, cart["customer_id"])

    def _lines(self, cart: dict) -> list[dict]:
        lines = []
        for it in cart["items"]:
            p = self.catalog.get(it["sku"])
            if p:
                lines.append({"sku": p["sku"], "name": p["name"], "emoji": p["emoji"], "image": p.get("image"), "qty": int(it["qty"]),
                              "unit_price": p["price"], "line_total": p["price"] * int(it["qty"])})
        return lines

    def _quote_amount(self, cart: dict, lines: list[dict]) -> tuple[int, dict | None]:
        neg = cart.get("negotiation") or {}
        token = neg.get("quote")
        if not token:
            return 0, None
        try:
            q = self.mandates.verify(token, expected_signer="merchant")
        except MandateError:
            return 0, None
        basket = sorted([sku, qty] for sku, qty in ((li["sku"], li["qty"]) for li in lines))
        if [list(x) for x in q.get("basket", [])] != basket:
            return 0, None
        return int(q["amount"]), q

    def cart_view(self, cid: str, only_skus: list[str] | None = None) -> dict:
        cart = self._cart(cid)
        c = self.customer(cid)
        lines = self._lines(cart)
        if only_skus:
            wanted = {x.upper() for x in only_skus}
            lines = [li for li in lines if li["sku"] in wanted]
        subtotal = sum(li["line_total"] for li in lines)
        coupon = None
        if cart.get("coupon"):
            cdef = next((x for x in COUPONS if x["code"] == cart["coupon"]), None)
            saving = coupon_saving(cdef, lines, self.catalog.products, c) if cdef else 0
            if saving > 0:
                coupon = {"code": cdef["code"], "label": cdef["label"], "saving": saving}
        negotiated, quote = self._quote_amount(cart, lines)
        discount = (coupon["saving"] if coupon else 0) + negotiated
        after = subtotal - discount
        express = cart.get("speed") == "express"
        shipping = delivery_fee(after, express) if lines else 0
        paths = price_paths(lines, self.catalog.products, c, express) if lines else []
        if negotiated:
            paths.insert(0, {"code": coupon["code"] if coupon else None, "label": "Current negotiated price",
                             "negotiated": True, "saving": discount, "shipping": shipping, "total": after + shipping})
            paths.sort(key=lambda x: x["total"])
        return {
            "price_paths": paths, "items": lines, "item_count": sum(li["qty"] for li in lines), "subtotal": subtotal,
            "coupon": coupon, "negotiated": ({"amount": negotiated, "expires_at": datetime.fromtimestamp(
                quote["exp"], IST).isoformat() if quote else None} if negotiated else None),
            "negotiation_log": (cart.get("negotiation") or {}).get("log", []),
            "discount": discount, "shipping": shipping, "total": max(0, after + shipping), "currency": "INR",
            "speed": cart.get("speed", "standard"),
            "tax": gst_breakdown(lines, self.catalog.products, discount, shipping),
            "budget": self._budget_view(cart, max(0, after + shipping)),
        }

    # ======================================================== budget ledger
    @staticmethod
    def _budget_view(cart: dict, total: float) -> dict | None:
        cap = cart.get("budget")
        if not cap:
            return None
        left = cap - total
        return {"cap": cap, "used": total, "left": max(0, left), "over": max(0, -left),
                "pct": round(min(100.0, 100.0 * total / cap), 1) if cap else 0,
                "status": "over" if left < 0 else ("close" if left < 0.1 * cap else "ok")}

    @serialized
    def set_budget(self, cid: str, amount: float | None) -> dict:
        """Cap for the whole cart (delivered total). 0 / None removes it."""
        cart = self._cart(cid)
        amount = int(round(float(amount or 0)))
        if amount < 0 or amount > 10_000_000:
            raise CommerceError("invalid_budget", "Set a budget between ₹1 and ₹1 crore, or 0 to remove it.")
        cart["budget"] = amount or None
        self._save_cart(cart)
        self.audit.record(f"user:{cid}", "budget.set", {"amount": amount or None})
        view = self.cart_view(cid)
        out = {"budget": view["budget"], "cart_total": view["total"]}
        if view["budget"] and view["budget"]["over"]:
            out["swaps"] = self.budget_swaps(cid)
        return out

    def budget_swaps(self, cid: str) -> dict:
        """Get back under the budget the way a careful shopper would: change as little as possible. First look for ONE
        swap that fits, choosing the dearest (closest-quality) alternative that still gets under; only if no single
        swap is enough, swap several lines to their best affordable option. Alternatives are the same kind, in stock,
        rated at least 3.8 and no more than 0.3 stars below the original. Deterministic, no LLM."""
        view = self.cart_view(cid)
        b = view["budget"]
        need = b["over"] if b else 0
        in_cart = {li["sku"] for li in view["items"]}
        cands: dict[str, list] = {}
        lines = {}
        for li in view["items"]:
            p = self.catalog.get(li["sku"])
            if not p:
                continue
            lines[p["sku"]] = (p, li["qty"])
            floor = max(3.8, p["rating"] - 0.3)
            cands[p["sku"]] = sorted(
                (q for q in self.catalog.products.values()
                 if q["subcategory"] == p["subcategory"] and q["sku"] not in in_cart and not q.get("delisted")
                 and q["price"] < p["price"] and q["rating"] >= floor
                 and best_fulfilment(self.holds.available_stock(q, exclude_owner=cid), None, li["qty"])),
                key=lambda q: (-q["price"], -q["rating"]))

        def option(p, q, qty):
            return {"from": {"sku": p["sku"], "name": p["name"], "price": p["price"], "rating": p["rating"], "qty": qty,
                             "image": p.get("image")},
                    "to": {"sku": q["sku"], "name": q["name"], "price": q["price"], "rating": q["rating"],
                           "image": q.get("image"), "brand": q["brand"]},
                    "saving": (p["price"] - q["price"]) * qty, "rating_change": round(q["rating"] - p["rating"], 1)}

        if not need:       # under budget: just show the best-value alternatives
            opts = [option(p, cands[s][len(cands[s]) // 2], qty) for s, (p, qty) in lines.items() if cands[s]]
            return {"over_by": 0, "plan": sorted(opts, key=lambda o: -o["saving"])[:3], "saves": 0, "fits": True,
                    "others": [], "strategy": "none needed"}
        single = []
        for s_, (p, qty) in lines.items():
            fit = [q for q in cands[s_] if (p["price"] - q["price"]) * qty >= need]
            if fit:
                q = max(fit, key=lambda q: (q["price"], q["rating"]))      # smallest change that still fits
                single.append(option(p, q, qty))
        if single:
            single.sort(key=lambda o: (o["saving"], -o["to"]["rating"]))
            return {"over_by": need, "plan": [single[0]], "saves": single[0]["saving"], "fits": True,
                    "others": single[1:3], "strategy": "one swap - the smallest change that fits"}
        plan, saved = [], 0
        best = sorted((option(p, min(cands[s_], key=lambda q: q["price"]), qty)
                       for s_, (p, qty) in lines.items() if cands[s_]), key=lambda o: -o["saving"])
        for o in best:
            if saved >= need:
                break
            plan.append(o)
            saved += o["saving"]
        return {"over_by": need, "plan": plan, "saves": saved, "fits": saved >= need, "others": [],
                "strategy": "several swaps - no single swap was enough"}

    @serialized
    def swap_item(self, cid: str, from_sku: str, to_sku: str) -> dict:
        cart = self._cart(cid)
        it = next((x for x in cart["items"] if x["sku"] == (from_sku or "").upper()), None)
        q = self.catalog.get(to_sku)
        if not it or not q:
            raise CommerceError("not_in_cart", "That swap is no longer possible.")
        if not best_fulfilment(self.holds.available_stock(q, exclude_owner=cid), None, it["qty"]):
            raise CommerceError("out_of_stock", f"{q['name']} is out of stock.")
        it["sku"] = q["sku"]
        cart["negotiation"] = None
        self._save_cart(cart)
        self.audit.record(f"user:{cid}", "cart.swap", {"from": from_sku, "to": q["sku"]})
        return self.cart_view(cid)

    @serialized
    def add_to_cart(self, cid: str, sku: str, qty: int = 1) -> dict:
        p = self.catalog.get(sku)
        if not p:
            raise CommerceError("not_found", f"Product {sku} does not exist.")
        if type(qty) is not int or qty < 1:
            raise CommerceError("invalid_quantity", "Add a positive whole number of items.")
        cart = self._cart(cid)
        existing = next((it for it in cart["items"] if it["sku"] == p["sku"]), None)
        new_qty = qty + (existing["qty"] if existing else 0)
        if best_fulfilment(self.holds.available_stock(p, exclude_owner=cid), None, new_qty) is None:
            held = self.holds.units_held(p["sku"])
            raise CommerceError("out_of_stock", f"{p['name']} does not have {new_qty} units in stock"
                                + (f" ({held} reserved in other shoppers' checkouts)." if held else "."))
        if existing:
            existing["qty"] = new_qty
        else:
            cart["items"].append({"sku": p["sku"], "qty": qty})
        cart["negotiation"] = None   # basket changed: previous quote no longer applies
        self._save_cart(cart)
        return self.cart_view(cid)

    @serialized
    def update_cart_item(self, cid: str, sku: str, qty: int) -> dict:
        cart = self._cart(cid)
        sku = (sku or "").upper()
        if type(qty) is not int or qty < 0:
            raise CommerceError("invalid_quantity", "Use a whole number of items, or zero to remove.")
        if qty == 0:
            cart["items"] = [it for it in cart["items"] if it["sku"] != sku]
        else:
            it = next((it for it in cart["items"] if it["sku"] == sku), None)
            if not it:
                raise CommerceError("not_in_cart", f"{sku} is not in the cart.")
            product = self.catalog.get(sku)
            if not product or not best_fulfilment(self.holds.available_stock(product, exclude_owner=cid), None, qty):
                raise CommerceError("out_of_stock", f"No warehouse can supply {qty} units of {sku}.")
            it["qty"] = qty
        cart["negotiation"] = None
        self._save_cart(cart)
        return self.cart_view(cid)

    def remove_from_cart(self, cid: str, sku: str) -> dict:
        return self.update_cart_item(cid, sku, 0)

    @serialized
    def clear_cart(self, cid: str, skus: list[str] | None = None) -> None:
        if not skus:
            self.store.delete("carts", cid)
            return
        cart = self._cart(cid)
        cart["items"] = [it for it in cart["items"] if it["sku"] not in set(skus)]
        cart["negotiation"] = None
        cart["coupon"], cart["coupon_removed"] = None, False   # the next order starts with the best voucher again
        if cart["items"]:
            self._save_cart(cart)
        else:
            self.store.delete("carts", cid)

    @serialized
    def set_speed(self, cid: str, speed: str) -> dict:
        cart = self._cart(cid)
        cart["speed"] = "express" if speed == "express" else "standard"
        self._save_cart(cart)
        return self.cart_view(cid)

    def vouchers(self, cid: str, skus: list[str] | None = None) -> list[dict]:
        cart = self._cart(cid)
        lines = self._lines(cart)
        if skus:
            wanted = {x.upper() for x in skus}
            lines = [li for li in lines if li["sku"] in wanted]
        return voucher_options(lines, self.catalog.products, self.customer(cid), cart.get("coupon"))

    def product_vouchers(self, cid: str, sku: str) -> list[dict]:
        p = self.catalog.get(sku)
        return product_vouchers(p, self.catalog.products, self.customer(cid)) if p else []

    @serialized
    def apply_coupon(self, cid: str, code: str, skus: list[str] | None = None) -> dict:
        """Apply one voucher by code (vouchers don't stack; a new one replaces the old)."""
        code = (code or "").strip().upper()
        if code not in COUPON_BY_CODE:
            raise CommerceError("voucher_unknown", f"There is no voucher called {code or 'that'}.")
        opt = next(o for o in self.vouchers(cid, skus) if o["code"] == code)
        if not opt["eligible"]:
            raise CommerceError("voucher_not_applicable", f"{code} doesn't apply to this order yet: {opt['hint']}.")
        cart = self._cart(cid)
        cart["coupon"], cart["coupon_removed"] = code, False
        cart["negotiation"] = None          # the merchant re-prices against the new voucher
        self._save_cart(cart)
        self.audit.record(f"user:{cid}", "voucher.applied", {"customer": cid, "code": code, "saving": opt["saving"]})
        view = self.cart_view(cid, skus)
        view["coupon_result"] = {"code": code, "label": opt["label"], "saving": opt["saving"]}
        return view

    @serialized
    def remove_coupon(self, cid: str) -> dict:
        cart = self._cart(cid)
        cart["coupon"], cart["coupon_removed"] = None, True
        cart["negotiation"] = None
        self._save_cart(cart)
        return self.cart_view(cid)

    @serialized
    def apply_best_coupon(self, cid: str) -> dict:
        cart = self._cart(cid)
        lines = self._lines(cart)
        current = self.cart_view(cid)
        if current["negotiated"] and current["price_paths"][0].get("negotiated"):
            current["coupon_result"] = current["coupon"] or {"message": "Kept the cheaper negotiated price."}
            return current
        best = best_coupon(lines, self.catalog.products, self.customer(cid))
        cart["coupon"] = best["code"] if best else None
        cart["coupon_removed"] = False
        cart["negotiation"] = None
        self._save_cart(cart)
        view = self.cart_view(cid)
        view["coupon_result"] = best or {"message": "No coupon applies to this cart."}
        return view

    @serialized
    def negotiate_price(self, cid: str, requested_pct: float, justification: str = "",
                        skus: list[str] | None = None) -> dict:
        cart = self._cart(cid)
        lines = self._lines(cart)
        if skus:                                   # buy-now checkout: negotiate only those items
            wanted = {x.upper() for x in skus}
            lines = [li for li in lines if li["sku"] in wanted]
        if not lines:
            raise CommerceError("empty_cart", "The cart is empty.")
        c = self.customer(cid)
        view = self.cart_view(cid, skus)
        neg_basket = sorted([li["sku"], li["qty"]] for li in lines)
        if (cart.get("negotiation") or {}).get("basket") not in (None, neg_basket):
            cart["negotiation"] = None             # a different basket starts a fresh negotiation
        coupon_amt = view["coupon"]["saving"] if view["coupon"] else 0
        neg = cart.get("negotiation") or {"rounds": 0, "log": []}
        if neg["rounds"] >= self.negotiator.max_rounds:
            return {"status": "closed", "message": "Negotiation already concluded for this basket.", "cart": view}
        neg["rounds"] += 1
        result = self.negotiator.negotiate(lines, self.catalog.products, c, requested_pct, neg["rounds"], coupon_amt)
        neg["basket"] = neg_basket
        neg["log"].append({"round": neg["rounds"], "shopper_agent": f"Requested {float(requested_pct):.1f}% off. {justification}".strip(),
                           "merchant_agent": result["message"], "status": result["status"],
                           "offer_amount": result["offer_amount"]})
        if result.get("quote"):
            after = view["subtotal"] - coupon_amt - result["offer_amount"]
            proposed = after + delivery_fee(after, view["speed"] == "express")
            if proposed < view["total"]:
                neg["quote"] = result["quote"]
            else:
                result.pop("quote")
                result.update(status="declined", final=True, message="Kept the current total. The offer does not reduce the delivered price.")
                neg["log"][-1].update(status="declined", merchant_agent=result["message"])
        if result["final"]:
            neg["rounds"] = self.negotiator.max_rounds
        cart["negotiation"] = neg
        self._save_cart(cart)
        self.audit.record("merchant_agent", "negotiation.round",
                          {"customer": cid, "round": len(neg["log"]), "requested_pct": requested_pct,
                           "status": result["status"], "offer_amount": result["offer_amount"]})
        out = {k: v for k, v in result.items() if k != "quote"}
        out["cart"] = self.cart_view(cid, skus)
        return out

    @serialized
    def auto_negotiate(self, cid: str, skus: list[str] | None = None) -> dict:
        """The shopper's agent haggles with the merchant's agent (at most 3 rounds) using honest arguments only:
        loyalty tier, basket size and quantity. Used by the checkout page's Negotiate button."""
        c = self.customer(cid)
        before = self.cart_view(cid, skus)
        if not before["items"]:
            raise CommerceError("empty_cart", "Nothing to negotiate: the cart has no matching items.")
        just = [f"{c.get('loyalty_tier', 'regular').title()} member"]
        if before["subtotal"] >= 5000:
            just.append(f"basket of {inr(before['subtotal'])}")
        if any(li["qty"] >= 3 for li in before["items"]):
            just.append("multi-unit purchase")
        justification = "; ".join(just)
        ask, result, rounds = 10.0, {}, []
        for _ in range(3):
            result = self.negotiate_price(cid, ask, justification, skus)
            rounds.append(result)
            if result.get("status") in {"accepted", "final_offer", "declined", "closed"}:
                break
            offer = float(result.get("offer_pct") or 0)
            ask = round((offer + ask) / 2, 1) if offer < ask - 1 else offer
        after = self.cart_view(cid, skus)
        cart = self._cart(cid)
        return {"status": result.get("status"), "message": result.get("message"),
                "log": (cart.get("negotiation") or {}).get("log", []),
                "saved": after["negotiated"]["amount"] if after.get("negotiated") else 0,
                "before_total": before["total"], "after_total": after["total"]}

    # ============================================================= checkout
    def _month_spend(self, cid: str) -> float:
        start = self.clock.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return sum(o["totals"]["total"] for o in self.store.list("orders", owner=cid)
                   if parse_dt(o["placed_at"]) >= start and not o.get("cancelled"))

    @staticmethod
    def address_fingerprint(addr):
        return sha256_b64(json.dumps({k: v for k, v in addr.items() if k not in ("used_before", "default")}, sort_keys=True))

    def recheck(self, doc):
        """Revalidate volatile facts before signing shopper mandates."""
        ch, cid = doc["checkout"], doc["customer_id"]
        customer = self.customer(cid)
        ship = ch["shipping"]
        try:
            addr = self.address(customer, ship["address_id"])
        except CommerceError:
            return "The delivery address was removed."
        if self.address_fingerprint(addr) != ship.get("address_hash"):
            return "The delivery address changed."
        if not self.holds.get(doc["id"]):     # reservation timed out: take it again if the units are still free
            try:
                self.holds.reserve(doc["id"], cid, [(self.catalog.get(li["sku"]), addr["pincode"], li["qty"])
                                                    for li in ch["line_items"]], HOLD_TTL_MIN)
            except HoldError as e:
                return f"Your 10-minute reservation ran out and {e.message[0].lower() + e.message[1:]}"
        for line in ch["line_items"]:
            p = self.catalog.get(line["sku"])
            choice = p and best_fulfilment(self.holds.available_stock(p, exclude_ref=doc["id"]), addr["pincode"], line["qty"])
            if not choice or choice[1] - int(ship["speed"] == "express" and choice[1] > 1) > ship["days"]:
                return "Stock or delivery availability changed."
            if p["price"] != line["unit_price"]:
                return "An item price changed."
        if doc["meta"].get("source") != "replenishment":
            view = self.cart_view(cid, [li["sku"] for li in ch["line_items"]])
            basket = lambda items: sorted((i["sku"], i["qty"]) for i in items)
            if (basket(view["items"]) != basket(ch["line_items"]) or view["total"] != ch["totals"]["total"]
                    or view["speed"] != ship["speed"] or (view["coupon"] or {}).get("code") != ch["coupon_code"]
                    or (view["negotiated"] or {}).get("amount", 0) != ch["totals"]["negotiated"]):
                return "Your cart or discounts changed."
        decision = self.guardian.evaluate_checkout(
            customer, ch, month_spend=self._month_spend(cid), address_used_before=addr.get("used_before", False),
            products=self.catalog.products, human_present=True, agent=doc["meta"].get("agent"), now=self.clock.now())
        if decision.blocked or set(decision.requirements) - set(doc["policy"]["requirements"]):
            return "Your spending limits or approval requirements changed."
        return None

    def build_checkout(self, cid: str, lines: list[dict], totals: dict, address_id: str | None,
                       payment_method_id: str | None, speed: str = "standard", coupon_code: str | None = None,
                       human_present: bool = True, open_mandate: dict | None = None, meta: dict | None = None) -> dict:
        c = self.customer(cid)
        addr = self.address(c, address_id)
        pm = self.payment_method(c, payment_method_id)
        if pm["type"] == "cod":
            cod = self.cod_check(lines, totals["total"])
            if not cod["available"]:
                raise CommerceError("cod_unavailable", f"Pay on Delivery isn't possible for this order: {cod['reason']}.")
        days = 0
        for li in lines:
            p = self.catalog.get(li["sku"])
            f = best_fulfilment(self.holds.available_stock(p, exclude_owner=cid), addr["pincode"], li["qty"])
            if not f:
                held = self.holds.units_held(p["sku"])
                raise CommerceError("out_of_stock", f"{p['name']} is out of stock for delivery to {addr['pincode']}"
                                    + (f" - the remaining unit{'s are' if held > 1 else ' is'} reserved in another shopper's "
                                       f"checkout and returns to sale if they don't pay within {HOLD_TTL_MIN} minutes." if held else "."))
            days = max(days, f[1])
        if speed == "express" and days > 1:
            days -= 1
        now = self.clock.now()
        checkout = {
            "id": _id("chk"), "customer_id": cid, "merchant": MERCHANT["id"], "currency": "INR",
            "line_items": [{"sku": li["sku"], "name": li["name"], "qty": li["qty"], "unit_price": li["unit_price"],
                            "line_total": li["unit_price"] * li["qty"]} for li in lines],
            "totals": totals, "coupon_code": coupon_code,
            "shipping": {"address_id": addr["id"], "address_hash": self.address_fingerprint(addr), "label": addr["label"], "city": addr["city"], "pincode": addr["pincode"],
                         "speed": speed, "days": days, "eta": (now + timedelta(days=days)).date().isoformat()},
            "payment_method": {"id": pm["id"], "type": pm["type"], "label": pm["label"]},
            "created_at": now.isoformat(),
        }
        checkout_jwt = self.mandates.issue_checkout(checkout)
        decision = self.guardian.evaluate_checkout(
            c, checkout, month_spend=self._month_spend(cid),
            address_used_before=addr.get("used_before", False), products=self.catalog.products,
            human_present=human_present, open_mandate=open_mandate, agent=(meta or {}).get("agent"), now=now)
        status = "blocked" if decision.blocked else ("ready" if decision.decision == "ALLOW" else "awaiting_approval")
        if status != "blocked":
            # reserve the units for this checkout (atomic, all lines or none) so nobody else can buy them meanwhile
            self.holds.release_owner(cid, {li["sku"] for li in lines})
            try:
                self.holds.reserve(checkout["id"], cid, [(self.catalog.get(li["sku"]), addr["pincode"], li["qty"])
                                                         for li in lines], HOLD_TTL_MIN)
            except HoldError as e:
                raise CommerceError("out_of_stock", e.message)
        doc = {"id": checkout["id"], "customer_id": cid, "checkout": checkout, "jwt": checkout_jwt,
               "policy": decision.to_dict(), "status": status, "human_present": human_present,
               "created_at": now.isoformat(), "meta": meta or {}}
        self.store.put("checkouts", checkout["id"], doc, cid)
        self.audit.record("guardian", "policy.checkout", {"customer": cid, "checkout": checkout["id"],
                                                          "total": totals["total"], "decision": decision.decision,
                                                          "trace": decision.trace})
        if decision.decision in {"ESCALATE", "REQUIRE_KYC"} and human_present:
            self.create_escalation("kyc" if decision.decision == "REQUIRE_KYC" else "policy", cid,
                                   amount=totals["total"], checkout_id=checkout["id"],
                                   reason="; ".join(t["message"] for t in decision.trace
                                                    if t["outcome"] in {"ESCALATE", "REQUIRE_KYC"}),
                                   policy_trace=decision.trace)
        return doc

    @serialized
    def create_checkout(self, cid: str, address_id: str | None = None, payment_method_id: str | None = None,
                        speed: str | None = None, skus: list[str] | None = None, agent: dict | None = None) -> dict:
        """Checkout the whole cart, or only `skus` ("buy now" for specific items)."""
        cart = self._cart(cid)
        speed = speed or cart.get("speed", "standard")
        if speed != cart.get("speed", "standard"):
            self.set_speed(cid, speed)
        view = self.cart_view(cid, skus)
        if not view["items"]:
            raise CommerceError("empty_cart", "Nothing to check out: the cart has no matching items.")
        if not view["coupon"] and not view.get("negotiated") and not cart.get("coupon_removed"):
            # the agent applies the best voucher for the shopper (they can change or remove it on the order page)
            best = best_coupon(view["items"], self.catalog.products, self.customer(cid))
            if best:
                cart = self._cart(cid)            # re-read: set_speed above may have saved a newer cart
                cart["coupon"] = best["code"]
                self._save_cart(cart)
                view = self.cart_view(cid, skus)
        totals = {"subtotal": view["subtotal"], "coupon": view["coupon"]["saving"] if view["coupon"] else 0,
                  "negotiated": view["negotiated"]["amount"] if view["negotiated"] else 0,
                  "discount": view["discount"], "shipping": view["shipping"], "total": view["total"]}
        doc = self.build_checkout(cid, view["items"], totals, address_id, payment_method_id, speed,
                                  view["coupon"]["code"] if view["coupon"] else None,
                                  meta={"agent": agent} if agent else None)
        return self.checkout_summary(doc)

    def checkout_summary(self, doc: dict) -> dict:
        ch = doc["checkout"]
        lines = [dict(li, line_total=li["unit_price"] * li["qty"]) for li in ch["line_items"]]
        return {"hold": self.holds.view(self.holds.get(doc["id"])),
                "tax": gst_breakdown(lines, self.catalog.products, ch["totals"].get("discount", 0), ch["totals"].get("shipping", 0)),"checkout_id": doc["id"], "status": doc["status"], "total": ch["totals"]["total"],
                "totals": ch["totals"], "items": ch["line_items"], "shipping": ch["shipping"],
                "payment_method": ch["payment_method"], "policy": doc["policy"], "coupon_code": ch.get("coupon_code"),
                "merchant_signature": doc["jwt"][-16:], "expires_in_min": self.mandates.CHECKOUT_TTL_MIN}

    def get_checkout(self, cid: str, checkout_id: str) -> dict:
        doc = self.store.get("checkouts", checkout_id)
        if not doc or doc["customer_id"] != cid:
            raise CommerceError("not_found", "Checkout not found.")
        return doc

    # ============================================================== payment
    def process_payment(self, doc: dict, signed: dict, idempotency_key: str, open_mandate_jwt: str | None = None) -> dict:
        """Merchant Payment Processor: verifies the full mandate chain deterministically."""
        idem = self.store.kv_get(f"idem:{idempotency_key}")
        if idem:
            return idem
        cid = doc["customer_id"]

        def fail(code: str, msg: str) -> dict:
            res = {"ok": False, "code": code, "message": msg}
            self.audit.record("payment_processor", "payment.rejected", {"checkout": doc["id"], "code": code, "message": msg})
            return res

        try:
            chk = self.mandates.verify(doc["jwt"], expected_signer="merchant")
            cm = self.mandates.verify(signed["checkout_mandate"])
            pm = self.mandates.verify(signed["payment_mandate"])
        except MandateError as e:
            return fail(e.code, e.message)
        signer = cm["_signer"]
        if pm["_signer"] != signer:
            return fail("signer_mismatch", "Checkout and payment mandates were signed by different parties.")
        om = None
        if signer == f"user:{cid}":
            pass
        elif signer == "agent":
            if not open_mandate_jwt:
                return fail("no_authority", "Agent-signed mandate without a standing (open) mandate.")
            try:
                om = self.mandates.verify(open_mandate_jwt, expected_signer=f"user:{cid}")
            except MandateError as e:
                return fail(e.code, "Open mandate invalid: " + e.message)
            if cm.get("open_mandate") != om["jti"] or pm.get("open_mandate") != om["jti"]:
                return fail("mandate_ref", "Closed mandates do not reference the open mandate.")
            c = om["constraints"]
            if not {li["sku"] for li in chk["checkout"]["line_items"]}.issubset(set(c.get("allowed_skus", []))):
                return fail("constraint_sku", "Item not covered by the open mandate.")
            if pm["payment_amount"]["amount"] > c.get("max_amount_minor", 0):
                return fail("constraint_amount", "Amount exceeds the open mandate's limit.")
            if pm["payment_instrument"]["id"] not in c.get("allowed_instruments", []):
                return fail("constraint_instrument", "Payment instrument not allowed by the open mandate.")
            uses = int(self.store.kv_get(f"om_uses:{om['jti']}", 0) or 0)
            if uses >= int(c.get("max_occurrences", 1)):
                return fail("constraint_recurrence", "Open mandate has reached its maximum occurrences.")
        else:
            return fail("wrong_signer", f"Signer {signer} is not authorised for customer {cid}.")
        tx = sha256_b64(doc["jwt"])
        if cm.get("checkout_hash") != tx or pm.get("transaction_id") != tx:
            return fail("hash_mismatch", "Mandates are not bound to this checkout (hash mismatch).")
        expected_minor = int(round(chk["checkout"]["totals"]["total"] * 100))
        if pm["payment_amount"]["amount"] != expected_minor:
            return fail("amount_mismatch", "Payment amount differs from the merchant-signed checkout total.")
        if pm["payee"]["id"] != MERCHANT["id"]:
            return fail("payee_mismatch", "Payee is not the merchant of record.")
        customer = self.customer(cid)
        instrument = next((p for p in self.methods(customer) if p["id"] == pm["payment_instrument"]["id"]), None)
        if not instrument:
            return fail("instrument_unknown", "Payment instrument does not belong to this customer.")
        if not (self.mandates.mark_used(cm["jti"]) and self.mandates.mark_used(pm["jti"])):
            return fail("replay", "Mandate already used (replay blocked).")
        if instrument["token"].startswith("tok_decline"):
            return fail("card_declined", f"{instrument['label']} was declined by the issuer (simulated).")
        if om:
            self.store.kv_incr(f"om_uses:{om['jti']}")
        now = self.clock.now()
        cod = instrument["type"] == "cod"
        payment = {"id": _id("pay"), "checkout_id": doc["id"], "amount": chk["checkout"]["totals"]["total"],
                   "currency": "INR", "status": "due_on_delivery" if cod else "captured", "cod": cod,
                   "instrument": "Pay on Delivery" if cod else instrument["label"], "captured_at": now.isoformat(),
                   "checkout_hash": tx, "checkout_mandate": cm["jti"], "payment_mandate": pm["jti"],
                   "signer": signer, "open_mandate": om["jti"] if om else None}
        receipt = self.mandates.sign({"iss": "processor", "jti": payment["id"], "iat": int(now.timestamp()),
                                      "payment": payment}, "processor")
        payment["receipt"] = receipt
        self.store.put("payments", payment["id"], payment, cid)
        result = {"ok": True, "payment": payment}
        self.store.kv_set(f"idem:{idempotency_key}", result)
        self.audit.record("payment_processor", "payment.captured",
                          {"customer": cid, "checkout": doc["id"], "amount": payment["amount"], "signer": signer,
                           "checkout_hash": tx, "mandates": [cm["jti"], pm["jti"]]})
        return result

    # =============================================================== orders
    def create_order(self, doc: dict, payment: dict, source: str) -> dict:
        ch = doc["checkout"]
        cid = doc["customer_id"]
        seq = int(self.store.kv_incr("order_seq"))
        oid = f"ORD-{seq}"
        now = self.clock.now()
        days = ch["shipping"]["days"]
        hold = self.holds.get(doc["id"])
        held_wh = {ln["sku"]: ln["wh"] for ln in (hold or {}).get("lines", [])}
        for li in ch["line_items"]:
            p = self.catalog.get(li["sku"])
            wh = held_wh.get(li["sku"])
            if wh and p["stock"].get(wh, 0) >= li["qty"]:
                f = (wh, 0)          # ship from the warehouse that held the units
            else:
                f = best_fulfilment(self.holds.available_stock(p, exclude_ref=doc["id"]), ch["shipping"]["pincode"], li["qty"])
            if f:
                p["stock"][f[0]] -= li["qty"]
                self.store.put("products", p["sku"], p)
        self.holds.release(doc["id"], "consumed")
        prod_map = self.catalog.products
        order = {
            "id": oid, "customer_id": cid, "placed_at": now.isoformat(),
            "items": [{"sku": li["sku"], "name": li["name"], "qty": li["qty"], "unit_price": li["unit_price"],
                       "subcategory": prod_map[li["sku"]]["subcategory"], "emoji": prod_map[li["sku"]]["emoji"]}
                      for li in ch["line_items"]],
            "totals": {"subtotal": ch["totals"]["subtotal"], "discount": ch["totals"]["discount"],
                       "shipping": ch["totals"]["shipping"], "total": ch["totals"]["total"]},
            "currency": "INR",
            "shipping": {"address_id": ch["shipping"]["address_id"], "city": ch["shipping"]["city"],
                         "pincode": ch["shipping"]["pincode"], "speed": ch["shipping"]["speed"], "carrier": CARRIER,
                         "awb": f"BRL{8800000 + seq * 41}"},
            "payment": {"payment_id": payment["id"], "method_label": payment["instrument"], "status": payment["status"],
                        "cod": bool(payment.get("cod"))},
            "timeline": build_timeline(now, days), "promised_eta": ch["shipping"]["eta"], "eta": ch["shipping"]["eta"],
            "exception": None, "return": None, "source": source,
            "mandates": {"checkout_hash": payment["checkout_hash"], "checkout_mandate": payment["checkout_mandate"],
                         "payment_mandate": payment["payment_mandate"], "signer": payment["signer"],
                         "open_mandate": payment.get("open_mandate")},
        }
        self.store.put("orders", oid, order, cid)
        c = self.customer(cid)
        for a in c["addresses"]:
            if a["id"] == ch["shipping"]["address_id"]:
                a["used_before"] = True
        self.save_customer(c)
        doc["status"] = "completed"
        doc["order_id"] = oid
        self.store.put("checkouts", doc["id"], doc, cid)
        self.audit.record("orders", "order.created", {"customer": cid, "order": oid, "total": order["totals"]["total"],
                                                      "source": source})
        return order

    def _order(self, cid: str, order_id: str) -> dict:
        o = self.store.get("orders", (order_id or "").strip().upper())
        if not o or o["customer_id"] != cid:
            raise CommerceError("not_found", f"Order {order_id} was not found on your account.")
        return o

    def order_view(self, o: dict, detail: bool = False) -> dict:
        now = self.clock.now()
        st = current_status(o, now)
        view = {"order_id": o["id"], "placed_at": o["placed_at"][:10], "status": st["status"], "status_label": st["label"],
                "eta": o["eta"], "total": o["totals"]["total"],
                "items": [f"{i['emoji']} {i['name']} x{i['qty']}" for i in o["items"]],
                "source": o.get("source", "seed")}
        if o.get("exception"):
            view["delayed"] = True
            view["delay_reason"] = o["exception"]["reason"]
            view["original_eta"] = o["promised_eta"]
        if o.get("return"):
            view["return"] = {k: o["return"][k] for k in ("rma", "status", "refund_amount", "refund_status") if k in o["return"]}
        if o["payment"].get("cod"):
            view["pay_on_delivery"] = True
        if detail:
            view["carrier"] = o["shipping"]["carrier"]
            view["tracking_number"] = o["shipping"]["awb"]
            view["ship_to"] = f"{o['shipping']['city']} {o['shipping']['pincode']}"
            view["payment"] = o["payment"]["method_label"]
            if o["payment"].get("cod"):
                view["payment_due"] = (0 if st["status"] in ("delivered", "cancelled", "refunded") or o.get("return")
                                       else o["totals"]["total"])
            view["timeline"] = [{"status": STATUS_LABELS.get(e["status"], e["status"]), "at": e["ts"][:16].replace("T", " "),
                                 **({"note": e["note"]} if e.get("note") else {})}
                                for e in sorted(o["timeline"], key=lambda e: e["ts"]) if parse_dt(e["ts"]) <= now]
            view["line_items"] = o["items"]
            view["totals"] = o["totals"]
            d = delivered_at(o, now)
            if d:
                view["delivered_on"] = d.date().isoformat()
        return view

    def list_orders(self, cid: str, status: str | None = None, limit: int = 10) -> list[dict]:
        orders = sorted(self.store.list("orders", owner=cid), key=lambda o: o["placed_at"], reverse=True)
        views = [self.order_view(o) for o in orders]
        if status:
            s = status.lower()
            if s == "active":
                views = [v for v in views if v["status"] not in {"delivered", "cancelled", "refunded"}]
            elif s == "delayed":
                views = [v for v in views if v.get("delayed") and v["status"] != "delivered"]
            else:
                views = [v for v in views if v["status"] == s]
        return views[:limit]

    def get_order(self, cid: str, order_id: str) -> dict:
        return self.order_view(self._order(cid, order_id), detail=True)

    def track_order(self, cid: str, order_id: str) -> dict:
        return self.get_order(cid, order_id)

    @serialized
    def cancel_order(self, cid: str, order_id: str, reason: str = "") -> dict:
        o = self._order(cid, order_id)
        now = self.clock.now()
        st = current_status(o, now)["status"]
        if st not in CANCELLABLE:
            raise CommerceError("not_cancellable",
                                f"Order {o['id']} is already '{STATUS_LABELS.get(st, st)}' and cannot be cancelled. "
                                "You can request a return after delivery.")
        cod = bool(o["payment"].get("cod"))
        o["timeline"] = [e for e in o["timeline"] if parse_dt(e["ts"]) <= now] + [
            {"status": "cancelled", "ts": now.isoformat(), "note": reason or "Cancelled by shopper"}] + ([] if cod else [
            {"status": "refunded", "ts": (now + timedelta(minutes=1)).isoformat(),
             "note": f"Refund of {inr(o['totals']['total'])} to {o['payment']['method_label']}"}])
        o["cancelled"] = True
        o["return"] = {"rma": None, "status": "cancelled", "refund_amount": 0 if cod else o["totals"]["total"],
                       "refund_status": "nothing was charged (Pay on Delivery)" if cod else "processed"}
        self.store.put("orders", o["id"], o, cid)
        self.audit.record("post_purchase_agent", "order.cancelled", {"customer": cid, "order": o["id"]})
        self.notify(cid, "order", f"Order {o['id']} cancelled",
                    "Nothing was charged - it was a Pay on Delivery order." if cod else
                    f"Refund of {inr(o['totals']['total'])} initiated to {o['payment']['method_label']}.")
        return self.get_order(cid, o["id"])

    def request_return(self, cid: str, order_id: str, reason: str, sku: str | None = None) -> dict:
        o = self._order(cid, order_id)
        now = self.clock.now()
        if o.get("return"):
            raise CommerceError("already_returned", f"Order {o['id']} already has a return ({o['return']['status']}).")
        d = delivered_at(o, now)
        if not d:
            raise CommerceError("not_delivered", f"Order {o['id']} has not been delivered yet; you can cancel or wait.")
        items = [i for i in o["items"] if not sku or i["sku"] == sku.upper()] or o["items"]
        window = min(self.catalog.get(i["sku"])["return_days"] for i in items)
        days_since = (now.date() - d.date()).days
        if days_since > window:
            raise CommerceError("window_closed", f"The {window}-day return window for order {o['id']} closed "
                                                 f"{days_since - window} day(s) ago (delivered {d.date().isoformat()}).")
        amount = sum(i["unit_price"] * i["qty"] for i in items)
        decision = self.guardian.evaluate_refund(amount, reason)
        rma = f"RMA-{o['id'].split('-')[1]}"
        if decision.decision == "ESCALATE":
            esc = self.create_escalation("refund", cid, amount=amount, order_id=o["id"], reason=reason,
                                         policy_trace=decision.trace)
            o["return"] = {"rma": rma, "status": "pending_review", "reason": reason, "refund_amount": amount,
                           "refund_status": "awaiting human review", "escalation_id": esc["id"]}
            o["timeline"].append({"status": "return_requested", "ts": now.isoformat(), "note": reason})
        else:
            o["return"] = {"rma": rma, "status": "approved", "reason": reason, "refund_amount": amount,
                           "refund_status": "scheduled"}
            o["timeline"] += [
                {"status": "return_requested", "ts": now.isoformat(), "note": reason},
                {"status": "return_picked_up", "ts": (now + timedelta(days=1)).isoformat()},
                {"status": "refunded", "ts": (now + timedelta(days=3)).isoformat(),
                 "note": f"Refund of {inr(amount)} to " + ("your UPI / bank account (paid on delivery)"
                                                           if o["payment"].get("cod") else o["payment"]["method_label"])},
            ]
        self.store.put("orders", o["id"], o, cid)
        self.audit.record("post_purchase_agent", "return.requested",
                          {"customer": cid, "order": o["id"], "amount": amount, "decision": decision.decision})
        return {"order_id": o["id"], "rma": rma, "refund_amount": amount, "return_status": o["return"]["status"],
                "policy": decision.to_dict(),
                "next_steps": ("A human reviewer will confirm this refund (above the automatic limit)."
                               if decision.decision == "ESCALATE" else
                               "Pickup tomorrow; refund 2 days after pickup.")}

    def spending_summary(self, cid: str, days: int = 30) -> dict:
        since = self.clock.now() - timedelta(days=int(days))
        orders = [o for o in self.store.list("orders", owner=cid) if parse_dt(o["placed_at"]) >= since and not o.get("cancelled")]
        by_cat: dict[str, int] = {}
        for o in orders:
            for i in o["items"]:
                cat = self.catalog.get(i["sku"])["category"]
                by_cat[cat] = by_cat.get(cat, 0) + i["unit_price"] * i["qty"]
        refunds = sum(o["return"]["refund_amount"] for o in orders
                      if o.get("return") and o["return"].get("refund_status") == "processed")
        total = sum(o["totals"]["total"] for o in orders)
        return {"days": int(days), "orders": len(orders), "total_spent": total, "refunds": refunds,
                "net_spent": total - refunds, "by_category": by_cat}

    def reorder_items(self, cid: str, order_id: str | None = None, sku: str | None = None) -> dict:
        if sku:
            sku = sku.upper()
            past = sorted((o for o in self.store.list("orders", owner=cid) if any(i["sku"] == sku for i in o["items"])),
                          key=lambda o: o["placed_at"], reverse=True)
            qty = next((i["qty"] for i in past[0]["items"] if i["sku"] == sku), 1) if past else 1
            return {"added": [sku], "cart": self.add_to_cart(cid, sku, qty)}
        o = self._order(cid, order_id) if order_id else max(self.store.list("orders", owner=cid), key=lambda x: x["placed_at"])
        added = []
        for i in o["items"]:
            self.add_to_cart(cid, i["sku"], i["qty"])
            added.append(i["sku"])
        return {"added": added, "from_order": o["id"], "cart": self.cart_view(cid)}

    # ======================================================== subscriptions
    def list_subscriptions(self, cid: str) -> list[dict]:
        out = []
        for s in self.store.list("subscriptions", owner=cid):
            out.append({k: s.get(k) for k in ("id", "sku", "name", "qty", "interval_days", "next_date", "status",
                                               "max_amount", "occurrences", "max_occurrences")}
                       | {"authorized": bool(s.get("open_mandate"))})
        return out

    def create_subscription(self, cid: str, sku: str, qty: int = 1, interval_days: int = 30,
                            max_amount: int | None = None) -> dict:
        p = self.catalog.get(sku)
        if not p:
            raise CommerceError("not_found", f"Product {sku} does not exist.")
        if int(interval_days) < 7 or int(interval_days) > 180:
            raise CommerceError("bad_interval", "Interval must be between 7 and 180 days.")
        existing = [s for s in self.store.list("subscriptions", owner=cid) if s["sku"] == p["sku"] and s["status"] != "cancelled"]
        if existing:
            raise CommerceError("exists", f"You already have subscription {existing[0]['id']} for {p['name']}.")
        c = self.customer(cid)
        pm = self.payment_method(c, None)
        cap = int(max_amount or round(p["price"] * int(qty) * 1.15))
        sub = {"id": f"SUB-{uuid.uuid4().hex[:5].upper()}", "customer_id": cid, "sku": p["sku"], "name": p["name"],
               "qty": int(qty), "interval_days": int(interval_days),
               "next_date": (self.clock.today() + timedelta(days=int(interval_days))).isoformat(),
               "status": "pending_authorization", "max_amount": cap, "payment_method_id": pm["id"],
               "address_id": self.address(c, None)["id"], "occurrences": 0, "max_occurrences": 12}
        self.store.put("subscriptions", sub["id"], sub, cid)
        return {"subscription": {k: sub[k] for k in ("id", "sku", "name", "qty", "interval_days", "next_date",
                                                        "status", "max_amount")},
                "requires_authorization": True,
                "message": (f"Standing order prepared: {p['name']} x{qty} every {interval_days} days, "
                            f"capped at {inr(cap)} per delivery. The shopper must authorise it on the approval screen.")}

    def authorize_subscription(self, cid: str, sub_id: str) -> dict:
        s = self.store.get("subscriptions", sub_id)
        if not s or s["customer_id"] != cid:
            raise CommerceError("not_found", "Subscription not found.")
        constraints = {"allowed_skus": [s["sku"]], "max_quantity": s["qty"], "max_amount_minor": int(s["max_amount"]) * 100,
                       "allowed_instruments": [s["payment_method_id"]], "allowed_payees": [MERCHANT["id"]],
                       "recurrence": {"interval_days": s["interval_days"]}, "max_occurrences": s["max_occurrences"]}
        s["open_mandate"] = self.mandates.issue_open_mandate(cid, constraints)
        s["status"] = "active"
        self.store.put("subscriptions", s["id"], s, cid)
        self.audit.record(f"user:{cid}", "mandate.open.signed", {"subscription": s["id"], "constraints": constraints})
        return s

    def update_subscription(self, cid: str, subscription_id: str, action: str, value: int | None = None) -> dict:
        s = self.store.get("subscriptions", (subscription_id or "").upper())
        if not s or s["customer_id"] != cid:
            raise CommerceError("not_found", f"Subscription {subscription_id} not found.")
        nd = datetime.fromisoformat(s["next_date"]).date()
        action = (action or "").lower()
        if action == "skip":
            s["next_date"] = (nd + timedelta(days=s["interval_days"])).isoformat()
        elif action == "pause":
            s["status"] = "paused"
        elif action == "resume":
            s["status"] = "active" if s.get("open_mandate") else "pending_authorization"
        elif action == "cancel":
            s["status"] = "cancelled"
        elif action == "change_interval":
            if not value or int(value) < 7 or int(value) > 180:
                raise CommerceError("bad_interval", "Interval must be between 7 and 180 days.")
            s["next_date"] = (nd - timedelta(days=s["interval_days"]) + timedelta(days=int(value))).isoformat()
            if datetime.fromisoformat(s["next_date"]).date() <= self.clock.today():
                s["next_date"] = (self.clock.today() + timedelta(days=1)).isoformat()
            s["interval_days"] = int(value)
        elif action == "change_qty":
            if not value or int(value) < 1 or int(value) > 10:
                raise CommerceError("bad_qty", "Quantity must be between 1 and 10.")
            s["qty"] = int(value)
        else:
            raise CommerceError("bad_action", "Action must be skip, pause, resume, cancel, change_interval or change_qty.")
        self.store.put("subscriptions", s["id"], s, cid)
        self.audit.record("post_purchase_agent", "subscription.updated", {"customer": cid, "subscription": s["id"],
                                                                          "action": action, "value": value})
        return {k: s.get(k) for k in ("id", "name", "qty", "interval_days", "next_date", "status")}

    def predict_runout(self, cid: str) -> list[dict]:
        today = self.clock.today()
        subs = {s["sku"]: s for s in self.store.list("subscriptions", owner=cid) if s["status"] == "active"}
        latest: dict[str, tuple] = {}
        for o in self.store.list("orders", owner=cid):
            if o.get("cancelled"):
                continue
            for i in o["items"]:
                p = self.catalog.get(i["sku"])
                if p and p.get("consumable_days"):
                    if i["sku"] not in latest or o["placed_at"] > latest[i["sku"]][0]:
                        latest[i["sku"]] = (o["placed_at"], i["qty"], p)
        out = []
        for sku, (placed, qty, p) in latest.items():
            runout = parse_dt(placed).date() + timedelta(days=p["consumable_days"] * qty)
            days_left = (runout - today).days
            out.append({"sku": sku, "name": p["name"], "last_ordered": placed[:10], "estimated_runout": runout.isoformat(),
                        "days_left": days_left, "covered_by_subscription": sku in subs,
                        "next_delivery": subs[sku]["next_date"] if sku in subs else None,
                        "running_low": days_left <= 7 and sku not in subs})
        return sorted(out, key=lambda x: x["days_left"])

    # ================================================ support & escalations
    def create_support_ticket(self, cid: str, order_id: str, issue: str, category: str = "other") -> dict:
        o = self._order(cid, order_id)
        tid = f"TCK-{uuid.uuid4().hex[:6].upper()}"
        value = o["totals"]["total"]
        threshold = self.guardian.policy["returns"]["damaged_item_escalate_above"]
        escalate = category in {"damaged", "wrong_item", "missing_item"} and value > threshold
        ticket = {"id": tid, "customer_id": cid, "order_id": o["id"], "category": category, "issue": issue,
                  "status": "escalated" if escalate else "open", "created_at": self.clock.now().isoformat()}
        if escalate:
            esc = self.create_escalation("damaged_item", cid, amount=value, order_id=o["id"], reason=issue)
            ticket["escalation_id"] = esc["id"]
            ticket["resolution"] = "A human specialist will review photos and arrange a replacement or refund within 4 hours."
        elif category in {"damaged", "wrong_item", "missing_item"}:
            ticket["status"] = "resolved"
            ticket["resolution"] = "Replacement shipped at no cost (auto-approved under policy)."
        else:
            ticket["resolution"] = "Logged for the support team; response within 24 hours."
        self.store.put("tickets", tid, ticket, cid)
        self.audit.record("post_purchase_agent", "ticket.created", {"customer": cid, "ticket": tid, "order": o["id"],
                                                                    "category": category, "escalated": escalate})
        return ticket

    def create_escalation(self, kind: str, cid: str, amount: float = 0, order_id: str | None = None,
                          checkout_id: str | None = None, reason: str = "", policy_trace: list | None = None) -> dict:
        esc = {"id": f"ESC-{uuid.uuid4().hex[:6].upper()}", "kind": kind, "customer_id": cid,
               "customer_name": self.customer(cid)["name"], "amount": amount, "order_id": order_id,
               "checkout_id": checkout_id, "reason": reason, "policy_trace": policy_trace or [],
               "status": "open", "created_at": self.clock.now().isoformat()}
        self.store.put("escalations", esc["id"], esc, cid)
        self.store.kv_incr("metric.escalations")
        self.audit.record("guardian", "escalation.created", {"escalation": esc["id"], "kind": kind, "customer": cid,
                                                             "amount": amount})
        return esc

    def resolve_escalation(self, esc_id: str, decision: str, reviewer: str, note: str = "") -> dict:
        esc = self.store.get("escalations", esc_id)
        if not esc or esc["status"] != "open":
            raise CommerceError("not_found", "Escalation not found or already resolved.")
        approve = decision == "approve"
        esc.update({"status": "approved" if approve else "rejected", "resolved_by": reviewer,
                    "resolved_at": self.clock.now().isoformat(), "note": note})
        cid = esc["customer_id"]
        now = self.clock.now()
        if esc["kind"] == "refund" and esc.get("order_id"):
            o = self.store.get("orders", esc["order_id"])
            if approve:
                o["return"].update({"status": "approved", "refund_status": "scheduled"})
                o["timeline"] += [{"status": "return_picked_up", "ts": (now + timedelta(days=1)).isoformat()},
                                  {"status": "refunded", "ts": (now + timedelta(days=3)).isoformat(),
                                   "note": f"Refund of {inr(esc['amount'])} approved by reviewer"}]
                self.notify(cid, "return", f"Return approved for {o['id']}",
                            f"A reviewer approved your refund of {inr(esc['amount'])}. Pickup is scheduled for tomorrow.")
            else:
                o["return"].update({"status": "rejected", "refund_status": "not applicable"})
                self.notify(cid, "return", f"Return not approved for {o['id']}", note or "Please contact support.")
            self.store.put("orders", o["id"], o, cid)
        elif esc["kind"] == "kyc" and approve:
            c = self.customer(cid)
            c["kyc_verified"] = True
            self.save_customer(c)
            self.notify(cid, "identity", "Identity verified", "You can now buy age-restricted items. Ask CartPilot to retry checkout.")
        elif esc["kind"] == "damaged_item":
            self.notify(cid, "support", "Damaged item resolved" if approve else "Damaged item claim reviewed",
                        "A replacement has been dispatched." if approve else (note or "Our team will contact you."))
        self.store.put("escalations", esc_id, esc, cid)
        self.audit.record(f"human:{reviewer}", "escalation.resolved", {"escalation": esc_id, "decision": esc["status"],
                                                                        "note": note})
        return esc

    # ======================================================== notifications
    def notify(self, cid: str, kind: str, title: str, body: str, action: dict | None = None) -> dict:
        n = {"id": _id("ntf"), "customer_id": cid, "kind": kind, "title": title, "body": body,
             "ts": self.clock.now().isoformat(), "read": False, "action": action}
        self.store.put("notifications", n["id"], n, cid)
        return n

    def notifications(self, cid: str, limit: int = 20) -> list[dict]:
        return sorted(self.store.list("notifications", owner=cid), key=lambda n: n["ts"], reverse=True)[:limit]
