"""The Guardian: deterministic governance policy engine.

Outputs mirror AP2's ``policyTrace``: a list of {rule, outcome, message} so every
decision is explainable and auditable. Decision precedence:
DENY > ESCALATE > REQUIRE_KYC > REQUIRE_STEP_UP > REQUIRE_APPROVAL > ALLOW
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

PRECEDENCE = ["ALLOW", "REQUIRE_APPROVAL", "REQUIRE_STEP_UP", "REQUIRE_KYC", "ESCALATE", "DENY"]


def inr(amount: float) -> str:
    amount = int(round(amount))
    s = str(abs(amount))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if amount < 0 else "") + "₹" + s


@dataclass
class PolicyDecision:
    decision: str = "ALLOW"
    trace: list[dict] = field(default_factory=list)
    requirements: list[str] = field(default_factory=list)

    def add(self, rule: str, outcome: str, message: str) -> None:
        self.trace.append({"rule": rule, "outcome": outcome, "message": message})
        if PRECEDENCE.index(outcome) > PRECEDENCE.index(self.decision):
            self.decision = outcome
        req = {"REQUIRE_APPROVAL": "approval", "REQUIRE_STEP_UP": "otp", "REQUIRE_KYC": "kyc"}.get(outcome)
        if req and req not in self.requirements:
            self.requirements.append(req)

    @property
    def blocked(self) -> bool:
        return self.decision in {"DENY", "ESCALATE", "REQUIRE_KYC"}

    def to_dict(self) -> dict:
        return {"decision": self.decision, "requirements": self.requirements, "trace": self.trace,
                "blocked": self.blocked}


# Policy settings an operator may change from the console (path -> (type, min, max)).
TUNABLE = {
    "spending.default_per_order_limit": (int, 500, 500000),
    "spending.default_monthly_limit": (int, 1000, 2000000),
    "spending.max_qty_per_sku": (int, 1, 50),
    "consent.default_step_up_threshold": (int, 0, 500000),
    "consent.step_up_on_new_address": (bool, None, None),
    "returns.auto_refund_max": (int, 0, 200000),
    "negotiation.max_rounds": (int, 0, 6),
    "agents.max_steps": (int, 1, 12),
    "agents.max_tool_calls_per_turn": (int, 1, 30),
}

# Operator-defined checkout rules (created in the console's Policy studio).
RULE_TYPES = {
    "order_value_above": "Order total above an amount",
    "item_price_above": "Any single item priced above an amount",
    "category_block": "Block departments or categories",
    "brand_block": "Block brands",
    "max_quantity": "Cap the quantity of any one item",
    "quiet_hours": "Late-night purchases",
    "new_account": "New accounts spending above an amount",
}
RULE_ACTIONS = ["DENY", "ESCALATE", "REQUIRE_STEP_UP", "REQUIRE_APPROVAL"]


class Guardian:
    def __init__(self, policy_path: str):
        self.path = policy_path
        self.policy = yaml.safe_load(Path(policy_path).read_text(encoding="utf-8"))
        self.base_policy = yaml.safe_load(Path(policy_path).read_text(encoding="utf-8"))
        self.custom_rules: list[dict] = []

    # ------------------------------------------------------- console edits
    def apply_overrides(self, overrides: dict) -> dict:
        """Apply operator overrides (validated and clamped) on top of the YAML policy."""
        import copy
        self.policy = copy.deepcopy(self.base_policy)
        clean = {}
        for path, value in (overrides or {}).items():
            if path not in TUNABLE:
                continue
            kind, lo, hi = TUNABLE[path]
            try:
                v = (str(value).lower() in ("1", "true", "yes", "on")) if kind is bool else max(lo, min(hi, int(value)))
            except (TypeError, ValueError):
                continue
            sect, key = path.split(".")
            self.policy.setdefault(sect, {})[key] = v
            clean[path] = v
        return clean

    def tunables(self) -> list[dict]:
        out = []
        for path, (kind, lo, hi) in TUNABLE.items():
            sect, key = path.split(".")
            out.append({"path": path, "type": "bool" if kind is bool else "int", "min": lo, "max": hi,
                        "value": self.policy.get(sect, {}).get(key), "default": self.base_policy.get(sect, {}).get(key)})
        return out

    def set_custom_rules(self, rules: list[dict]) -> None:
        self.custom_rules = [r for r in rules or [] if r.get("type") in RULE_TYPES]

    @staticmethod
    def _rule_applies(rule: dict, customer: dict) -> bool:
        if not rule.get("enabled", True):
            return False
        scope = rule.get("scope") or {}
        ids, tiers = scope.get("customers") or [], scope.get("tiers") or []
        if ids and customer.get("id") not in ids:
            return False
        if tiers and customer.get("loyalty_tier") not in tiers:
            return False
        return True

    def _custom(self, d: "PolicyDecision", customer: dict, checkout: dict, products: dict, now) -> None:
        total = checkout["totals"]["total"]
        lines = [(li, products.get(li["sku"], {})) for li in checkout["line_items"]]
        for r in self.custom_rules:
            if not self._rule_applies(r, customer):
                continue
            prm, act, name = r.get("params") or {}, r.get("action", "DENY"), r.get("name") or RULE_TYPES[r["type"]]
            rule_id = f"custom.{r.get('id', r['type'])}"
            t = r["type"]
            hit = None
            if t == "order_value_above" and total > float(prm.get("amount") or 0):
                hit = f"{name}: total {inr(total)} is above {inr(prm.get('amount') or 0)}."
            elif t == "item_price_above":
                big = [p.get("name", li["name"]) for li, p in lines if li["unit_price"] > float(prm.get("amount") or 0)]
                if big:
                    hit = f"{name}: {big[0]} costs more than {inr(prm.get('amount') or 0)}."
            elif t == "category_block":
                cats = {str(c) for c in prm.get("categories") or []}
                bad = [p.get("name", li["name"]) for li, p in lines
                       if p.get("category") in cats or p.get("subcategory") in cats]
                if bad:
                    hit = f"{name}: {bad[0]} is in a blocked category."
            elif t == "brand_block":
                brands = {str(b).lower() for b in prm.get("brands") or []}
                bad = [p.get("name", li["name"]) for li, p in lines if str(p.get("brand", "")).lower() in brands]
                if bad:
                    hit = f"{name}: {bad[0]} is from a blocked brand."
            elif t == "max_quantity":
                cap = int(prm.get("qty") or 1)
                bad = [li["name"] for li, _ in lines if li["qty"] > cap]
                if bad:
                    hit = f"{name}: at most {cap} of any one item ({bad[0]})."
            elif t == "quiet_hours" and now is not None:
                start, end, hr = int(prm.get("start", 23)), int(prm.get("end", 6)), now.hour
                inside = (start <= hr or hr < end) if start > end else (start <= hr < end)
                if inside:
                    hit = f"{name}: purchases between {start:02d}:00 and {end:02d}:00 need extra care."
            elif t == "new_account" and now is not None:
                from ..store import parse_dt
                created = customer.get("created_at")
                if created:
                    age = (now - parse_dt(created)).days
                    if age < int(prm.get("days") or 7) and total > float(prm.get("amount") or 0):
                        hit = (f"{name}: account is {age} day(s) old and the order is above "
                               f"{inr(prm.get('amount') or 0)}.")
            if hit:
                d.add(rule_id, act if act in RULE_ACTIONS else "DENY", hit)

    # ---------------------------------------------------------------- tools
    def tool_scope(self, agent: str) -> list[str]:
        return list(self.policy["agents"]["tool_scopes"].get(agent, []))

    def authorize_tool(self, agent: str, tool: str, args: dict) -> tuple[bool, str]:
        if tool not in self.tool_scope(agent):
            return False, f"Tool '{tool}' is outside the {agent} agent's scope (least privilege)."
        qty = args.get("qty") or args.get("quantity")
        if qty is not None:
            try:
                q = int(qty)
            except (TypeError, ValueError):
                return False, "Quantity must be an integer."
            if q < 1 or q > self.policy["spending"]["max_qty_per_sku"]:
                return False, f"Quantity {q} is outside the allowed range 1-{self.policy['spending']['max_qty_per_sku']}."
        return True, "ok"

    def authorize_tool_external(self, tool: str, args: dict) -> tuple[bool, str]:
        """External MCP clients may call any MCP-exposed tool; argument rules still apply."""
        qty = args.get("qty") or args.get("quantity")
        if qty is not None:
            try:
                q = int(qty)
            except (TypeError, ValueError):
                return False, "Quantity must be an integer."
            if q < 1 or q > self.policy["spending"]["max_qty_per_sku"]:
                return False, f"Quantity {q} is outside the allowed range 1-{self.policy['spending']['max_qty_per_sku']}."
        return True, "ok"

    @property
    def max_steps(self) -> int:
        return int(self.policy["agents"].get("max_steps", 6))

    @property
    def max_tool_calls(self) -> int:
        return int(self.policy["agents"].get("max_tool_calls_per_turn", 14))

    # -------------------------------------------------------------- checkout
    def evaluate_checkout(self, customer: dict, checkout: dict, *, month_spend: float,
                          address_used_before: bool, products: dict, human_present: bool = True,
                          open_mandate: dict | None = None, agent: dict | None = None, now=None) -> PolicyDecision:
        p = self.policy
        g = customer.get("guardrails", {}) or {}
        total = checkout["totals"]["total"]
        d = PolicyDecision()
        if agent and agent.get("max_order_value"):
            cap = int(agent["max_order_value"])
            if total > cap:
                d.add("agent.max_order_value", "DENY",
                      f"{agent.get('name', 'This agent')} may only place orders up to {inr(cap)} (total {inr(total)}).")
            else:
                d.add("agent.max_order_value", "ALLOW", f"Within {agent.get('name', 'the agent')}'s {inr(cap)} order cap.")
        if agent and agent.get("categories"):
            cats = set(agent["categories"])
            for line in checkout["line_items"]:
                prod = products.get(line["sku"], {})
                if prod.get("category") not in cats and prod.get("subcategory") not in cats:
                    d.add("agent.category_scope", "DENY",
                          f"{prod.get('name', line['name'])} is outside what {agent.get('name', 'this agent')} may buy.")

        per_order = g.get("per_order_limit") or p["spending"]["default_per_order_limit"]
        if total > per_order:
            d.add("limit.per_order", "DENY", f"Total {inr(total)} exceeds your per-order limit of {inr(per_order)}.")
        else:
            d.add("limit.per_order", "ALLOW", f"Total {inr(total)} is within your per-order limit of {inr(per_order)}.")

        monthly = g.get("monthly_limit") or p["spending"]["default_monthly_limit"]
        if month_spend + total > monthly:
            d.add("limit.monthly", "DENY",
                  f"This order would take monthly spend to {inr(month_spend + total)}, above your {inr(monthly)} cap.")
        else:
            d.add("limit.monthly", "ALLOW", f"Monthly spend after order: {inr(month_spend + total)} of {inr(monthly)}.")

        blocked = set(g.get("blocked_categories") or [])
        for line in checkout["line_items"]:
            prod = products.get(line["sku"], {})
            if prod.get("category") in blocked:
                d.add("category.blocked", "DENY", f"{prod.get('name')} is in a category you blocked for your agent.")
            if line["qty"] > p["spending"]["max_qty_per_sku"]:
                d.add("qty.max_per_sku", "DENY", f"Quantity {line['qty']} exceeds the per-item maximum.")
            if prod.get("age_restricted") and p["identity"]["age_restricted_requires_kyc"]:
                if customer.get("kyc_verified"):
                    d.add("identity.age_restricted", "ALLOW", f"{prod.get('name')} is age-restricted; identity verified.")
                else:
                    d.add("identity.age_restricted", "REQUIRE_KYC",
                          f"{prod.get('name')} is age-restricted (18+). Identity verification is required first.")

        self._custom(d, customer, checkout, products, now)
        if human_present:
            if p["consent"]["human_present_requires_approval"]:
                d.add("consent.explicit_approval", "REQUIRE_APPROVAL", "You confirm every purchase on the approval screen.")
            threshold = g.get("step_up_threshold") or p["consent"]["default_step_up_threshold"]
            if total >= threshold:
                d.add("consent.step_up_amount", "REQUIRE_STEP_UP",
                      f"Amount {inr(total)} is at or above {inr(threshold)}: one-time passcode required.")
            if p["consent"]["step_up_on_new_address"] and not address_used_before:
                d.add("consent.step_up_new_address", "REQUIRE_STEP_UP", "First delivery to this address: passcode required.")
        else:
            for t in self._evaluate_open_mandate(customer, checkout, open_mandate):
                d.add(t["rule"], t["outcome"], t["message"])
        return d

    def _evaluate_open_mandate(self, customer: dict, checkout: dict, om: dict | None) -> list[dict]:
        out = []
        g = customer.get("guardrails", {}) or {}
        total = checkout["totals"]["total"]
        if not om:
            return [{"rule": "mandate.open_required", "outcome": "ESCALATE",
                     "message": "No open mandate: the shopper must approve this purchase."}]
        c = om.get("constraints", {})
        skus = {li["sku"] for li in checkout["line_items"]}
        if not skus.issubset(set(c.get("allowed_skus", []))):
            out.append({"rule": "mandate.allowed_skus", "outcome": "ESCALATE", "message": "Item not covered by the standing authorization."})
        if total * 100 > c.get("max_amount_minor", 0):
            out.append({"rule": "mandate.amount_range", "outcome": "ESCALATE",
                        "message": f"Total {inr(total)} exceeds the authorized maximum {inr(c.get('max_amount_minor', 0) / 100)}."})
        auto_max = g.get("auto_approve_replenishment_max", 0)
        if total > auto_max:
            out.append({"rule": "limit.auto_approve", "outcome": "ESCALATE",
                        "message": f"Total {inr(total)} is above your auto-approve limit {inr(auto_max)}."})
        if not out:
            out.append({"rule": "mandate.open_constraints", "outcome": "ALLOW",
                        "message": "Within the shopper's standing authorization (open mandate)."})
        return out

    # --------------------------------------------------------------- returns
    def evaluate_refund(self, amount: float, reason: str = "") -> PolicyDecision:
        d = PolicyDecision()
        limit = self.policy["returns"]["auto_refund_max"]
        if amount > limit:
            d.add("returns.auto_refund_max", "ESCALATE",
                  f"Refund {inr(amount)} exceeds the automatic limit {inr(limit)}; a human reviewer will decide.")
        else:
            d.add("returns.auto_refund_max", "ALLOW", f"Refund {inr(amount)} is within the automatic limit.")
        return d
