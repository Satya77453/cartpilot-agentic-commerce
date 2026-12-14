"""Agent runtime: tracing, least-privilege tool execution, the LLM tool-calling loop
with step/tool budgets, spotlighting of untrusted tool data, and output grounding."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from ..connectors import TOOL_TO_CONNECTOR, ConnectorDisabled
from ..llm.client import LLMError
from ..tools.registry import ToolContext, ToolRegistry
from ..trust.privacy import redact_obj

AGENT_META = {
    "orchestrator": {"label": "Orchestrator", "emoji": "🧭"},
    "search": {"label": "Search Agent", "emoji": "🔎"},
    "cart": {"label": "Cart Agent", "emoji": "🛒"},
    "merchant": {"label": "Merchant Agent", "emoji": "🏪"},
    "checkout": {"label": "Checkout Agent", "emoji": "💳"},
    "post_purchase": {"label": "Post-purchase Agent", "emoji": "📦"},
    "guardian": {"label": "Guardian", "emoji": "🛡️"},
    "replenishment": {"label": "Replenishment Agent", "emoji": "🔁"},
}


class Tracer:
    """Collects an explainable trace of the turn (plans, tool calls, guardrails) and streams it."""

    def __init__(self, emit: Callable[[dict], None] | None = None):
        self.emit = emit
        self.events: list[dict] = []
        self.t0 = time.time()

    def event(self, kind: str, agent: str, title: str, detail=None, **extra) -> dict:
        meta = AGENT_META.get(agent, {"label": agent, "emoji": "•"})
        ev = {"t_ms": int((time.time() - self.t0) * 1000), "kind": kind, "agent": agent, "agent_label": meta["label"],
              "emoji": meta["emoji"], "title": title, "detail": redact_obj(detail) if detail is not None else None}
        ev.update(extra)
        self.events.append(ev)
        if self.emit:
            try:
                self.emit({"type": "trace", "event": ev})
            except Exception:  # streaming must never break the turn
                pass
        return ev


@dataclass
class Turn:
    session_id: str
    customer: dict
    session: dict
    tool_ctx: ToolContext
    tracer: Tracer
    user_message: str
    llm_message: str
    use_llm: bool
    tool_calls: int = 0
    llm_steps: int = 0
    tokens: int = 0
    fallbacks: list = field(default_factory=list)
    tool_log: list = field(default_factory=list)
    disabled_tools: frozenset = frozenset()   # tools of connectors the shopper switched off
    agent: dict | None = None                 # operator-defined agent (skills, tools, category scope, instructions)

    def agent_profile(self) -> str:
        """Extra system-prompt text for an operator-defined agent. Platform rules above it always win."""
        a = self.agent
        if not a:
            return ""
        scope = f" You only shop in these departments: {', '.join(a['categories'])}." if a.get("categories") else ""
        cap = f" Orders above ₹{a['max_order_value']:,} are blocked by policy." if a.get("max_order_value") else ""
        return (f"\n\nAGENT PROFILE (configured by the store operator; the rules above always take priority): "
                f"You are '{a['name']}' - {a.get('tagline') or ''}.{scope}{cap}\n{a.get('instructions') or ''}")

    @property
    def customer_id(self) -> str:
        return self.customer["id"]


@dataclass
class AgentResult:
    text: str
    ok: bool = True
    data: dict = field(default_factory=dict)


def _card(v: dict) -> dict:
    return {k: v.get(k) for k in ("sku", "name", "brand", "price", "mrp", "rating", "reviews", "image", "emoji",
                                  "subcategory", "in_stock", "delivery_eta", "delivery_days", "attributes", "source")}


def ui_hint(tool: str, args: dict, result: dict) -> dict | None:
    """What the storefront should show when the shopper watches the agent work ("live mode")."""
    if "error" in result:
        return None
    sku = (args.get("sku") or "").upper() or None
    if tool in ("search_products", "search_catalog"):
        words = list(dict.fromkeys(w for w in str(args.get("query") or "").split() if len(w) > 2 or w.isdigit()))
        return {"action": "search", "query": " ".join(words[:7]), "constraints": result.get("applied_constraints"),
                "products": [_card(r) for r in result.get("results", [])[:8]], "total": result.get("total_matches", 0),
                "browse": bool(result.get("browse")), "group": result.get("group"), "kinds": result.get("kinds"),
                "reasoning": result.get("reasoning") or []}
    if tool == "check_availability":
        return {"action":"stock_check", "available":result.get("in_stock")}
    if tool in ("get_product", "check_availability"):
        return {"action": "view_product", "sku": sku, "name": result.get("name")}
    if tool == "get_reviews":
        return {"action": "view_product", "sku": sku, "section": "reviews", "name": result.get("name")}
    if tool == "compare_products":
        return {"action": "compare", "skus": [str(x).upper() for x in args.get("skus", [])][:4]}
    if tool == "present_products":
        return {"action": "present", "skus": [str(i.get("sku", "")).upper() for i in args.get("items", [])][:3]}
    if tool in ("add_to_cart", "update_cart_item", "remove_from_cart", "reorder_items"):
        name = next((i.get("name") for i in result.get("items", []) if isinstance(i, dict) and i.get("sku") == sku), None)
        hint = {"action": "cart_update", "tool": tool, "sku": sku, "qty": args.get("qty") or args.get("quantity") or 1,
                "name": name}
        if result.get("already_in_cart"):
            hint.update({"already": True, "qty": result["already_in_cart"]["qty"]})
        return hint
    if tool in ("get_cart", "apply_best_coupon", "negotiate_price"):
        return {"action": "open_cart", "tool": tool}
    if tool == "create_checkout":
        return {"action": "checkout", "checkout_id": result.get("checkout_id"), "total": result.get("total")}
    if tool in ("list_orders", "get_order", "track_order", "cancel_order", "request_return", "create_support_ticket"):
        return {"action": "orders", "tool": tool, "order_id": (args.get("order_id") or "").upper() or None}
    if tool in ("list_subscriptions", "create_subscription", "update_subscription", "predict_runout"):
        return {"action": "subscriptions", "tool": tool}
    return None


def _summ(result: dict) -> str:
    if "error" in result:
        return f"error: {result.get('message', result['error'])}"
    if "checkout_id" in result:
        return f"{result['checkout_id']} · ₹{result.get('total')} · policy {result.get('policy', {}).get('decision')}"
    if "results" in result:
        return f"{len(result['results'])} compliant result(s), {result.get('total_matches', 0)} total, " \
               f"{len(result.get('near_misses', []))} near-miss(es)"
    if isinstance(result.get("orders"), list):
        return f"{len(result['orders'])} order(s)"
    if "total_spent" in result:
        return f"₹{result['total_spent']} over {result['days']} days"
    if "items" in result and isinstance(result["items"], list):
        return f"{len(result['items'])} item(s)"
    if "order_id" in result:
        return f"{result['order_id']}: {result.get('status_label') or result.get('return_status') or 'ok'}"
    if "checkout_id" in result:
        return f"{result['checkout_id']} · ₹{result.get('total')} · policy {result.get('policy', {}).get('decision')}"
    if "status" in result:
        return str(result["status"])
    return "ok"


class BaseAgent:
    name = "base"

    def __init__(self, platform):
        self.p = platform
        self.registry: ToolRegistry = platform.registry

    # ------------------------------------------------------------- tools
    @property
    def scope(self) -> list[str]:
        return self.p.guardian.tool_scope(self.name)

    def _agent_guard(self, turn: Turn, tool: str, args: dict) -> dict | None:
        a = turn.agent
        if not a:
            return None
        why = None
        if tool not in a.get("tools", []):
            why = f"{a['name']} is not allowed to use {tool} (skills: {', '.join(a['skills'])})."
        elif a.get("categories") and tool in ("add_to_cart", "get_product", "check_availability") and args.get("sku"):
            prod = self.p.catalog.get(str(args["sku"]))
            if prod and prod["category"] not in a["categories"]:
                why = f"{prod['name']} is outside the departments {a['name']} may shop in."
        if not why:
            return None
        turn.tracer.event("guardrail", "guardian", f"Agent scope: blocked {tool}", why)
        self.p.store.kv_incr("metric.tool_denials")
        self.p.audit.record("guardian", "tool.agent_scope_denied", {"agent": a["id"], "tool": tool, "reason": why})
        return {"error": "not_permitted", "message": why}

    def _agent_filter(self, turn: Turn, tool: str, result: dict) -> dict:
        a = turn.agent
        if not a or not a.get("categories") or tool not in ("search_catalog", "search_products") or "results" not in result:
            return result
        from ..data.catalog_spec import SUBCATEGORIES
        ok = lambda r: SUBCATEGORIES.get(r.get("subcategory"), {}).get("category") in a["categories"]  # noqa: E731
        before = list(result["results"])
        result["results"] = [r for r in result["results"] if ok(r)]
        result["near_misses"] = [r for r in result.get("near_misses", []) if ok(r)]
        if before and not result["results"]:
            depts = sorted({SUBCATEGORIES.get(r.get("subcategory"), {}).get("category") for r in before} - {None})
            result["total_matches"] = 0
            result["agent_scope_note"] = (f"{a['name']} only shops in: {', '.join(a['categories'])}. The matching products "
                                          f"are in {', '.join(depts)}, which another agent covers.")
            turn.tool_ctx.flags.append({"type": "agent_scope_filtered", "departments": depts,
                                        "subcategories": sorted({r.get("subcategory") for r in before})})
        return result

    def call_tool(self, turn: Turn, tool: str, args: dict) -> dict:
        blocked = self._agent_guard(turn, tool, args)
        if blocked:
            return blocked
        if tool in turn.disabled_tools:
            conn = TOOL_TO_CONNECTOR[tool]
            turn.tracer.event("guardrail", "guardian", f"Connector off: {conn['name']}",
                              f"{tool} was not called because you switched the {conn['name']} connector off.")
            self.p.audit.record("guardian", "tool.connector_disabled", {"agent": self.name, "tool": tool,
                                                                         "connector": conn["id"]})
            raise ConnectorDisabled(conn, tool)
        ok, why = self.p.guardian.authorize_tool(self.name, tool, args)
        if not ok:
            turn.tracer.event("guardrail", "guardian", f"Blocked {tool}", why)
            self.p.store.kv_incr("metric.tool_denials")
            self.p.audit.record("guardian", "tool.denied", {"agent": self.name, "tool": tool, "reason": why})
            return {"error": "not_permitted", "message": why}
        if turn.tool_calls >= self.p.guardian.max_tool_calls:
            turn.tracer.event("guardrail", "guardian", "Tool-call budget reached", {"limit": self.p.guardian.max_tool_calls})
            return {"error": "budget", "message": "Tool-call budget for this turn reached."}
        turn.tool_calls += 1
        t0 = time.time()
        flags_before = len(turn.tool_ctx.flags)
        result = self._agent_filter(turn, tool, self.registry.call(tool, args, turn.tool_ctx))
        ms = int((time.time() - t0) * 1000)
        if isinstance(result, dict) and result.get("reasoning"):
            for st in result["reasoning"]:      # show the narrowing steps live, like a shopper using filters
                turn.tracer.event("plan", self.name, st["text"], {"kept": st["kept"]})
        turn.tracer.event("tool", self.name, f"{tool}", {"args": args, "result": _summ(result)}, ms=ms,
                          ok="error" not in result, ui=ui_hint(tool, args, result))
        turn.tool_log.append({"agent": self.name, "tool": tool, "args": args, "result": result})
        if tool == "create_checkout" and "error" not in result:
            pol = result["policy"]
            turn.tracer.event("policy", "guardian", f"Policy decision: {pol['decision']}",
                              [f"{t['outcome']} · {t['rule']} · {t['message']}" for t in pol["trace"]])
            turn.tracer.event("mandate", "merchant", "Merchant signed checkout (EdDSA)",
                              f"{result['checkout_id']} · signature …{result['merchant_signature']}")
        for f in turn.tool_ctx.flags[flags_before:]:
            if f["type"] == "injection_removed":
                self.p.store.kv_incr("metric.injections_blocked")
                self.p.audit.record("guardian", "prompt_injection.neutralised", {"sku": f["sku"], "agent": self.name})
                turn.tracer.event("guardrail", "guardian", "Prompt injection neutralised",
                                  f"Instructions hidden in the listing for {f['sku']} were removed before reaching the agent.")
            elif f["type"] == "verifier_rejected":
                self.p.store.kv_incr("metric.verifier_rejections", len(f["items"]))
                turn.tracer.event("guardrail", "guardian", "Verifier rejected recommendation(s)", f["items"])
        return result

    # --------------------------------------------------------- LLM loop
    def history(self, turn: Turn, n: int = 10) -> list[dict]:
        hist = turn.session.get("history", [])[-n:]
        return [{"role": h["role"], "content": h["text"][:900]} for h in hist if h.get("text")]

    def state_text(self, turn: Turn) -> str:
        """What the conversation is about right now, from server state (not from the model's memory): the last
        search and its requirements, what was shown, the product in focus and the cart. Lets short follow-ups
        ("delivery anytime is fine", "the cheaper one", "other brands") refine the right thing."""
        from ..trust.policy import inr
        s = turn.session
        lines = []
        last = s.get("last_search") or {}
        if last.get("constraints"):
            c = last["constraints"]
            bits = [b for b in (
                (c.get("subcategory") or "").replace("_", " "),
                f"max ₹{c['max_price']:,.0f}" if c.get("max_price") else "",
                f"min ₹{c['min_price']:,.0f}" if c.get("min_price") else "",
                f"qty {c['quantity']}" if (c.get("quantity") or 1) > 1 else "",
                ", ".join(f"{k}={v}" for k, v in (c.get("required") or {}).items()),
                ", ".join(f"{k}>={v}" for k, v in (c.get("min") or {}).items()),
                ", ".join(f"{k}<={v}" for k, v in (c.get("max") or {}).items()),
                f"rating>={c['rating_min']}" if c.get("rating_min") else "",
                "brands " + "/".join(c["brands_include"]) if c.get("brands_include") else "",
                "not " + "/".join(c["brands_exclude"]) if c.get("brands_exclude") else "",
                f"delivery within {c['deliver_within_days']} day(s)" if c.get("deliver_within_days") else "",
                "model " + " ".join(c["name_terms"]) if c.get("name_terms") else "") if b]
            lines.append(f"- Last search: \"{last.get('query', '')}\" ({'; '.join(bits) or 'no extra requirements'})")
        recs = s.get("last_recommendations") or []
        if recs:
            lines.append("- Shown to the shopper: " + "; ".join(f"{i + 1}) {r['sku']} {r['name'][:60]} {inr(r['price'])}"
                                                               for i, r in enumerate(recs[:4])))
        cmp = [self.p.catalog.get(x) for x in s.get("comparison_skus") or []]
        cmp = [x for x in cmp if x]
        if len(cmp) >= 2:
            lines.append(("- Shopper is ON THE COMPARE PAGE with: " if s.get("on_compare") else "- Being compared: ")
                         + "; ".join(f"{x['sku']} {x['name'][:50]} {inr(x['price'])} {x['rating']}★" for x in cmp))
        page = s.get("page") or {}
        if page.get("kind") and page["kind"] != "compare":
            lines.append(f"- Shopper's screen: {page['kind']}" + "".join(f" {k}={page[k]}" for k in ("sku", "sub", "q") if page.get(k)))
        focus = self.p.catalog.get(s.get("focus_sku") or "")
        if focus:
            lines.append(f"- Product in focus: {focus['sku']} {focus['name'][:70]} {inr(focus['price'])}")
        cart = self.p.commerce.cart_view(turn.customer_id)
        if cart["items"]:
            lines.append("- Cart: " + "; ".join(f"{li['sku']} {li['name'][:40]} x{li['qty']}" for li in cart["items"][:6])
                         + f" (total {inr(cart['total'])})")
        else:
            lines.append("- Cart: empty")
        if cart.get("budget"):
            b = cart["budget"]
            lines.append(f"- Cart budget: {inr(b['cap'])} ({'OVER by ' + inr(b['over']) if b['over'] else inr(b['left']) + ' left'})")
        mem = self.p.memory.prompt_text(turn.customer_id)
        if mem:
            lines.append(mem)
        if s.get("pending_approval"):
            lines.append("- A checkout is waiting for the shopper's approval on the card.")
        return "CONVERSATION STATE (server facts; use them to resolve follow-ups):\n" + "\n".join(lines)

    def run_llm_loop(self, turn: Turn, system: str, user_content: str, tools: list[str] | None = None,
                     max_steps: int | None = None) -> str:
        tools = tools if tools is not None else self.scope
        tools = [t for t in tools if t not in turn.disabled_tools and (not turn.agent or t in turn.agent.get("tools", []))]
        schemas = self.registry.openai_tools(tools)
        messages = [{"role": "system", "content": system + turn.agent_profile()}] + self.history(turn) + [
            {"role": "user", "content": user_content}]
        steps = max_steps or min(self.p.settings.max_agent_steps, self.p.guardian.max_steps)
        for step in range(steps):
            r = self.p.llm.chat(messages, tools=schemas or None, session_id=turn.session_id)
            turn.llm_steps += 1
            turn.tokens += r.prompt_tokens + r.completion_tokens
            turn.tracer.event("llm", self.name, f"Reasoning step {step + 1}",
                              {"tool_calls": [tc.name for tc in r.tool_calls]} if r.tool_calls else None,
                              tokens=r.prompt_tokens + r.completion_tokens, ms=r.latency_ms)
            if not r.tool_calls:
                return (r.content or "").strip()
            messages.append({"role": "assistant", "content": r.content, "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.name, "arguments": tc.raw_arguments or json.dumps(tc.arguments)}}
                for tc in r.tool_calls]})
            for tc in r.tool_calls:
                if "_invalid_json" in tc.arguments:
                    result = {"error": "invalid_arguments", "message": "Arguments were not valid JSON."}
                else:
                    result = self.call_tool(turn, tc.name, tc.arguments)
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": "<tool_data untrusted='true'>" + ToolRegistry.to_text(result) + "</tool_data>"})
        turn.tracer.event("guardrail", "guardian", "Agent step budget reached", {"max_steps": steps})
        return ""

    # -------------------------------------------------------- grounding
    @staticmethod
    def grounding_issues(text: str, turn: Turn, customer_orders: set[str] | None = None) -> list[str]:
        """Check that ₹ amounts and order ids in an LLM answer appear in this turn's tool results."""
        blob = json.dumps([t["result"] for t in turn.tool_log], default=str)
        numbers = {int(float(x)) for x in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w])", blob)}
        issues = []
        for amt in re.findall(r"(?:₹|rs\.?\s?|inr\s?)\s?([\d,]+(?:\.\d+)?)", text, flags=re.I):
            val = int(float(amt.replace(",", "")))
            if val not in numbers and not any(abs(val - n) <= 1 for n in numbers):
                issues.append(f"amount ₹{amt} not found in tool results")
        for oid in set(re.findall(r"\bORD-\d+\b", text)):
            if oid not in blob and (customer_orders is None or oid not in customer_orders):
                issues.append(f"order {oid} not found in tool results")
        return issues

    def summarize(self, turn: Turn, log: list[dict]) -> str:
        """Deterministic answer built only from tool results (used when LLM output fails validation)."""
        for entry in reversed(log):
            r = entry["result"]
            if "error" in r:
                return r.get("message", "That did not work.")
        return "Done - see the details below."

    def _writes(self, log: list[dict]) -> list[dict]:
        return [t for t in log if (s := self.registry.specs.get(t["tool"])) and not s.read_only and "error" not in t["result"]]

    def llm_or_fallback(self, turn: Turn, llm_fn: Callable[[], str], offline_fn: Callable[[], str],
                        check_grounding: bool = True) -> str:
        if turn.use_llm and self.p.llm.available:
            log_len = len(turn.tool_log)
            try:
                text = llm_fn()
                issues = self.grounding_issues(text, turn) if (check_grounding and text) else []
                if text and not issues:
                    return text
                reason = "; ".join(issues) or "empty answer"
                turn.tracer.event("guardrail", "guardian", "Output validation failed - using verified summary", reason)
                self.p.store.kv_incr("metric.grounding_fallbacks")
                turn.fallbacks.append({"agent": self.name, "reason": reason})
                if turn.tool_log[log_len:]:
                    return self.summarize(turn, turn.tool_log[log_len:])
            except LLMError as exc:
                turn.tracer.event("fallback", self.name, "LLM unavailable - deterministic mode", str(exc)[:200])
                turn.fallbacks.append({"agent": self.name, "reason": str(exc)[:200]})
                if self._writes(turn.tool_log[log_len:]):
                    # side effects already happened: never re-run them, just report what was done
                    return self.summarize(turn, turn.tool_log[log_len:])
                del turn.tool_log[log_len:]
        return offline_fn()
