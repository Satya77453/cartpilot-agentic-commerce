"""Agentic Commerce Protocol (ACP) merchant endpoints - lets EXTERNAL AI agents (e.g. a ChatGPT-style shopping agent)
check out from this store without scraping it.

Implements the Agentic Checkout Spec (API-Version 2025-09-12) shapes:
  POST /acp/checkout_sessions                      create   -> 201, full checkout state
  POST /acp/checkout_sessions/{id}                 update   (items, fulfillment_address, fulfillment_option_id)
  GET  /acp/checkout_sessions/{id}                 read
  POST /acp/checkout_sessions/{id}/complete        complete with payment_data {token, provider}
  POST /acp/checkout_sessions/{id}/cancel          cancel   (405 if already completed / canceled)
  POST /acp/agentic_commerce/delegate_payment      Delegated Payment: the shopper grants a single-use, amount-capped,
                                                   session-bound token (the "allowance") to the agent
Amounts are integers in minor units (paise). Indian prices include GST, so each line's base_amount is the pre-tax
value and `tax` is the GST inside the price (base_amount - discount + tax = total, as the spec requires).

Everything an external agent does goes through the same guardrails as CartPilot's own agents: stock is held while the
session is ready for payment (no oversell), the guardian's spending limits apply, step-up (OTP) amounts cannot be
completed by an agent (returned as `requires_3ds`), mandates are signed and verified, and payment is idempotent.
Order events (order_created) are recorded with an HMAC signature as the spec's webhooks would be sent.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import timedelta

from .commerce.holds import HoldError
from .commerce.logistics import CARRIER, best_fulfilment
from .commerce.pricing import delivery_fee, gst_rate
from .commerce.service import CommerceError
from .store import parse_dt

API_VERSION = "2025-09-12"
OPTIONS = {"ship_standard": ("Standard", False), "ship_express": ("Express", True)}


class ACPError(Exception):
    def __init__(self, status: int, code: str, message: str, param: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.param = status, code, message, param

    def body(self) -> dict:
        b = {"type": "invalid_request", "code": self.code, "message": self.message}
        if self.param:
            b["param"] = self.param
        return b


def _minor(rupees: float) -> int:
    return int(round(float(rupees) * 100))


class ACPMerchant:
    def __init__(self, platform):
        self.p = platform
        self.c = platform.commerce

    # ------------------------------------------------------------- plumbing
    def _load(self, cid: str, sid: str) -> dict:
        s = self.p.store.get("acp_sessions", sid)
        if not s or s["customer_id"] != cid:
            raise ACPError(404, "not_found", "Checkout session not found.")
        return s

    def _save(self, s: dict) -> None:
        self.p.store.put("acp_sessions", s["id"], s, s["customer_id"])

    def _log(self, s: dict, method: str, path: str, req: dict | None, res: dict, status: int, agent: str) -> None:
        log = self.p.store.kv_get("acp_log", []) or []
        log.append({"at": self.p.clock.now().isoformat(), "session": s.get("id"), "method": method, "path": path,
                    "status": status, "agent": agent, "request": req, "response_status": res.get("status")})
        self.p.store.kv_set("acp_log", log[-200:])

    def idempotent(self, key: str | None, body: dict, fn):
        """Same Idempotency-Key + same body -> same response; same key + different body -> 409."""
        if not key:
            return fn()
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
        seen = self.p.store.kv_get(f"acp_idem:{key}")
        if seen:
            if seen["digest"] != digest:
                raise ACPError(409, "request_not_idempotent", "This Idempotency-Key was used with a different request.")
            return seen["status"], seen["response"]
        status, res = fn()
        self.p.store.kv_set(f"acp_idem:{key}", {"digest": digest, "status": status, "response": res})
        return status, res

    # ----------------------------------------------------------- pricing
    def _address(self, cid: str, addr: dict | None) -> dict | None:
        """Map the ACP address to a saved address (by postcode); otherwise save it as a new one (the guardian treats
        a first-time address with extra care)."""
        if not addr:
            return None
        pin = str(addr.get("postal_code") or "").strip()
        for a in self.c.list_addresses(cid):
            if str(a.get("pincode")) == pin:
                return a
        try:
            book = self.c.add_address(cid, {"label": "Agent checkout", "name": addr.get("name", ""),
                                            "line1": addr.get("line_one", ""), "line2": addr.get("line_two", ""),
                                            "city": addr.get("city", ""), "state": addr.get("state", ""),
                                            "pincode": pin,
                                            "phone": addr.get("phone_number") or self.c.customer(cid).get("phone", "")})
        except CommerceError as e:
            raise ACPError(400, "invalid", e.message, "$.fulfillment_address")
        return next((a for a in book if str(a.get("pincode")) == pin), None)

    def _state(self, s: dict) -> dict:
        """Recompute the authoritative checkout state (every response carries it)."""
        cid = s["customer_id"]
        messages, lines, priced = [], [], []
        addr = self._address_cached(s)
        pin = addr["pincode"] if addr else None
        days = 0
        for i, it in enumerate(s["items"]):
            p = self.p.catalog.get(it["id"])
            qty = int(it["quantity"])
            if not p:
                messages.append({"type": "error", "code": "invalid", "param": f"$.line_items[{i}]", "content_type": "plain",
                                 "content": f"Item {it['id']} is not sold here."})
                continue
            avail = self.c.holds.available_stock(p, exclude_ref=s["id"], exclude_owner=cid)
            f = best_fulfilment(avail, pin, qty)
            if not f:
                messages.append({"type": "error", "code": "out_of_stock", "param": f"$.line_items[{i}]",
                                 "content_type": "plain", "content": f"{p['name']} is not available in that quantity."})
            else:
                days = max(days, f[1])
            gross = _minor(p["price"] * qty)
            rate = gst_rate(p)
            tax = int(round(gross * rate / (100 + rate)))
            lines.append({"id": f"li_{s['id'][-6:]}_{i}", "item": {"id": p["sku"], "quantity": qty},
                          "base_amount": gross - tax, "discount": 0, "subtotal": gross - tax, "tax": tax, "total": gross})
            priced.append({"sku": p["sku"], "name": p["name"], "qty": qty, "unit_price": p["price"],
                           "line_total": p["price"] * qty})
        items_gross = sum(li["total"] for li in lines)
        now = self.p.clock.now()
        options = []
        for oid, (title, express) in OPTIONS.items():
            fee = _minor(delivery_fee(items_gross / 100, express))
            d = max(1, days - 1) if express and days > 1 else max(1, days or 3)
            options.append({"type": "shipping", "id": oid, "title": title,
                            "subtitle": f"Arrives in {d}-{d + 1} days", "carrier": CARRIER,
                            "earliest_delivery_time": (now + timedelta(days=d)).isoformat(),
                            "latest_delivery_time": (now + timedelta(days=d + 1)).isoformat(),
                            "subtotal": fee, "tax": int(round(fee * 18 / 118)), "total": fee})
        chosen = next((o for o in options if o["id"] == s.get("fulfillment_option_id")), options[0])
        s["fulfillment_option_id"] = chosen["id"]
        tax = sum(li["tax"] for li in lines)
        base = sum(li["base_amount"] for li in lines)
        totals = [{"type": "items_base_amount", "display_text": "Item(s) total (excl. GST)", "amount": base},
                  {"type": "subtotal", "display_text": "Subtotal", "amount": base},
                  {"type": "tax", "display_text": "GST (included in prices)", "amount": tax},
                  {"type": "fulfillment", "display_text": "Delivery", "amount": chosen["total"]},
                  {"type": "total", "display_text": "Total", "amount": base + tax + chosen["total"]}]
        if not addr:
            messages.append({"type": "info", "param": "$.fulfillment_address", "content_type": "plain",
                             "content": "Add a delivery address to see delivery options and pay."})
        ready = bool(addr) and lines and not any(m["type"] == "error" for m in messages)
        status = s["status"] if s["status"] in ("completed", "canceled") else ("ready_for_payment" if ready else "not_ready_for_payment")
        s["status"] = status
        s["_priced"], s["_total_minor"] = priced, base + tax + chosen["total"]
        s["_speed"] = "express" if OPTIONS[chosen["id"]][1] else "standard"
        if status == "ready_for_payment":          # hold the units while the agent / shopper pays
            try:
                self.c.holds.reserve(s["id"], cid, [(self.p.catalog.get(li["sku"]), pin, li["qty"]) for li in priced],
                                     label="acp")
            except HoldError as e:
                s["status"] = status = "not_ready_for_payment"
                messages.append({"type": "error", "code": "out_of_stock", "content_type": "plain", "content": e.message})
        hold = self.c.holds.view(self.c.holds.get(s["id"]))
        base_url = s.get("_base", "")
        out = {"id": s["id"], "buyer": s.get("buyer"),
               "payment_provider": {"provider": "cartpilot", "supported_payment_methods": ["card", "upi"]},
               "status": status, "currency": "inr", "line_items": lines,
               "fulfillment_address": s.get("fulfillment_address"), "fulfillment_options": options,
               "fulfillment_option_id": chosen["id"], "totals": totals, "messages": messages,
               "links": [{"type": "terms_of_use", "url": f"{base_url}/legal/terms"},
                         {"type": "privacy_policy", "url": f"{base_url}/legal/privacy"},
                         {"type": "seller_shop_policies", "url": f"{base_url}/legal/returns"}]}
        if hold:
            out["messages"].append({"type": "info", "param": "$.line_items", "content_type": "plain",
                                    "content": f"Stock reserved for you for {-(-hold['seconds_left'] // 60)} min."})
        if s.get("order"):
            out["order"] = s["order"]
        return out

    def _address_cached(self, s: dict) -> dict | None:
        if not s.get("fulfillment_address"):
            return None
        if not s.get("_address_id"):
            a = self._address(s["customer_id"], s["fulfillment_address"])
            s["_address_id"] = a["id"] if a else None
        return next((a for a in self.c.list_addresses(s["customer_id"]) if a["id"] == s.get("_address_id")), None)

    # ---------------------------------------------------------- endpoints
    def create(self, cid: str, body: dict, base: str = "", agent: str = "external-agent") -> tuple[int, dict]:
        items = body.get("items") or []
        if not items or not all(isinstance(i, dict) and i.get("id") and int(i.get("quantity") or 0) > 0 for i in items):
            raise ACPError(400, "invalid", "items must be a non-empty list of {id, quantity>0}.", "$.items")
        s = {"id": "cs_" + uuid.uuid4().hex[:16], "customer_id": cid, "status": "not_ready_for_payment",
             "items": [{"id": str(i["id"]).upper(), "quantity": int(i["quantity"])} for i in items][:20],
             "buyer": body.get("buyer"), "fulfillment_address": body.get("fulfillment_address"),
             "agent": agent, "created_at": self.p.clock.now().isoformat(), "_base": base}
        out = self._state(s)
        self._save(s)
        self.p.audit.record(f"acp:{agent}", "acp.session.created", {"session": s["id"], "customer": cid, "status": s["status"],
                                                                     "items": s["items"]})
        self._log(s, "POST", "/checkout_sessions", body, out, 201, agent)
        return 201, out

    def update(self, cid: str, sid: str, body: dict, agent: str = "external-agent") -> tuple[int, dict]:
        s = self._load(cid, sid)
        if s["status"] in ("completed", "canceled"):
            raise ACPError(405, "invalid", f"Checkout session is {s['status']}.")
        if body.get("items"):
            s["items"] = [{"id": str(i["id"]).upper(), "quantity": int(i["quantity"])} for i in body["items"]
                          if int(i.get("quantity") or 0) > 0][:20]
        if body.get("fulfillment_address"):
            s["fulfillment_address"], s["_address_id"] = body["fulfillment_address"], None
        if body.get("fulfillment_option_id"):
            if body["fulfillment_option_id"] not in OPTIONS:
                raise ACPError(400, "invalid", "Unknown fulfillment option.", "$.fulfillment_option_id")
            s["fulfillment_option_id"] = body["fulfillment_option_id"]
        if body.get("buyer"):
            s["buyer"] = body["buyer"]
        out = self._state(s)
        self._save(s)
        self._log(s, "POST", f"/checkout_sessions/{sid}", body, out, 200, agent)
        return 200, out

    def get(self, cid: str, sid: str) -> tuple[int, dict]:
        s = self._load(cid, sid)
        out = self._state(s)
        self._save(s)
        return 200, out

    def cancel(self, cid: str, sid: str, agent: str = "external-agent") -> tuple[int, dict]:
        s = self._load(cid, sid)
        if s["status"] in ("completed", "canceled"):
            raise ACPError(405, "invalid", f"Checkout session is already {s['status']}.")
        s["status"] = "canceled"
        self.c.holds.release(sid, "released")
        out = self._state(s)
        self._save(s)
        self.p.audit.record(f"acp:{agent}", "acp.session.canceled", {"session": sid})
        self._log(s, "POST", f"/checkout_sessions/{sid}/cancel", None, out, 200, agent)
        return 200, out

    def delegate_payment(self, cid: str, body: dict) -> tuple[int, dict]:
        """The SHOPPER (signed in to CartPilot) grants a single-use token: payment method + allowance
        {max_amount, currency, checkout_session_id, expires_at}. The agent only ever sees the token."""
        pm_id = (body.get("payment_method") or {}).get("id")
        allowance = body.get("allowance") or {}
        sid = allowance.get("checkout_session_id")
        s = self._load(cid, sid)
        pm = self.c.payment_method(self.c.customer(cid), pm_id)
        max_amount = int(allowance.get("max_amount") or 0)
        if max_amount <= 0:
            raise ACPError(400, "invalid", "allowance.max_amount must be a positive amount in paise.", "$.allowance.max_amount")
        minutes = max(1, min(60, int(body.get("minutes") or 15)))
        token = "vt_" + uuid.uuid4().hex[:20]
        exp = self.p.clock.now() + timedelta(minutes=minutes)
        rec = {"id": token, "customer_id": cid, "payment_method_id": pm["id"], "payment_label": pm["label"],
               "allowance": {"reason": "one_time", "max_amount": max_amount, "currency": "inr",
                             "checkout_session_id": sid, "merchant_id": "cartpilot", "expires_at": exp.isoformat()},
               "used": False, "created_at": self.p.clock.now().isoformat()}
        self.p.store.kv_set(f"acp_vault:{token}", rec)
        self.p.audit.record(f"user:{cid}", "acp.payment.delegated", {"session": sid, "max_amount": max_amount,
                                                                     "method": pm["label"], "expires_at": exp.isoformat()})
        return 201, {"id": token, "created": rec["created_at"], "metadata": {"checkout_session_id": sid,
                                                                             "max_amount": max_amount, "expires_at": exp.isoformat()}}

    def complete(self, cid: str, sid: str, body: dict, agent: str = "external-agent") -> tuple[int, dict]:
        s = self._load(cid, sid)
        if s["status"] == "completed":
            return 200, self._state(s)
        if s["status"] == "canceled":
            raise ACPError(405, "invalid", "Checkout session is canceled.")
        out = self._state(s)
        if s["status"] != "ready_for_payment":
            self._save(s)
            return 200, out

        def fail(code: str, text: str) -> tuple[int, dict]:
            out["messages"].append({"type": "error", "code": code, "content_type": "plain", "content": text})
            self._save(s)
            self.p.audit.record(f"acp:{agent}", "acp.complete.rejected", {"session": sid, "code": code, "reason": text})
            self._log(s, "POST", f"/checkout_sessions/{sid}/complete", {"payment_data": {"token": "***"}}, out, 200, agent)
            return 200, out

        pd = body.get("payment_data") or {}
        rec = self.p.store.kv_get(f"acp_vault:{pd.get('token', '')}")
        if not rec or rec["customer_id"] != cid:
            return fail("payment_declined", "Unknown payment token.")
        al = rec["allowance"]
        if rec["used"]:
            return fail("payment_declined", "This payment token was already used (single-use).")
        if al["checkout_session_id"] != sid:
            return fail("payment_declined", "This payment token is bound to a different checkout session.")
        if parse_dt(al["expires_at"]) < self.p.clock.now():
            return fail("payment_declined", "The payment token expired. Ask the shopper to approve again.")
        if s["_total_minor"] > al["max_amount"]:
            return fail("payment_declined", f"Total ₹{s['_total_minor'] / 100:,.0f} is above the shopper's allowance of "
                                            f"₹{al['max_amount'] / 100:,.0f}.")
        total = s["_total_minor"] / 100
        subtotal = sum(li["line_total"] for li in s["_priced"])
        totals = {"subtotal": subtotal, "coupon": 0, "negotiated": 0, "discount": 0,
                  "shipping": total - subtotal, "total": total}
        try:
            doc = self.c.build_checkout(cid, s["_priced"], totals, s["_address_id"], rec["payment_method_id"], s["_speed"],
                                        meta={"source": "acp", "agent": {"name": agent, "protocol": "ACP"}})
        except CommerceError as e:
            return fail("out_of_stock" if e.code == "out_of_stock" else "invalid", e.message)
        if doc["status"] == "blocked":
            why = "; ".join(t["message"] for t in doc["policy"]["trace"] if t["outcome"] in ("DENY", "BLOCK"))
            return fail("payment_declined", f"Blocked by the shopper's spending rules: {why}")
        if "otp" in doc["policy"]["requirements"] or "kyc" in doc["policy"]["requirements"]:
            self.c.notify(cid, "approval", "An agent wants to pay - step-up needed",
                          f"{agent} tried to complete a ₹{total:,.0f} checkout. Amounts this large need your passcode in CartPilot.")
            self.c.holds.release(doc["id"], "released")
            return fail("requires_3ds", "This amount needs the shopper's one-time passcode. They were notified to approve "
                                        "it in CartPilot; an agent cannot do step-up.")
        pm = self.c.payment_method(self.c.customer(cid), rec["payment_method_id"])
        signed = self.p.mandates.issue_closed_mandates(cid, doc["jwt"], pm, risk_data={"surface": "acp-delegated",
                                                                                       "agent": agent, "token": rec["id"]})
        pay = self.c.process_payment(doc, signed, idempotency_key=f"acp:{sid}")
        if not pay["ok"]:
            self.c.holds.release(doc["id"], "released")
            return fail("payment_declined", pay["message"])
        order = self.c.create_order(doc, pay["payment"], source="acp")
        doc["status"] = "completed"
        self.p.store.put("checkouts", doc["id"], doc, cid)
        rec["used"] = True
        self.p.store.kv_set(f"acp_vault:{rec['id']}", rec)
        self.c.holds.release(sid, "consumed")
        base = s.get("_base", "")
        s["status"] = "completed"
        s["order"] = {"id": order["id"], "checkout_session_id": sid, "permalink_url": f"{base}/#/orders/{order['id']}"}
        out = self._state(s)
        self._save(s)
        self.c.notify(cid, "order", f"Order {order['id']} placed by {agent}",
                      f"₹{total:,.0f} via your one-time agent token · {pm['label']}.")
        event = {"type": "order_created", "data": {"type": "order", "checkout_session_id": sid,
                                                   "permalink_url": s["order"]["permalink_url"], "status": "created",
                                                   "refunds": []}}
        sig = hmac.new(self.p.settings.session_secret.encode(), json.dumps(event, sort_keys=True).encode(),
                       hashlib.sha256).hexdigest()
        events = self.p.store.kv_get("acp_webhooks", []) or []
        events.append({"at": self.p.clock.now().isoformat(), "event": event, "signature": f"sha256={sig[:32]}…"})
        self.p.store.kv_set("acp_webhooks", events[-100:])
        self.p.store.kv_incr("metric.orders_acp")
        self.p.audit.record(f"acp:{agent}", "acp.order.created", {"session": sid, "order": order["id"], "total": total})
        self._log(s, "POST", f"/checkout_sessions/{sid}/complete", {"payment_data": {"token": rec["id"][:6] + "…",
                                                                                     "provider": pd.get("provider")}},
                  out, 200, agent)
        return 200, out

    # ------------------------------------------------------------- console
    def demo(self, cid: str, sku: str, qty: int = 1, express: bool = False, base: str = "",
             agent: str = "ChatGPT-style shopping agent") -> dict:
        """Run the whole ACP flow as an external agent would, recording each exchange for the console."""
        steps = []

        def step(title, who, method, path, req, fn):
            try:
                status, res = fn()
            except ACPError as e:
                status, res = e.status, e.body()
            steps.append({"title": title, "who": who, "method": method, "path": path, "request": req,
                          "status": status, "response": res})
            return res

        p = self.p.catalog.get(sku)
        if not p:
            raise ACPError(404, "not_found", "Unknown product.")
        addr = next((a for a in self.c.list_addresses(cid) if a.get("default")), None) or self.c.list_addresses(cid)[0]
        req1 = {"items": [{"id": p["sku"], "quantity": qty}]}
        s = step("Agent opens a checkout session", agent, "POST", "/acp/checkout_sessions", req1,
                 lambda: self.create(cid, req1, base, agent))
        sid = s.get("id")
        if not sid:
            return {"steps": steps}
        acp_addr = {"name": self.c.customer(cid)["name"], "line_one": addr.get("line1", ""), "line_two": addr.get("line2", ""),
                    "city": addr.get("city", ""), "state": addr.get("state", "KA"), "country": "IN",
                    "postal_code": str(addr.get("pincode"))}
        req2 = {"fulfillment_address": acp_addr}
        s = step("Agent adds the delivery address", agent, "POST", f"/acp/checkout_sessions/{sid}", req2,
                 lambda: self.update(cid, sid, req2, agent))
        if express:
            req3 = {"fulfillment_option_id": "ship_express"}
            s = step("Agent picks express delivery", agent, "POST", f"/acp/checkout_sessions/{sid}", req3,
                     lambda: self.update(cid, sid, req3, agent))
        total = next((t["amount"] for t in s.get("totals", []) if t["type"] == "total"), 0)
        pm = next((m for m in self.c.list_payment_methods(cid) if m.get("default")), None) or self.c.list_payment_methods(cid)[0]
        req4 = {"payment_method": {"id": pm["id"]}, "allowance": {"max_amount": total, "checkout_session_id": sid}}
        tok = step("Shopper approves in CartPilot: one-time token capped at this total", "Shopper (CartPilot app)", "POST",
                   "/acp/agentic_commerce/delegate_payment", req4, lambda: self.delegate_payment(cid, req4))
        req5 = {"payment_data": {"token": tok.get("id", ""), "provider": "cartpilot"}}
        step("Agent completes the purchase with the token", agent, "POST", f"/acp/checkout_sessions/{sid}/complete",
             {"payment_data": {"token": (tok.get("id") or "")[:8] + "…", "provider": "cartpilot"}},
             lambda: self.complete(cid, sid, req5, agent))
        step("Replay attack: agent re-uses the same token", agent, "POST", f"/acp/checkout_sessions/{sid}/complete",
             {"payment_data": {"token": (tok.get("id") or "")[:8] + "…"}}, lambda: self._replay(cid, tok.get("id", ""), p, qty, base, agent))
        hooks = (self.p.store.kv_get("acp_webhooks", []) or [])[-1:]
        return {"session": sid, "steps": steps, "webhook": hooks[0] if hooks else None}

    def _replay(self, cid, token, p, qty, base, agent):
        """Second session, same token: must be refused (single-use, session-bound)."""
        first = max(self.p.store.list("acp_sessions", owner=cid), key=lambda x: x.get("created_at", ""))
        _, s2 = self.create(cid, {"items": [{"id": p["sku"], "quantity": qty}],
                                  "fulfillment_address": first.get("fulfillment_address")}, base, agent)
        res = self.complete(cid, s2["id"], {"payment_data": {"token": token, "provider": "cartpilot"}}, agent)
        self.cancel(cid, s2["id"], agent)
        return res

    def overview(self) -> dict:
        sessions = sorted(self.p.store.list("acp_sessions"), key=lambda s: s.get("created_at", ""), reverse=True)[:20]
        return {"api_version": API_VERSION,
                "endpoints": ["POST /acp/checkout_sessions", "POST /acp/checkout_sessions/{id}", "GET /acp/checkout_sessions/{id}",
                              "POST /acp/checkout_sessions/{id}/complete", "POST /acp/checkout_sessions/{id}/cancel",
                              "POST /acp/agentic_commerce/delegate_payment"],
                "sessions": [{"id": s["id"], "customer": s["customer_id"], "status": s["status"], "agent": s.get("agent"),
                              "items": s["items"], "total": (s.get("_total_minor") or 0) / 100, "order": (s.get("order") or {}).get("id"),
                              "created_at": s.get("created_at")} for s in sessions],
                "log": list(reversed((self.p.store.kv_get("acp_log", []) or [])[-30:])),
                "webhooks": list(reversed((self.p.store.kv_get("acp_webhooks", []) or [])[-10:]))}
