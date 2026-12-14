"""Operator studio: shopper accounts, custom agents and policies, created from the console (or self sign-up).

Everything here is configuration. Enforcement stays deterministic and lives where it always did:
* agent skills and tools -> the orchestrator and ``BaseAgent.call_tool`` (least privilege),
* agent order caps and category scope -> the Guardian at checkout,
* custom policies -> the Guardian at checkout, shown in the policy trace on the approval sheet.
"""
from __future__ import annotations

import re
import secrets

from .commerce.service import CommerceError
from .data.catalog_spec import SUBCATEGORIES
from .trust.policy import RULE_ACTIONS, RULE_TYPES

SKILLS = {"search": "Find & compare products", "cart": "Manage the cart & negotiate",
          "checkout": "Prepare checkout (shopper still approves)", "post_purchase": "Orders, returns & refills"}

# Shopping styles a new demo shopper can pick: preferences + guardrails that feel like a real person.
STYLES = {
    "gadgets": {"label": "Gadget lover", "persona": "Loves new gadgets, compares specs and wants fast delivery.",
                "brands": ["Apple", "Samsung", "boAt", "Noise"], "size": ("9", "L"), "diet": "none", "eco": False},
    "home": {"label": "Home maker", "persona": "Runs a busy home; looks for reliable kitchen and home essentials.",
             "brands": ["Prestige", "Philips", "Pigeon"], "size": ("6", "M"), "diet": "vegetarian", "eco": True},
    "fashion": {"label": "Style seeker", "persona": "Follows trends, cares about fit, colour and easy returns.",
                "brands": ["Puma", "Nike", "Fossil"], "size": ("7", "M"), "diet": "none", "eco": False},
    "fitness": {"label": "Fitness first", "persona": "Trains five days a week; buys protein, gear and wearables.",
                "brands": ["Nike", "Boldfit", "MuscleBlaze"], "size": ("8", "M"), "diet": "vegetarian", "eco": True},
    "family": {"label": "Budget family", "persona": "Shops for a family of four on a careful monthly budget.",
               "brands": ["Amazon Brand", "Tata"], "size": ("7", "M"), "diet": "vegetarian", "eco": False},
}
BUDGETS = {"10000": (5000, 10000, 3000), "25000": (10000, 25000, 5000), "50000": (20000, 50000, 10000),
           "100000": (50000, 100000, 15000), "250000": (100000, 250000, 25000)}
TIERS = ["new", "silver", "gold", "platinum"]
MAX_CREATED_USERS = 40

BUILTIN_AGENT = {"id": "cartpilot", "name": "CartPilot", "icon": "🧭", "color": "#5b3df5",
                 "tagline": "Your all-round shopping agent", "builtin": True, "status": "published",
                 "skills": list(SKILLS), "categories": [], "max_order_value": None, "instructions": "",
                 "starters": [], "visibility": "all"}

AGENT_TEMPLATES = [
    {"id": "agt_gadget", "name": "Gadget Guru", "icon": "🎧", "color": "#0ea5e9",
     "tagline": "Phones, audio and wearables, explained simply",
     "instructions": "Specialise in phones, audio, wearables and computers. Ask about the main use (calls, gym, gaming, "
                     "travel) when it is unclear, explain specs in plain language, and always mention battery life and "
                     "warranty for electronics.",
     "skills": ["search", "cart", "checkout"], "categories": ["mobiles", "electronics"], "max_order_value": 60000,
     "starters": ["Best earbuds under ₹3,000 for the gym", "Smartwatch with calling and AMOLED under ₹5,000",
                  "4K smart TV under ₹40,000"]},
    {"id": "agt_pantry", "name": "Pantry Pal", "icon": "🥗", "color": "#16a34a",
     "tagline": "Groceries, snacks and monthly refills",
     "instructions": "Help with groceries, snacks, beverages and nutrition. Prefer value packs, point out the price per "
                     "kg or litre when it helps, and suggest a refill schedule for things bought every month.",
     "skills": ["search", "cart", "checkout", "post_purchase"], "categories": ["grocery"], "max_order_value": 5000,
     "starters": ["Green tea under ₹300", "Healthy snacks under ₹500", "Am I running low on anything?"]},
    {"id": "agt_style", "name": "Style Studio", "icon": "👗", "color": "#db2777",
     "tagline": "Outfits, shoes and gifts that fit",
     "instructions": "Act as a friendly personal stylist. Use the shopper's saved sizes, suggest one complete look at a "
                     "time, and mention the return window for fashion.",
     "skills": ["search", "cart"], "categories": ["fashion", "beauty"], "max_order_value": 20000,
     "starters": ["Sneakers in my size under ₹4,000", "Kurta for a festive dinner under ₹1,500",
                  "Perfume gift under ₹2,000"]},
    {"id": "agt_care", "name": "Care Desk", "icon": "🛟", "color": "#f59e0b",
     "tagline": "Track, return, cancel and get refunds",
     "instructions": "You are the after-sales desk. Be calm and brief, confirm the order before acting, and explain "
                     "refund timelines. You cannot search or sell products.",
     "skills": ["post_purchase"], "categories": [], "max_order_value": None,
     "starters": ["Where are my orders?", "I want to return something", "Cancel my latest order"]},
]


def _clean(s, n: int = 120) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


def initials(name: str) -> str:
    parts = [p for p in re.split(r"\s+", name.strip()) if p]
    return ((parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")) if parts else "U").upper()


class Studio:
    def __init__(self, platform):
        self.p = platform
        self.store = platform.store
        if self.store.kv_get("studio.agents") is None:
            now = platform.clock.now().isoformat()
            self.store.kv_set("studio.agents", [{**t, "status": "published", "visibility": "all", "builtin": False,
                                                 "created_by": "template", "created_at": now, "updated_at": now}
                                                for t in AGENT_TEMPLATES])
        if self.store.kv_get("studio.policies") is None:
            self.store.kv_set("studio.policies", [
                {"id": "pol_late_night", "name": "Late-night safety check", "type": "quiet_hours",
                 "params": {"start": 1, "end": 5}, "action": "REQUIRE_STEP_UP", "enabled": False,
                 "description": "Orders placed between 1 and 5 am need a passcode.", "scope": {},
                 "created_by": "template", "created_at": platform.clock.now().isoformat()},
                {"id": "pol_new_accounts", "name": "New account review", "type": "new_account",
                 "params": {"days": 3, "amount": 20000}, "action": "ESCALATE", "enabled": True,
                 "description": "Accounts younger than 3 days ordering above ₹20,000 go to a human reviewer.",
                 "scope": {}, "created_by": "template", "created_at": platform.clock.now().isoformat()}])
        platform.guardian.apply_overrides(self.store.kv_get("studio.policy_overrides") or {})
        platform.guardian.set_custom_rules(self.store.kv_get("studio.policies") or [])

    # ================================================================== users
    def create_user(self, data: dict, created_by: str = "self") -> dict:
        created = [c for c in self.store.list("customers") if c.get("created_by")]
        if len(created) >= MAX_CREATED_USERS:
            raise CommerceError("too_many", "This demo already has the maximum number of created shoppers.")
        name = _clean(data.get("name"), 60)
        if not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,58}", name):
            raise CommerceError("bad_user", "Please enter a name (letters only, at least 2 characters).")
        email = _clean(data.get("email"), 80).lower()
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", email):
            raise CommerceError("bad_user", "Please enter a valid email address, or leave it empty.")
        style = data.get("style") if data.get("style") in STYLES else "gadgets"
        st = STYLES[style]
        role = "admin" if data.get("role") == "admin" and created_by != "self" else "shopper"
        budget = BUDGETS.get(str(data.get("monthly_budget") or "50000"), BUDGETS["50000"])
        cid = "cust_" + re.sub(r"[^a-z]", "", name.lower())[:10] + "_" + secrets.token_hex(2)
        first = name.split()[0]
        cust = {"id": cid, "name": name, "role": role, "avatar": initials(name), "email": email or f"{first.lower()}@example.com",
                "phone": "", "persona": _clean(data.get("persona"), 160) or st["persona"], "addresses": [],
                "payment_methods": [
                    {"id": "pm_card", "type": "card", "label": "Visa •••• 4242 (demo)", "token": "tok_visa_4242", "default": True},
                    {"id": "pm_upi", "type": "upi", "label": f"UPI {first.lower()}@okdemo", "token": "tok_upi_demo",
                     "default": False}],
                "preferences": {"shoe_size_uk": st["size"][0], "apparel_size": st["size"][1], "diet": st["diet"],
                                "eco_preference": st["eco"], "style": style,
                                "favorite_brands": [b.strip() for b in str(data.get("favorite_brands") or "").split(",")
                                                    if b.strip()][:6] or st["brands"],
                                "avoid_brands": [b.strip() for b in str(data.get("avoid_brands") or "").split(",")
                                                 if b.strip()][:6]},
                "guardrails": {"per_order_limit": budget[0], "monthly_limit": budget[1],
                               "auto_approve_replenishment_max": 1500, "step_up_threshold": budget[2],
                               "blocked_categories": []},
                "kyc_verified": bool(data.get("kyc_verified", False)), "loyalty_tier": "new" if role == "shopper" else "staff",
                "created_by": created_by, "created_at": self.p.clock.now().isoformat()}
        if role == "shopper":
            addr = {"label": _clean(data.get("address_label"), 20) or "Home", "name": name,
                    "phone": data.get("phone") or "", "line1": data.get("line1") or "", "line2": data.get("line2") or "",
                    "landmark": data.get("landmark") or "", "city": data.get("city") or "",
                    "state": data.get("state") or "", "pincode": str(data.get("pincode") or "")}
            a = self.p.commerce._clean_address(addr)
            a.update({"id": "addr_home", "used_before": False, "default": True})
            cust["addresses"] = [a]
            cust["phone"] = a["phone"]
        self.store.put("customers", cid, cust, cid)
        self.p.audit.record(created_by, "user.created", {"customer": cid, "role": role, "style": style})
        return cust

    def users(self) -> list[dict]:
        out = []
        orders = self.store.list("orders")
        for c in self.store.list("customers"):
            mine = [o for o in orders if o["customer_id"] == c["id"]]
            addr = next((a for a in c.get("addresses", []) if a.get("default")), {})
            out.append({"id": c["id"], "name": c["name"], "role": c["role"], "avatar": c.get("avatar"),
                        "email": c.get("email"), "phone": c.get("phone"), "persona": c.get("persona"),
                        "city": addr.get("city"), "pincode": addr.get("pincode"), "tier": c.get("loyalty_tier"),
                        "kyc_verified": c.get("kyc_verified"), "guardrails": c.get("guardrails", {}),
                        "preferences": c.get("preferences", {}), "created_by": c.get("created_by"),
                        "created_at": c.get("created_at"), "orders": len(mine),
                        "spend": sum(o["totals"]["total"] for o in mine if not o.get("cancelled")),
                        "month_spend": self.p.commerce._month_spend(c["id"]) if c["role"] == "shopper" else 0})
        return out

    def update_user(self, cid: str, data: dict, actor: str) -> dict:
        c = self.p.commerce.customer(cid)
        if "name" in data and _clean(data["name"], 60):
            c["name"] = _clean(data["name"], 60)
            c["avatar"] = initials(c["name"])
        if data.get("tier") in TIERS + ["staff"]:
            c["loyalty_tier"] = data["tier"]
        if "kyc_verified" in data:
            c["kyc_verified"] = bool(data["kyc_verified"])
        if "persona" in data:
            c["persona"] = _clean(data["persona"], 160)
        self.p.commerce.save_customer(c)
        if isinstance(data.get("guardrails"), dict):
            self.p.update_guardrails(cid, data["guardrails"])
        self.p.audit.record(actor, "user.updated", {"customer": cid, "fields": sorted(data)})
        return next(u for u in self.users() if u["id"] == cid)

    def delete_user(self, cid: str, actor: str) -> dict:
        c = self.p.commerce.customer(cid)
        if not c.get("created_by"):
            raise CommerceError("protected", "Built-in demo shoppers can't be deleted.")
        self.store.delete("customers", cid)
        self.p.audit.record(actor, "user.deleted", {"customer": cid})
        return {"ok": True}

    # ================================================================= agents
    def agents(self, include_drafts: bool = True) -> list[dict]:
        rows = self.store.kv_get("studio.agents") or []
        return [BUILTIN_AGENT] + [a for a in rows if include_drafts or a.get("status") == "published"]

    def agent(self, agent_id: str | None) -> dict | None:
        if not agent_id or agent_id == "cartpilot":
            return None
        return next((a for a in self.store.kv_get("studio.agents") or [] if a["id"] == agent_id), None)

    def agents_for(self, cid: str) -> list[dict]:
        keep = ("id", "name", "icon", "color", "tagline", "skills", "categories", "max_order_value", "starters", "builtin")
        out = []
        for a in self.agents(include_drafts=False):
            vis = a.get("visibility") or "all"
            if vis == "all" or cid in (vis if isinstance(vis, list) else []):
                out.append({k: a.get(k) for k in keep})
        return out

    def _clean_agent(self, data: dict, existing: dict | None = None) -> dict:
        a = dict(existing or {})
        name = _clean(data.get("name", a.get("name")), 40)
        if len(name) < 2:
            raise CommerceError("bad_agent", "Give the agent a name.")
        skills = [s for s in data.get("skills", a.get("skills") or []) if s in SKILLS]
        if not skills:
            raise CommerceError("bad_agent", "Pick at least one skill.")
        depts = {meta["category"] for meta in SUBCATEGORIES.values()}
        cats = [c for c in data.get("categories", a.get("categories") or []) if c in depts]
        cap = data.get("max_order_value", a.get("max_order_value"))
        try:
            cap = max(100, min(500000, int(cap))) if cap not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            cap = None
        vis = data.get("visibility", a.get("visibility", "all"))
        if isinstance(vis, list):
            vis = [str(v) for v in vis][:50] or "all"
        elif vis != "all":
            vis = "all"
        a.update({"name": name, "icon": _clean(data.get("icon", a.get("icon") or "🤖"), 4) or "🤖",
                  "color": data.get("color", a.get("color")) if re.fullmatch(r"#[0-9a-fA-F]{6}",
                                                                              str(data.get("color", a.get("color")) or ""))
                  else "#5b3df5",
                  "tagline": _clean(data.get("tagline", a.get("tagline")), 80),
                  "instructions": str(data.get("instructions", a.get("instructions")) or "").strip()[:1500],
                  "skills": skills, "categories": cats, "max_order_value": cap,
                  "starters": [_clean(s, 90) for s in data.get("starters", a.get("starters") or []) if _clean(s)][:4],
                  "status": status if (status := data.get("status") or a.get("status") or "published")
                  in ("published", "draft") else "draft",
                  "visibility": vis, "builtin": False})
        return a

    def save_agent(self, data: dict, actor: str, agent_id: str | None = None) -> dict:
        rows = self.store.kv_get("studio.agents") or []
        now = self.p.clock.now().isoformat()
        if agent_id:
            cur = next((a for a in rows if a["id"] == agent_id), None)
            if not cur:
                raise CommerceError("not_found", "Unknown agent.")
            new = self._clean_agent(data, cur)
            new["updated_at"] = now
            rows = [new if a["id"] == agent_id else a for a in rows]
            action = "agent.updated"
        else:
            if len(rows) >= 20:
                raise CommerceError("too_many", "Up to 20 custom agents.")
            new = self._clean_agent(data)
            new.update({"id": "agt_" + secrets.token_hex(3), "created_by": actor, "created_at": now, "updated_at": now})
            rows.append(new)
            action = "agent.created"
        self.store.kv_set("studio.agents", rows)
        self.p.audit.record(actor, action, {"agent": new["id"], "name": new["name"], "skills": new["skills"],
                                            "categories": new["categories"], "max_order_value": new["max_order_value"]})
        return new

    def delete_agent(self, agent_id: str, actor: str) -> dict:
        rows = self.store.kv_get("studio.agents") or []
        self.store.kv_set("studio.agents", [a for a in rows if a["id"] != agent_id])
        self.p.audit.record(actor, "agent.deleted", {"agent": agent_id})
        return {"ok": True}

    def agent_usage(self) -> dict:
        return self.store.kv_get("studio.agent_usage") or {}

    def note_agent_use(self, agent_id: str) -> None:
        u = self.agent_usage()
        u[agent_id] = u.get(agent_id, 0) + 1
        self.store.kv_set("studio.agent_usage", u)

    # =============================================================== policies
    def policies(self) -> dict:
        return {"rules": self.store.kv_get("studio.policies") or [], "rule_types": RULE_TYPES,
                "actions": RULE_ACTIONS, "settings": self.p.guardian.tunables(),
                "departments": sorted({m["category"] for m in SUBCATEGORIES.values()}),
                "subcategories": {k: m["label"] for k, m in SUBCATEGORIES.items()}}

    def _clean_rule(self, data: dict, existing: dict | None = None) -> dict:
        r = dict(existing or {})
        t = data.get("type", r.get("type"))
        if t not in RULE_TYPES:
            raise CommerceError("bad_policy", "Unknown rule type.")
        prm_in = data.get("params", r.get("params")) or {}
        prm: dict = {}
        num = lambda k, lo, hi, d: max(lo, min(hi, int(float(prm_in.get(k, d) or d))))  # noqa: E731
        try:
            if t in ("order_value_above", "item_price_above"):
                prm["amount"] = num("amount", 1, 10_000_000, 10000)
            elif t == "max_quantity":
                prm["qty"] = num("qty", 1, 50, 3)
            elif t == "quiet_hours":
                prm["start"], prm["end"] = num("start", 0, 23, 23), num("end", 0, 23, 6)
            elif t == "new_account":
                prm["days"], prm["amount"] = num("days", 1, 365, 7), num("amount", 0, 10_000_000, 5000)
            elif t == "category_block":
                prm["categories"] = [str(c) for c in prm_in.get("categories") or []][:30]
                if not prm["categories"]:
                    raise CommerceError("bad_policy", "Pick at least one category to block.")
            elif t == "brand_block":
                raw = prm_in.get("brands") or []
                raw = raw.split(",") if isinstance(raw, str) else raw
                prm["brands"] = [_clean(b, 40) for b in raw if _clean(b, 40)][:30]
                if not prm["brands"]:
                    raise CommerceError("bad_policy", "Enter at least one brand.")
        except (TypeError, ValueError) as e:
            raise CommerceError("bad_policy", "Please enter numbers for amounts, quantities and hours.") from e
        action = data.get("action", r.get("action", "DENY"))
        scope = data.get("scope", r.get("scope")) or {}
        r.update({"type": t, "params": prm, "action": action if action in RULE_ACTIONS else "DENY",
                  "name": _clean(data.get("name", r.get("name")), 60) or RULE_TYPES[t],
                  "description": _clean(data.get("description", r.get("description")), 200),
                  "enabled": bool(data.get("enabled", r.get("enabled", True))),
                  "scope": {"customers": [str(x) for x in scope.get("customers") or []][:50],
                            "tiers": [str(x) for x in scope.get("tiers") or []][:5]}})
        return r

    def save_rule(self, data: dict, actor: str, rule_id: str | None = None) -> dict:
        rows = self.store.kv_get("studio.policies") or []
        now = self.p.clock.now().isoformat()
        if rule_id:
            cur = next((r for r in rows if r["id"] == rule_id), None)
            if not cur:
                raise CommerceError("not_found", "Unknown policy.")
            new = self._clean_rule(data, cur)
            new["updated_at"] = now
            rows = [new if r["id"] == rule_id else r for r in rows]
        else:
            if len(rows) >= 40:
                raise CommerceError("too_many", "Up to 40 custom policies.")
            new = self._clean_rule(data)
            new.update({"id": "pol_" + secrets.token_hex(3), "created_by": actor, "created_at": now})
            rows.append(new)
        self.store.kv_set("studio.policies", rows)
        self.p.guardian.set_custom_rules(rows)
        self.p.audit.record(actor, "policy.saved", {"policy": new["id"], "type": new["type"], "action": new["action"],
                                                    "enabled": new["enabled"]})
        return new

    def delete_rule(self, rule_id: str, actor: str) -> dict:
        rows = [r for r in self.store.kv_get("studio.policies") or [] if r["id"] != rule_id]
        self.store.kv_set("studio.policies", rows)
        self.p.guardian.set_custom_rules(rows)
        self.p.audit.record(actor, "policy.deleted", {"policy": rule_id})
        return {"ok": True}

    def save_settings(self, overrides: dict, actor: str) -> list[dict]:
        cur = dict(self.store.kv_get("studio.policy_overrides") or {})
        cur.update({k: v for k, v in (overrides or {}).items()})
        clean = self.p.guardian.apply_overrides(cur)
        self.store.kv_set("studio.policy_overrides", clean)
        self.p.audit.record(actor, "policy.settings_changed", {"overrides": clean})
        return self.p.guardian.tunables()

    def simulate(self, data: dict) -> dict:
        """Dry-run the Guardian for a hypothetical order. Nothing is stored or charged."""
        cid = data.get("customer_id") or "cust_arjun"
        c = self.p.commerce.customer(cid)
        sub = data.get("subcategory") if data.get("subcategory") in SUBCATEGORIES else next(iter(SUBCATEGORIES))
        qty = max(1, min(50, int(data.get("qty") or 1)))
        unit = max(1, int(float(data.get("amount") or 1000)) // qty)
        prod = {"sku": "SIM-001", "name": data.get("product_name") or f"Sample {SUBCATEGORIES[sub]['label']}",
                "category": SUBCATEGORIES[sub]["category"], "subcategory": sub, "brand": data.get("brand") or "Sample",
                "age_restricted": False}
        total = unit * qty
        checkout = {"line_items": [{"sku": "SIM-001", "name": prod["name"], "qty": qty, "unit_price": unit,
                                    "line_total": total}], "totals": {"total": total}}
        now = self.p.clock.now()
        if data.get("hour") not in (None, ""):
            now = now.replace(hour=max(0, min(23, int(data["hour"]))), minute=0)
        agent = self.agent(data.get("agent_id"))
        d = self.p.guardian.evaluate_checkout(
            c, checkout, month_spend=self.p.commerce._month_spend(cid),
            address_used_before=not data.get("new_address"), products={"SIM-001": prod}, human_present=True,
            agent=agent, now=now)
        return {**d.to_dict(), "total": total, "customer": c["name"], "agent": agent["name"] if agent else "CartPilot"}
