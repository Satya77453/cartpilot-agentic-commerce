"""Orchestrator: plans which phase agents act on a message, hands off, and
stops a chain early when a step fails (e.g. nothing verified to add to cart)."""
from __future__ import annotations

import re

from ..connectors import ConnectorDisabled
from ..llm.client import LLMError
from ..llm.offline import RECS_RX, detect_subcategory, is_explicit_command, parse_budget, plan_turn, product_question
from ..memory import FORGET_RX, LIST_RX
from ..trust.policy import inr
from ..trust.privacy import redact
from . import prompts
from .base import AGENT_META, AgentResult, BaseAgent, Turn

ALLOWED = {"search", "cart", "checkout", "post_purchase"}

CANNED = {
    "greeting": ("Hi {name}! I'm CartPilot. Tell me what you need in one sentence - e.g. *\"wireless earphones "
                 "under ₹5,000 by Friday\"* - and I'll find verified options, negotiate, and prepare checkout for your "
                 "approval. I can also track orders, handle returns and manage refills."),
    "out_of_scope": "I'm a shopping agent, so I can only help with products, orders, returns and subscriptions.",
    "approval_reminder": ("For your security I can't approve payments from chat. Please review the approval card and "
                          "press **Approve** (with the passcode if asked) - that's the only way a payment can happen."),
    "clarify": "Could you tell me a bit more - what product are you looking for, or which order is this about?",
}


class Orchestrator(BaseAgent):
    name = "orchestrator"

    def plan(self, turn: Turn) -> tuple[list[dict], str | None]:
        recs = turn.session.get("last_recommendations") or []
        if turn.session.get("on_compare"):
            pq = product_question(turn.user_message, turn.session)
            if pq and pq["mode"] == "compare":
                turn.tracer.event("plan", "orchestrator", "Question about the products you're comparing",
                                  ", ".join(pq["skus"]))
                return [{"agent": "search", "task": turn.user_message, "mode": "compare", "skus": pq["skus"],
                         "sku": pq["skus"][0], "fast": True}], None
        msg = turn.user_message or ""
        if LIST_RX.search(msg):
            turn.tracer.event("plan", "orchestrator", "Memory: list what I remember", "Read from your profile, no LLM")
            return [{"agent": "cart", "task": "list memory", "memory": "list", "fast": True}], None
        fm = FORGET_RX.match(msg)
        if fm and self.p.memory.items(turn.customer_id):
            turn.tracer.event("plan", "orchestrator", "Memory: forget", fm.group("what"))
            return [{"agent": "cart", "task": "forget", "memory": "forget", "what": fm.group("what"), "fast": True}], None
        if self.p.memory.is_memory_statement(msg):
            turn.tracer.event("plan", "orchestrator", "Lasting preference stated: save it to shopper memory",
                              "Typed by rules (brand / reviews / size / diet / delivery / style) - no LLM needed")
            return [{"agent": "cart", "task": "remember", "memory": "save", "fast": True}], None
        if turn.session.get("budget_swaps") and re.search(r"\b(do|apply|make|accept)\s+(?:the\s+|those\s+|these\s+|all\s+)?swaps?\b|^\s*swap\s+(?:them|it|all)\b", msg.lower()):
            turn.tracer.event("plan", "orchestrator", "Apply the budget swaps the shopper agreed to")
            return [{"agent": "cart", "task": "apply swaps", "budget_apply": True, "fast": True}], None
        amount, rest = parse_budget(msg)
        if amount is not None:
            leftover = re.sub(r"\b(and|please|pls|also|my|the|cart|total|order|keep|it|for|me|of|a|budget|set)\b|[^\w\s]", " ", rest)
            if len(leftover.split()) <= 2 and not detect_subcategory(rest):
                turn.tracer.event("plan", "orchestrator", "Budget ledger", f"Cap the cart at ₹{amount:,}" if amount else "Remove the cap")
                return [{"agent": "cart", "task": "set budget", "budget": amount, "fast": True}], None
            # budget plus a shopping request: set the cap now, then plan the rest as usual
            res = self.p.commerce.set_budget(turn.customer_id, amount)
            turn.tracer.event("tool", "orchestrator", "set_budget", {"args": {"amount": amount}, "result": res.get("budget")})
            turn.session["budget_note"] = (f"💰 Cart budget set to **{inr(amount)}** - I'll keep the whole cart under it."
                                           if amount else "Budget removed.")
        if RECS_RX.search((turn.user_message or "").lower()):
            turn.tracer.event("plan", "orchestrator", "Cross-sell request: ask the recommendation models",
                              "Association rules · Markov chain · BPR · TF-IDF · price affinity → learned ranker")
            return [{"agent": "cart", "task": "recommend_for_cart", "recs": True, "fast": True}], None
        if is_explicit_command(turn.user_message, turn.session):
            steps = self._rule_plan(turn)
            if steps and steps[0]["agent"] in ALLOWED:
                for st in steps:
                    st["fast"] = True
                turn.tracer.event("plan", "orchestrator", "Fast path: explicit command",
                                  "Routed by rules (IDs or a clear action) - no LLM planning needed")
                return steps, None
        if turn.use_llm and self.p.llm.available:
            cart = self.p.commerce.cart_view(turn.customer_id)
            focus = self.p.catalog.get(turn.session.get("focus_sku") or "")
            ctx = (f"ACTIVE AGENT: {turn.agent['name']} (skills: {', '.join(turn.agent['skills'])})\n" if turn.agent else "") + (
                   f"RECOMMENDATIONS: " + ("; ".join(f"{i + 1}) {r['sku']} {r['name']} {inr(r['price'])}" for i, r in enumerate(recs)) or "none")
                   + f"\nPRODUCT IN FOCUS: {focus['sku'] + ' ' + focus['name'] if focus else 'none'}"
                   + f"\nCART: {cart['item_count']} item(s), total {inr(cart['total'])}"
                   + f"\nPENDING APPROVAL: {'yes' if turn.session.get('pending_approval') else 'no'}"
                   + f"\nSHOPPER: {turn.customer['name']}")
            try:
                data, r = self.p.llm.json(
                    [{"role": "system", "content": prompts.ORCHESTRATOR}] + self.history(turn, 8)
                    + [{"role": "user", "content": f"{ctx}\n{self.state_text(turn)}\n\nSHOPPER MESSAGE: {turn.llm_message}"}],
                    prompts.ORCHESTRATOR_SCHEMA, "plan", session_id=turn.session_id)
                turn.llm_steps += 1
                turn.tokens += r.prompt_tokens + r.completion_tokens
                turn.tracer.event("llm", "orchestrator", "Planning", tokens=r.prompt_tokens + r.completion_tokens, ms=r.latency_ms)
                steps = []
                for s in (data.get("steps") or [])[:4]:
                    if s.get("agent") not in ALLOWED:
                        continue
                    sku = s.get("sku")
                    if sku and sku != "$top" and not self.p.catalog.get(sku):
                        turn.tracer.event("guardrail", "guardian", "Planner referenced unknown SKU - ignored", sku)
                        sku = None
                    steps.append({"agent": s["agent"], "task": s.get("task", ""), "sku": sku})
                if steps or data.get("reply"):
                    return steps, data.get("reply")
            except LLMError as exc:
                turn.tracer.event("fallback", "orchestrator", "Planner LLM unavailable - rule-based plan", str(exc)[:160])
                turn.fallbacks.append({"agent": "orchestrator", "reason": str(exc)[:160]})
        return self._rule_plan(turn), None

    @staticmethod
    def _rule_plan(turn: Turn) -> list[dict]:
        """Rule-based plan. Step tasks are redacted because specialist agents may forward them to the LLM."""
        steps = plan_turn(turn.user_message, turn.session)
        for st in steps:
            st["task"] = redact(st.get("task") or "")
        return steps

    def run(self, turn: Turn, agents: dict) -> AgentResult:
        steps, reply = self.plan(turn)
        canned = [s for s in steps if s["agent"] == "orchestrator"]
        if canned or not steps:
            key = canned[0]["task"] if canned else "clarify"
            turn.tracer.event("plan", "orchestrator", "No specialist needed", key)
            first = turn.customer["name"].split()[0]
            if turn.agent and key == "greeting" and not reply:
                return AgentResult(f"Hi {first}! I'm **{turn.agent['name']}** - {turn.agent.get('tagline') or ''}. "
                                   "Tell me what you need in one sentence.")
            text = reply or CANNED.get(key, CANNED["clarify"]).format(name=first)
            note = turn.session.pop("budget_note", None)
            return AgentResult(f"{note}\n\n{text}" if note else text)
        if turn.agent:
            allowed = [s for s in steps if s["agent"] in turn.agent["skills"]]
            dropped = [s for s in steps if s["agent"] not in turn.agent["skills"]]
            if dropped:
                labels = ", ".join(dict.fromkeys(AGENT_META[s["agent"]]["label"] for s in dropped))
                turn.tracer.event("guardrail", "guardian", f"Agent scope: {turn.agent['name']}",
                                  f"Skipped {labels} - not one of this agent's skills.")
            if not allowed:
                what = {"search": "finding products", "cart": "changing the cart", "checkout": "checking out",
                        "post_purchase": "orders, returns and refills"}
                need = ", ".join(dict.fromkeys(what[s["agent"]] for s in dropped))
                return AgentResult(f"I'm **{turn.agent['name']}**, so I can't help with {need}. Switch to "
                                   f"**CartPilot** (agent picker at the top of this chat) and ask again.", ok=False)
            steps = allowed
        turn.tracer.event("plan", "orchestrator", "Plan", " → ".join(AGENT_META[s["agent"]]["label"] for s in steps))
        texts = []
        for i, step in enumerate(steps):
            agent = agents[step["agent"]]
            turn.tracer.event("handoff", "orchestrator", f"Hand-off to {AGENT_META[step['agent']]['label']}", step.get("task"))
            log_len = len(turn.tool_log)
            try:
                result = agent.handle(turn, step)
            except ConnectorDisabled as off:
                done = [self.registry.specs[t["tool"]].title for t in self._writes(turn.tool_log[log_len:])]
                texts.append((f"Done so far: {', '.join(done)}. " if done else "")
                             + f"I couldn't finish this because the **{off.connector['name']}** connector is switched off. "
                             f"Turn it on under **Connectors** and ask me again.")
                turn.tracer.event("plan", "orchestrator", "Chain stopped", f"{off.connector['name']} connector is off.")
                break
            if result.text:
                texts.append(result.text)
            if not result.ok and i < len(steps) - 1:
                turn.tracer.event("plan", "orchestrator", "Chain stopped",
                                  f"{AGENT_META[step['agent']]['label']} did not complete; skipping remaining steps.")
                break
        note = turn.session.pop("budget_note", None)
        if note:
            texts.insert(0, note)
        return AgentResult("\n\n".join(texts))
