"""Phase agents: Search & Discovery, Cart & Negotiation, Checkout, Post-purchase.

Each agent has an LLM path (tool-calling loop) and a deterministic path. Both call
the same tools through the same least-privilege gateway, so traces, guardrails and
audit look identical in either mode.
"""
from __future__ import annotations

import re
from datetime import date

from ..llm.offline import (match_items, normalise, parse_post_purchase, parse_shopping_intent, product_question,
                           resolve_reference)
from ..trust.policy import inr
from ..trust.verifier import check_product
from . import prompts
from .base import AgentResult, BaseAgent, Turn


def fmt_date(iso: str | None) -> str:
    if not iso:
        return "-"
    try:
        return date.fromisoformat(iso[:10]).strftime("%a %d %b")
    except ValueError:
        return iso


def profile_summary(c: dict) -> str:
    addr = next((a for a in c.get("addresses", []) if a.get("default")), {})
    prefs = c.get("preferences", {})
    return (f"{c['name']}; default delivery {addr.get('city')} {addr.get('pincode')}; shoe size UK {prefs.get('shoe_size_uk')}; "
            f"apparel size {prefs.get('apparel_size')}; diet {prefs.get('diet')}; eco preference {prefs.get('eco_preference')}; "
            f"favourite brands {', '.join(prefs.get('favorite_brands', [])) or '-'}; avoid brands "
            f"{', '.join(prefs.get('avoid_brands', [])) or '-'}")


def constraints_to_args(query: str, c: dict) -> dict:
    args = {"query": query or (c.get("subcategory") or "").replace("_", " "), "subcategory": c.get("subcategory"),
            "max_price": c.get("max_price"), "min_price": c.get("min_price"), "quantity": c.get("quantity"),
            "required_attributes": c.get("required"), "min_attributes": c.get("min"), "max_attributes": c.get("max"),
            "rating_min": c.get("rating_min"), "brands_include": c.get("brands_include"),
            "brands_exclude": c.get("brands_exclude"), "deliver_within_days": c.get("deliver_within_days"),
            "pincode": c.get("pincode"), "exclude_terms": c.get("exclude_terms")}
    return {k: v for k, v in args.items() if v not in (None, [], {}, "")}


def chips(c: dict) -> list[str]:
    out = []
    if c.get("subcategory"):
        out.append(c["subcategory"].replace("_", " "))
    for k, v in (c.get("required") or {}).items():
        out.append(k.replace("_", " ") if v is True else f"{k.replace('_', ' ')} {v}")
    for k, v in (c.get("min") or {}).items():
        out.append(f"{k.replace('_', ' ')} ≥ {v:g}" if isinstance(v, (int, float)) else f"{k} ≥ {v}")
    for k, v in (c.get("max") or {}).items():
        out.append(f"{k.replace('_', ' ')} ≤ {v:g}" if isinstance(v, (int, float)) else f"{k} ≤ {v}")
    if c.get("max_price"):
        out.append(f"≤ {inr(c['max_price'])}" + (f" for {c['quantity']}" if (c.get("quantity") or 1) > 1 else ""))
    if c.get("rating_min"):
        out.append(f"{c['rating_min']}★+")
    for t in c.get("name_terms") or []:
        out.append(t.upper() if any(ch.isdigit() for ch in t) else t.title())
    for b in c.get("brands_exclude") or []:
        out.append(f"not {b}")
    if c.get("deliver_within_days"):
        out.append(f"delivery ≤ {c['deliver_within_days']}d")
    return out


# =============================================================== Search
def _pct_list(items: list[dict]) -> str:
    return ", ".join(f"{i['theme']} ({i['mentioned_by_pct']}%)" for i in items)


def review_summary(r: dict) -> str:
    avg = r["average_rating"]
    verdict = ("Strongly positive, with only minor complaints." if avg >= 4.5 else
               "Mostly positive." if avg >= 4.0 else "Mixed - check the complaints before you buy." if r["disliked"]
               else "Mixed star ratings, though no complaint comes up repeatedly in the written reviews.")
    head = f"**{r['name']}** is rated {avg}★ from {r['review_count']:,} ratings"
    if r.get("written_reviews") is not None:
        head += f"; I read all {r['written_reviews']} written reviews."
    else:
        head += f" ({r['star_split_pct']['5']}% five-star)."
    lines = [head,
             f"- Buyers like: {_pct_list(r['liked']) if r['liked'] else 'no single theme stands out'}",
             f"- Common complaints: {_pct_list(r['disliked']) if r['disliked'] else 'none repeated across reviews'}"]
    quote = next((h for h in r.get("highlights", []) if len(h.get("text", "")) > 25), None)
    if quote and r.get("written_reviews") is not None:
        text = quote["text"].replace("\n", " ")
        lines.append(f"- In their words: \"{text[:160]}{'…' if len(text) > 160 else ''}\" ({quote['author']})")
    lines.append(f"- Verdict: {verdict}")
    return "\n".join(lines)


def detail_summary(p: dict) -> str:
    attrs = "; ".join(f"{k.replace('_', ' ')}: {', '.join(map(str, v)) if isinstance(v, list) else ('yes' if v is True else 'no' if v is False else v)}"
                      for k, v in list(p.get("attributes", {}).items())[:6])
    off = round(100 * (1 - p["price"] / p["mrp"])) if p["mrp"] > p["price"] else 0
    when = f"delivery by {fmt_date(p['delivery_eta'])}" if p.get("in_stock") else "currently out of stock"
    return (f"**{p['name']}** by {p['brand']}: {inr(p['price'])}" + (f" ({off}% below MRP {inr(p['mrp'])})" if off else "")
            + f", {p['rating']}★ from {p['reviews']:,} reviews.\n- Key specs: {attrs}\n"
            f"- {when[:1].upper() + when[1:]}, {p['return_days']}-day returns"
            + (f", {p['warranty_months']}-month warranty." if p.get("warranty_months") else "."))


def compare_summary(items: list[dict]) -> str:
    if len(items) < 2:
        return "I need at least two products to compare."
    cheap = min(items, key=lambda p: p["price"])
    best = max(items, key=lambda p: (p["rating"], p["reviews"]))
    fast = min((p for p in items if p.get("in_stock")), key=lambda p: p.get("delivery_days") or 99, default=None)
    lines = [f"- Cheapest: **{cheap['name']}** at {inr(cheap['price'])}",
             f"- Best rated: **{best['name']}** ({best['rating']}★ from {best['reviews']:,} reviews)"]
    if fast:
        lines.append(f"- Fastest delivery: **{fast['name']}** (by {fmt_date(fast['delivery_eta'])})")
    diffs = [k for k in {k for p in items for k in p.get("attributes", {})}
             if len({str(p.get("attributes", {}).get(k)) for p in items}) > 1 and k not in ("sizes", "color")]
    if diffs:
        lines.append("- They differ on: " + ", ".join(sorted(d.replace("_", " ") for d in diffs)[:5]))
    return f"Here's how the {len(items)} compare:\n" + "\n".join(lines)


class SearchAgent(BaseAgent):
    name = "search"

    def handle(self, turn: Turn, step: dict) -> AgentResult:
        today = self.p.clock.today()
        c_prof = turn.customer
        pq = ({"mode": step["mode"], "skus": step.get("skus") or []} if step.get("mode")
              else product_question(turn.user_message, turn.session))
        if pq:
            return self._product_qa(turn, pq["mode"], [s for s in pq["skus"] if self.p.catalog.get(s)])

        parsed_intent = parse_shopping_intent(turn.user_message, c_prof, today)
        turn.tool_ctx.budget_limit = parsed_intent["constraints"].get("max_price")
        turn.tool_ctx.budget_qty = parsed_intent["constraints"].get("quantity") or 1

        def llm() -> str:
            system = prompts.SEARCH.format(today=today.isoformat(), profile=profile_summary(c_prof),
                                           vocab=self.p.catalog.vocabulary())
            return self.run_llm_loop(turn, system, f"Shopper request: {turn.llm_message}\nOrchestrator task: {step['task']}\n"
                                                   f"{self.state_text(turn)}")

        def offline() -> str:
            if step.get("refine") and turn.session.get("last_search"):
                return self._refine_offline(turn)
            parsed = parse_shopping_intent(turn.user_message, c_prof, today)
            c = parsed["constraints"]
            for note in c.pop("notes", []):
                turn.tracer.event("plan", "search", "Personalisation", note)
            res = self.call_tool(turn, "search_catalog", constraints_to_args(parsed["query"], c))
            if res.get("error"):
                return res["message"]
            results = res["results"]
            if not results:
                return self._no_results(turn, res, constraints_to_args(parsed["query"], c))
            items = [{"sku": r["sku"], "reason": self._reason(r)} for r in results[:8 if res.get("browse") else 3]]
            self.call_tool(turn, "present_products", {"items": items, "summary": ", ".join(chips(c))})
            top = results[0]
            if res.get("relaxed"):
                named = " ".join(x.upper() if any(ch.isdigit() for ch in x) else x.title()
                                 for x in turn.tool_ctx.relaxed_names)
                return (f"There's no **{named}** model that meets every requirement ({', '.join(chips(c))}), so these are the "
                        f"closest other models - they are not {named}. Best of them: **{top['name']}** at "
                        f"{inr(top['price'])}, {top['rating']}★, arriving {fmt_date(top['delivery_eta'])}.")
            if res.get("browse"):
                what = (res.get("group") or "") + "s" if res.get("group") else ", ".join(chips(c)) or "products"
                names = ", ".join(r["name"].split(" by ")[0] for r in results[:8])
                return (f"That's a broad request, so I looked around first instead of picking a winner. The store has "
                        f"{res['total_matches']:,} {what} across {res.get('kinds', len(results))} kinds. Here is one of each "
                        f"(the best-rated of its kind): {names}.\n\nTell me which ones and how much you need, or a budget "
                        f"(e.g. *{res.get('example', 'a budget or a feature')}*), and I'll narrow it down.")
            if res.get("reasoning"):
                goal = {"budget": "budget-friendly", "value": "best value for money", "premium": "premium",
                        "top_rated": "top-rated"}[res["goal"]]
                how = "\n".join(f"{i + 1}. {st['text']}" for i, st in enumerate(res["reasoning"][1:-1]))
                return (f"You asked for {goal}, so I checked all {res['total_matches']} matches ({', '.join(chips(c))}) "
                        f"and narrowed them like you would:\n{how}\n\nBest pick: **{top['name']}** at {inr(top['price'])}, "
                        f"{top['rating']}★ from {top['reviews']:,} ratings, arriving {fmt_date(top['delivery_eta'])}.")
            text = (f"I found {res['total_matches']} product(s) that meet all of your requirements "
                    f"({', '.join(chips(c))}). Top pick: **{top['name']}** at {inr(top['price'])}, {top['rating']}★, "
                    f"arriving {fmt_date(top['delivery_eta'])}.")
            if c.get("required", {}).get("size") and "size" not in normalise(turn.user_message):
                text += f" I used your saved size ({c['required']['size']})."
            return text

        text = self.llm_or_fallback(turn, llm, offline)
        self._ensure_presented(turn)
        gap = next((b for b in turn.tool_ctx.ui_blocks if b["type"] == "budget_gap"), None)
        if gap:
            text = gap["message"]
        presented = any(b["type"] == "products" and b["items"] for b in turn.tool_ctx.ui_blocks)
        return AgentResult(text, ok=presented, data={"constraints": turn.tool_ctx.last_constraints})

    # ------------------------------------------------------------ product Q&A
    QA_TOOLS = {"reviews": ["get_reviews", "get_product"], "details": ["get_product", "check_availability", "get_reviews"],
                "compare": ["compare_products", "get_reviews"]}

    def _product_qa(self, turn: Turn, mode: str, skus: list[str]) -> AgentResult:
        """Reviews summary, product details or a side-by-side comparison for products already in the conversation."""
        recs = turn.session.get("last_recommendations") or []
        if not skus:
            options = [r["name"] for r in recs[:3]]
            self.call_tool(turn, "ask_user", {"question": "Which product do you mean?", "options": options or ["Show me today's deals"]})
            return AgentResult("Which product do you mean? Pick one below, or tell me its name or SKU.")
        names = {s: self.p.catalog.get(s)["name"] for s in skus}
        turn.tracer.event("plan", "search", f"Product question: {mode}", ", ".join(f"{s} {n}" for s, n in names.items()))

        def llm() -> str:
            system = prompts.PRODUCT_QA.format(profile=profile_summary(turn.customer))
            user = (f"Shopper question: {turn.llm_message}\nQuestion type: {mode}\n"
                    f"Product(s): " + "; ".join(f"{s} = {n}" for s, n in names.items()) + "\n" + self.state_text(turn))
            return self.run_llm_loop(turn, system, user, tools=self.QA_TOOLS[mode], max_steps=3)

        def offline() -> str:
            if mode == "reviews":
                r = self.call_tool(turn, "get_reviews", {"sku": skus[0]})
                return r.get("message") if r.get("error") else review_summary(r)
            if mode == "compare":
                r = self.call_tool(turn, "compare_products", {"skus": skus})
                return r.get("message") if r.get("error") else compare_summary(r["products"])
            r = self.call_tool(turn, "get_product", {"sku": skus[0]})
            return r.get("message") if r.get("error") else detail_summary(r)

        if mode == "compare":
            return self._choose(turn, skus)
        text = self.llm_or_fallback(turn, llm, offline)
        self._qa_blocks(turn, mode, skus)
        turn.session["focus_sku"] = skus[0]
        return AgentResult(text)

    def _choose(self, turn, skus):
        from ..commerce.choice import choose
        r = self.call_tool(turn, "compare_products", {"skus": list(dict.fromkeys(skus))})
        items = r.get("products", [])
        if len(items) < 2:
            return AgentResult(r.get("message", "Select two available models to compare."), ok=False)
        turn.session["comparison_skus"] = [p["sku"] for p in items]
        cap = parse_shopping_intent(turn.user_message, turn.customer, self.p.clock.today())["constraints"].get("max_price")
        if cap is None and turn.session.get("comparison_limit_skus") == sorted(skus):
            cap = turn.session.get("comparison_limit")
        turn.session.update(comparison_limit=cap, comparison_limit_skus=sorted(skus))
        eligible = [p for p in items if p.get("in_stock") and (not cap or p["price"] <= cap)]
        if not eligible:
            turn.session.pop("focus_sku", None)
            turn.session["last_recommendations"] = []
            return AgentResult("None of those models is available within your filters. I left the cart unchanged.", ok=False)
        pick, reason, criterion = choose(eligible, normalise(turn.user_message))
        check = self.call_tool(turn, "check_availability", {"sku": pick["sku"]})
        if not check.get("in_stock"):
            return AgentResult("I couldn't confirm stock for the leading model. Please refresh this comparison.", ok=False)
        turn.session["focus_sku"] = pick["sku"]
        turn.session["last_recommendations"] = [{k:p[k] for k in ("sku","name","price")} for p in eligible]
        turn.tool_ctx.ui_blocks.extend([{"type":"choice","winner":pick,"criterion":criterion,"reason":reason},
                                        {"type":"compare","products":eligible}])
        return AgentResult(f"My pick for {criterion} is **{pick['name']}** ({pick['sku']}) at {inr(pick['price'])}. "
                           f"{reason} In stock for delivery by {fmt_date(check['delivery_eta'])}.")

    def _qa_blocks(self, turn: Turn, mode: str, skus: list[str]) -> None:
        """Cards for the UI, built from this turn's tool results (read-only tools are called if the LLM skipped them)."""
        def result(tool: str, args: dict) -> dict:
            hit = next((t["result"] for t in reversed(turn.tool_log) if t["tool"] == tool and t["args"] == args
                        and "error" not in t["result"]), None)
            return hit or self.call_tool(turn, tool, args)
        blocks = turn.tool_ctx.ui_blocks
        if mode == "reviews":
            r = result("get_reviews", {"sku": skus[0]})
            if "error" not in r:
                view = self.p.catalog.public(self.p.catalog.get(skus[0]))
                view.pop("_injection_flags", None)
                blocks.append({"type": "reviews", "product": view, "reviews": r})
        elif mode == "compare":
            r = result("compare_products", {"skus": skus})
            if "error" not in r:
                blocks.append({"type": "compare", "products": r["products"]})
        else:
            r = result("get_product", {"sku": skus[0]})
            if "error" not in r:
                blocks.append({"type": "products", "items": [r], "constraints": {}, "rejected": []})

    @staticmethod
    def _reason(r: dict) -> str:
        bits = [f"meets all {sum(1 for x in r['compliance'] if x['ok'])} checks", f"{r['rating']}★ ({r['reviews']} reviews)"]
        if r.get("delivery_eta"):
            bits.append(f"arrives {fmt_date(r['delivery_eta'])}")
        if r["mrp"] > r["price"]:
            bits.append(f"{round(100 * (1 - r['price'] / r['mrp']))}% below MRP")
        text = "; ".join(bits)
        return text[:1].upper() + text[1:]

    def _refine_offline(self, turn: Turn) -> str:
        """'cheaper', 'other brands', 'delivery anytime is fine', 'under 30k': change the last search, keep the rest."""
        import copy
        last = turn.session["last_search"]
        c = copy.deepcopy(last.get("constraints") or {})
        query = last.get("query", "")
        t = normalise(turn.user_message)
        recs = turn.session.get("last_recommendations") or []
        changed = []
        qty = int(c.get("quantity") or 1)
        if re.search(r"\b(cheaper|less expensive|lower price)\b", t):
            ref = min((r["price"] for r in recs), default=None)
            ref = ref * qty if ref else c.get("max_price")          # max_price is the total for the quantity
            if ref:
                c["max_price"] = int(ref) - 1
                changed.append(f"under {inr(ref)}")
        d = re.search(r"\b(?:within|in|by)\s+(\d+)\s*(day|days|week|weeks)\b", t)
        if d:
            c["deliver_within_days"] = int(d.group(1)) * (7 if d.group(2).startswith("week") else 1)
            changed.append(f"delivery within {c['deliver_within_days']} day(s)")
        m = re.search(r"\b(?:under|below|within|less than|max)\s+(?:rs\s*)?(\d+(?:\.\d+)?)\s*(k)?\b"
                      r"(?!\s*(?:days?|weeks?|hours?|hrs?|mins?|minutes?))", t)
        if m and not d:
            c["max_price"] = int(float(m.group(1)) * (1000 if m.group(2) else 1))
            changed.append(f"budget {inr(c['max_price'])}")
        if re.search(r"\b(other|different|another) brands?\b", t):
            shown = sorted({p["brand"] for r in recs if (p := self.p.catalog.get(r["sku"]))})
            c["brands_exclude"] = sorted(set(c.get("brands_exclude") or []) | set(shown))
            c["brands_include"] = []
            for b in shown:       # "Samsung phone" -> other brands: the old query must not pin Samsung again
                query = re.sub(rf"\b{re.escape(b)}\b", " ", query, flags=re.I)
            changed.append("not " + ", ".join(shown) if shown else "other brands")
        if re.search(r"\b(better|higher|top) rated\b", t):
            c["rating_min"] = round(max(4.2, (c.get("rating_min") or 0) + 0.2), 1)
            changed.append(f"{c['rating_min']}★+")
        if re.search(r"\b(delivery any ?time|any ?time is fine|no rush|slower delivery|any delivery)\b", t):
            c["deliver_within_days"] = None
            changed.append("any delivery date")
        if re.search(r"\bany colou?r\b", t):
            (c.get("required") or {}).pop("color", None)
            changed.append("any colour")
        turn.tracer.event("plan", "search", "Refining your last search", ", ".join(changed) or "same requirements")
        args = constraints_to_args(query, c)
        res = self.call_tool(turn, "search_catalog", args)
        if res.get("error"):
            return res["message"]
        if not res["results"]:
            return self._no_results(turn, res, args)
        items = [{"sku": r["sku"], "reason": self._reason(r)} for r in res["results"][:3]]
        self.call_tool(turn, "present_products", {"items": items, "summary": ", ".join(chips(c))})
        top = res["results"][0]
        return (f"Updated your search ({', '.join(changed) or 'same requirements'}; everything else unchanged): "
                f"{res['total_matches']} match. Top pick: **{top['name']}** at {inr(top['price'])}, {top['rating']}★, "
                f"arriving {fmt_date(top['delivery_eta'])}.")

    def _closest(self, turn: Turn, res: dict, args: dict) -> list[dict]:
        """Closest products when nothing meets every requirement: the near-misses (fail exactly one check), else the
        best matches for the same kind of product, each with the requirements it misses spelled out."""
        c = turn.tool_ctx.last_constraints or {}
        if c.get("max_price"):
            return []
        pin = c.get("pincode")
        today = self.p.clock.today()
        picks = [(n["sku"], n["failed"]) for n in res.get("near_misses", [])[:3]]
        if not picks:
            broad = self.p.catalog.search(args.get("query", ""), {"subcategory": c.get("subcategory"), "pincode": pin},
                                          turn.customer, limit=3)
            for r in broad["results"]:
                failed = [x for x in check_product(self.p.catalog.get(r["sku"]), c, today) if not x["ok"]]
                picks.append((r["sku"], [f"{x['label']} (actual: {x['detail']})" for x in failed]))
        items = []
        for sku, failed in picks:
            p = self.p.catalog.get(sku)
            if not p or (turn.agent and turn.agent.get("categories") and p["category"] not in turn.agent["categories"]):
                continue
            v = self.p.catalog.public(p, pin)
            v.pop("_injection_flags", None)
            v["misses"] = failed[:2]
            items.append(v)
        if items:
            turn.tool_ctx.ui_blocks.append({"type": "near_misses", "items": items,
                                            "note": "Closest options - each card shows what it misses"})
        return items

    def _no_results(self, turn: Turn, res: dict, args: dict | None = None) -> str:
        items = self._closest(turn, res, args or {})
        if not items:
            return ("Nothing in the store matches that yet. Try fewer requirements or a different product, "
                    "and I'll search again.")
        lines = [f"- **{v['name']}** ({inr(v['price'])}, {v['rating']}★) - misses: {v['misses'][0] if v['misses'] else 'nothing'}"
                 for v in items]
        return ("No product meets every requirement, so here are the closest options and what each one misses:\n"
                + "\n".join(lines) + "\nTell me which requirement can bend, or pick one.")

    def _ensure_presented(self, turn: Turn) -> None:
        blocks = turn.tool_ctx.ui_blocks
        if any(b["type"] in ("products", "near_misses") and b.get("items") for b in blocks):
            return
        asked = any(b["type"] == "question" for b in blocks)
        last = next((t for t in reversed(turn.tool_log) if t["tool"] == "search_catalog" and t["result"].get("results")), None)
        if last:
            if not asked:
                items = [{"sku": r["sku"], "reason": self._reason(r)} for r in last["result"]["results"][:3]]
                self.call_tool(turn, "present_products", {"items": items, "summary": "auto-presented verified results"})
            return
        empty = next((t for t in reversed(turn.tool_log) if t["tool"] == "search_catalog" and "error" not in t["result"]), None)
        c = turn.tool_ctx.last_constraints or {}
        if empty and c.get("max_price"):
            if any(b["type"] == "budget_gap" for b in blocks):
                return
            cap = c["max_price"]
            probe = empty["result"].get("floor_check", {})
            total = probe.get("total")
            qty = c.get("quantity") or 1
            message = f"No match within **{inr(cap)}** in this store. "
            if total and total > cap:
                stock = self.call_tool(turn, "check_availability", {"sku":probe["sku"], "qty":qty, "pincode":c.get("pincode")})
                if not stock.get("in_stock"):
                    total = None
            else:
                total = None
            if total:
                message += (f"I checked {probe['count']} options against your other filters. The lowest item total is "
                            f"**{inr(total)}**, {inr(total-cap)} above your limit before delivery. ")
            else:
                message += "I couldn't verify a match even without the price limit. Try changing another requirement. "
            message += "I kept your budget and left your cart unchanged."
            blocks[:] = [b for b in blocks if b["type"] not in ("question","products","near_misses")]
            blocks.append({"type":"budget_gap","cap":cap,"floor":total,"count":probe.get("count",0),
                           "sub":c.get("subcategory"),"quantity":qty,"message":message})
            return
        if empty:   # nothing matched: always show the closest options, even if the model also asked a question
            self._closest(turn, empty["result"], empty["args"])

    def summarize(self, turn: Turn, log: list[dict]) -> str:
        self._ensure_presented(turn)
        block = next((b for b in turn.tool_ctx.ui_blocks if b["type"] == "products" and b["items"]), None)
        if block:
            top = block["items"][0]
            return (f"Here are {len(block['items'])} verified option(s). Top pick: **{top['name']}** at {inr(top['price'])}, "
                    f"{top['rating']}★, arriving {fmt_date(top.get('delivery_eta'))}.")
        if any(b["type"] == "near_misses" and b.get("items") for b in turn.tool_ctx.ui_blocks):
            return "Nothing meets every requirement, so here are the closest options - each card shows what it misses."
        return "I couldn't find a product that meets every requirement."


# ================================================================= Cart
NEGOTIATE_RX = re.compile(r"\b(negotiate|haggle|better price|discount|deal|cheaper|bargain|best price|coupon|promo)\b")


class CartAgent(BaseAgent):
    name = "cart"

    def handle(self, turn: Turn, step: dict) -> AgentResult:
        cid = turn.customer_id
        if step.get("recs"):
            return _cross_sell(self, turn)
        if step.get("memory"):
            return _memory_step(self, turn, step)
        if "budget" in step:
            return _budget_step(self, turn, step["budget"])
        if step.get("budget_apply"):
            done = []
            for o in turn.session.pop("budget_swaps", []):
                r = self.call_tool(turn, "swap_cart_item", {"from_sku": o["from"]["sku"], "to_sku": o["to"]["sku"]})
                if not r.get("error"):
                    done.append(f"{o['from']['name']} → {o['to']['name']}")
            cart = self.p.commerce.cart_view(cid)
            b = cart.get("budget")
            tail = (f" Cart total {inr(cart['total'])}" + (f", {inr(b['left'])} under your {inr(b['cap'])} budget." if b and not b["over"]
                    else f", still {inr(b['over'])} over." if b else "."))
            return AgentResult(("Swapped: " + "; ".join(done) + "." if done else "Those swaps are no longer possible.") + tail)
        recs = turn.session.get("last_recommendations") or []
        msg = normalise(turn.user_message)
        sku = step.get("sku")
        if sku == "$top":
            if not recs:
                return AgentResult("I don't have a verified product to add yet.", ok=False)
            sku = recs[0]["sku"]
        wants_neg = bool(NEGOTIATE_RX.search(msg))
        wants_remove = bool(re.search(r"\b(remove|delete|drop)\b", msg))
        qty = int((turn.tool_ctx.last_constraints or {}).get("quantity") or turn.session.get("last_quantity") or 1)
        m = re.search(r"\b(\d+)\s*(?:x|units?|pieces?|packs?)\b", msg)
        if m:
            qty = int(m.group(1))
        texts = []
        if sku and not wants_remove and self.p.catalog.get(sku):
            # deterministic fast path: unambiguous add, no LLM call needed. Already in the cart? Then "buy it" /
            # "add it" keeps the cart as it is - only "one more" / "another" / "3 units" changes the quantity.
            more = bool(re.search(r"\b(more|another|extra|additional|again|one more)\b", msg))
            res = self.call_tool(turn, "add_to_cart", {"sku": sku, "qty": qty, "increment": more})
            if res.get("error"):
                return AgentResult(res["message"], ok=False)
            p = self.p.catalog.get(sku)
            if res.get("already_in_cart"):
                have = res["already_in_cart"]["qty"]
                if m and qty != have:
                    res = self.call_tool(turn, "update_cart_item", {"sku": sku, "qty": qty})
                    if res.get("error"):
                        return AgentResult(res["message"], ok=False)
                    texts.append(f"**{p['name']}** was already in your cart - I changed the quantity from {have} to {qty} "
                                 f"(cart total {inr(res['total'])}).")
                else:
                    texts.append(f"**{p['name']}** is already in your cart (×{have}), so I didn't add it again.")
                    turn.session["already_in_cart"] = sku
            else:
                texts.append(f"Added **{p['name']}** ×{qty} to your cart (cart total {inr(res['total'])}).")
            if not wants_neg:
                turn.tool_ctx.ui_blocks.append({"type": "cart", "cart": self.p.commerce.cart_view(cid)})
                return AgentResult(" ".join(texts))

        def llm() -> str:
            rec_txt = "; ".join(f"{i + 1}) {r['sku']} {r['name']} {inr(r['price'])}" for i, r in enumerate(recs)) or "none"
            user = (f"Shopper message: {turn.llm_message}\nOrchestrator task: {step['task']}\n"
                    f"RECOMMENDATIONS: {rec_txt}\nShopper loyalty tier: {turn.customer.get('loyalty_tier')}\n"
                    f"{self.state_text(turn)}")
            if texts:
                user += "\nAlready done this turn: " + " ".join(texts)
            return self.run_llm_loop(turn, prompts.CART, user)

        def offline() -> str:
            if wants_neg:
                return self._negotiate_offline(turn)
            if wants_remove:
                cart = self.p.commerce.cart_view(cid)
                target = resolve_reference(msg, recs) or next(
                    (li["sku"] for li in cart["items"] if any(w in li["name"].lower() for w in msg.split() if len(w) > 3)), None)
                if not target:
                    return "Which item should I remove? Your cart has: " + ", ".join(li["name"] for li in cart["items"])
                res = self.call_tool(turn, "remove_from_cart", {"sku": target})
                return res.get("message") or f"Removed it. Cart total is now {inr(res['total'])}."
            ref = resolve_reference(msg, recs)
            if ref and re.search(r"\b(add|put)\b", msg):
                res = self.call_tool(turn, "add_to_cart", {"sku": ref, "qty": qty})
                return res.get("message") or f"Added **{self.p.catalog.get(ref)['name']}** ×{qty}. Cart total {inr(res['total'])}."
            res = self.call_tool(turn, "get_cart", {})
            if res.get("error"):
                return res["message"]
            if not res["items"]:
                return "Your cart is empty."
            best = res["price_paths"][0]
            delta = res["total"] - best["total"]
            action = f"Use {best['code']}" if best["code"] else "Remove the voucher"
            tip = (f"{action} to save {inr(delta)} including delivery." if delta > 0 else
                   "You already have the lowest delivered total among the available vouchers.")
            return f"Your cart has {res['item_count']} item(s), total {inr(res['total'])}. {tip}"

        text = self.llm_or_fallback(turn, llm, offline)
        cart = self.p.commerce.cart_view(cid)
        turn.tool_ctx.ui_blocks.append({"type": "cart", "cart": cart})
        if cart.get("negotiation_log") and wants_neg:
            turn.tool_ctx.ui_blocks.append({"type": "negotiation", "log": cart["negotiation_log"],
                                            "savings": cart["discount"], "total": cart["total"]})
        return AgentResult(" ".join(texts + [text]).strip(), ok=bool(cart["items"]))

    def _negotiate_offline(self, turn: Turn) -> str:
        c = turn.customer
        coupon = self.call_tool(turn, "apply_best_coupon", {})
        if coupon.get("error"):
            return coupon["message"]
        cart = coupon
        just = [f"{c.get('loyalty_tier', 'regular').title()} member"]
        if cart["subtotal"] >= 5000:
            just.append(f"basket of {inr(cart['subtotal'])}")
        if any(li["qty"] >= 3 for li in cart["items"]):
            just.append("multi-unit purchase")
        justification = "; ".join(just)
        ask = 10.0
        result = {}
        for _ in range(3):
            result = self.call_tool(turn, "negotiate_price", {"requested_pct": ask, "justification": justification})
            if result.get("error") or result.get("status") in {"accepted", "final_offer", "declined", "closed"}:
                break
            offer = float(result.get("offer_pct") or 0)
            ask = round((offer + ask) / 2, 1) if offer < ask - 1 else offer
            turn.tracer.event("negotiation", "cart", "Shopper agent counter", f"Asking {ask}%")
        if result.get("error"):
            return result["message"]
        final = self.p.commerce.cart_view(turn.customer_id)
        coupon_txt = f"applied coupon {final['coupon']['code']} (-{inr(final['coupon']['saving'])})" if final.get("coupon") else "no coupon applied"
        neg_amt = final["negotiated"]["amount"] if final.get("negotiated") else 0
        return (f"I {coupon_txt} and negotiated with the merchant agent: "
                f"{'an extra ' + inr(neg_amt) + ' off' if neg_amt else 'no further discount was possible'}. "
                f"New total: **{inr(final['total'])}** (you save {inr(final['discount'])}).")

    def summarize(self, turn: Turn, log: list[dict]) -> str:
        cart = self.p.commerce.cart_view(turn.customer_id)
        return f"Your cart now has {cart['item_count']} item(s), total {inr(cart['total'])} (savings {inr(cart['discount'])})."


# ============================================================= Checkout
def _cross_sell_text(res: dict) -> str:
    if res.get("error"):
        return res.get("message") or "Recommendations are not available right now."
    if not res["basket"]:
        return ("Your cart is empty, so here are picks from your order history. Add something and ask again - I'll "
                "suggest what goes with it.")
    names = ", ".join(b["name"] for b in res["basket"][:3])
    lines = [f"Here's what goes with **{names}**. Six models voted (bought-together rules, what-shoppers-buy-next, "
             f"taste factors, spec similarity, price fit) and a learned ranker picked one per kind:"]
    for i, it in enumerate(res["items"][:4], 1):
        lines.append(f"{i}. **{it['name']}** ({it['sku']}) {inr(it['price'])} - {it['why']}")
    for e in res["essentials"][:1]:
        lines.append(f"Don't forget: **{e['name']}** - {e['reason'].lower()}.")
    if res["bundle"]:
        lines.append(f"Add the bundle for {inr(res['bundle']['add_total'])} more, or say *add the first one*.")
    return "\n".join(lines)


def _memory_step(agent, turn, step):
    mode = step["memory"]
    if mode == "list":
        items = agent.p.memory.items(turn.customer_id)
        turn.tool_ctx.ui_blocks.append({"type": "memory", "memory": items})
        if not items:
            return AgentResult("I don't have any saved preferences yet. Tell me things like *\"always show critical "
                               "reviews first\"*, *\"never show me boAt\"* or *\"my shoe size is 9\"* and I'll keep using them.")
        return AgentResult("Here's what I remember about you (you can delete any of it on your Account page or say *forget ...*):\n"
                           + "\n".join(f"- {m['text']}" for m in items))
    if mode == "forget":
        res = agent.call_tool(turn, "forget_preference", {"what": step.get("what", "")})
        if res.get("error"):
            return AgentResult(res["message"], ok=False)
        if not res["forgotten"]:
            return AgentResult("I couldn't find that in what I remember. Say *what do you remember about me* to see the list.")
        return AgentResult("Done - I've forgotten: " + "; ".join(res["forgotten"]) + ".")
    res = agent.call_tool(turn, "remember_preference", {"statement": turn.user_message})
    if res.get("error"):
        return AgentResult(res["message"], ok=False)
    swap = f" (replaces *{res['replaced']}*)" if res.get("replaced") else ""
    effect = res["effect"][:1].upper() + res["effect"][1:]
    return AgentResult(f"🧠 Got it - I'll remember: **{res['saved']}**{swap}. {effect}.")


def _budget_step(agent, turn, amount):
    res = agent.call_tool(turn, "set_budget", {"amount": amount})
    if res.get("error"):
        return AgentResult(res["message"], ok=False)
    b = res.get("budget")
    if not b:
        return AgentResult("Budget removed - your cart has no spending cap now.")
    if not b["over"]:
        return AgentResult(f"💰 Budget set: **{inr(b['cap'])}** for the whole cart. You're at {inr(b['used'])}, "
                           f"so {inr(b['left'])} is left. I'll warn you and suggest swaps if anything pushes you over.")
    sw = res.get("swaps") or {}
    lines = [f"💰 Budget set: **{inr(b['cap'])}** - your cart is **{inr(b['over'])} over**."]
    if sw.get("plan"):
        lines.append(("Smallest change that fits" if len(sw["plan"]) == 1 else "No single swap is enough - best affordable picks")
                     + " (same kind, in stock, at most 0.3★ lower):")
        for o in sw["plan"]:
            lines.append(f"- Swap **{o['from']['name']}** → **{o['to']['name']}** ({o['to']['rating']}★), saves {inr(o['saving'])}")
        lines.append("That gets you under budget." if sw.get("fits") else "That helps, but you'd still be over - consider removing an item.")
        lines.append("Tap **Swap** on the card, or say *do the swaps*.")
        turn.session["budget_swaps"] = sw["plan"]
    else:
        lines.append("I couldn't find cheaper same-kind items with similar ratings - removing an item is the way under.")
    return AgentResult("\n".join(lines))


def _cross_sell(agent, turn):
    res = agent.call_tool(turn, "recommend_for_cart", {})
    if not res.get("error"):
        turn.session["last_recommendations"] = [{"sku": i["sku"], "name": i["name"], "price": i["price"]} for i in res["items"][:4]]
    return AgentResult(_cross_sell_text(res), ok=not res.get("error"))


class CheckoutAgent(BaseAgent):
    name = "checkout"

    def handle(self, turn: Turn, step: dict) -> AgentResult:
        cid = turn.customer_id
        only = step.get("sku")
        if only == "$top":
            recs = turn.session.get("last_recommendations") or []
            only = recs[0]["sku"] if recs else None
        skus = [only] if only and self.p.catalog.get(only) else None
        cart = self.p.commerce.cart_view(cid, skus)
        if not cart["items"]:
            return AgentResult("Your cart is empty, so there is nothing to check out yet.", ok=False)
        msg = normalise(turn.user_message)

        def llm() -> str:
            user = (f"Shopper message: {turn.llm_message}\nOrchestrator task: {step['task']}\n"
                    f"Cart: {cart['item_count']} item(s), total {inr(cart['total'])}.\n{self.state_text(turn)}")
            if skus:
                user += f"\nBUY NOW: check out only SKU {skus[0]} (pass skus=[\"{skus[0]}\"] to create_checkout)."
            return self.run_llm_loop(turn, prompts.CHECKOUT, user)

        def offline() -> str:
            args = {"skus": skus} if skus else {}
            if re.search(r"\b(express|urgent|asap|fast(?:er)? delivery)\b", msg):
                args["speed"] = "express"
            if "office" in msg:
                addrs = self.call_tool(turn, "list_addresses", {}).get("addresses", [])
                office = next((a for a in addrs if a["label"].lower() == "office"), None)
                if office:
                    args["address_id"] = office["id"]
            pms = None
            if re.search(r"\b(cod|cash on delivery|pay(?:ment)? on delivery|pay at (?:the )?door|cash)\b", msg):
                args["payment_method_id"] = "pm_cod"
            for word, kind in (("upi", "upi"), ("card", "card"), ("mastercard", "card"), ("visa", "card")):
                if args.get("payment_method_id"):
                    break
                if re.search(rf"\b{word}\b", msg):
                    pms = pms or self.call_tool(turn, "list_payment_methods", {}).get("payment_methods", [])
                    match = next((p for p in pms if p["type"] == kind and (word in p["label"].lower() or word in ("upi", "card"))), None)
                    if match:
                        args["payment_method_id"] = match["id"]
                        break
            res = self.call_tool(turn, "create_checkout", args)
            if res.get("error") == "cod_unavailable":
                note = res["message"]
                args.pop("payment_method_id", None)
                res = self.call_tool(turn, "create_checkout", args)
                return note + " I've prepared it with your default payment method instead. " + self._after_checkout(turn, res)
            return self._after_checkout(turn, res)

        log_len = len(turn.tool_log)
        if step.get("fast"):
            text = offline()                  # explicit "buy SKU" / "checkout my cart": nothing for the LLM to decide
        else:
            text = self.llm_or_fallback(turn, llm, offline)
            made = any(x["tool"] == "create_checkout" for x in turn.tool_log[log_len:])
            if not made and not turn.tool_ctx.pending_approval:
                turn.tracer.event("fallback", "checkout", "LLM did not prepare a checkout - deterministic path")
                turn.fallbacks.append({"agent": "checkout", "reason": "no create_checkout call"})
                text = offline()
        if not turn.tool_ctx.pending_approval:
            last = next((t["result"] for t in reversed(turn.tool_log) if t["tool"] == "create_checkout"), None)
            if last and not last.get("error") and last.get("status") == "awaiting_approval":
                self.call_tool(turn, "request_user_approval", {"checkout_id": last["checkout_id"]})
        return AgentResult(text, ok=bool(turn.tool_ctx.pending_approval))

    def _after_checkout(self, turn: Turn, res: dict) -> str:
        if res.get("error"):
            return res["message"]
        pol = res["policy"]
        if pol["blocked"]:
            reasons = [t["message"] for t in pol["trace"] if t["outcome"] in {"DENY", "ESCALATE", "REQUIRE_KYC"}]
            tip = (" A reviewer has been notified to verify your identity." if pol["decision"] == "REQUIRE_KYC"
                   else " You can lower the cart value or change your limits under My Guardrails.")
            return "I can't proceed with this purchase: " + " ".join(reasons) + tip
        ap = self.call_tool(turn, "request_user_approval", {"checkout_id": res["checkout_id"]})
        if ap.get("error"):
            return ap["message"]
        otp = " Enter the one-time passcode sent to your phone." if "otp" in pol["requirements"] else ""
        pay = ("paying on delivery (cash or UPI)" if res["payment_method"]["type"] == "cod"
               else f"paying with {res['payment_method']['label']}")
        voucher = (f" I applied voucher **{res['coupon_code']}** (−{inr(res['totals']['coupon'])})."
                   if res.get("coupon_code") and res["totals"].get("coupon") else "")
        return (f"Your order is ready for approval: {len(res['items'])} item(s), total **{inr(res['total'])}**, delivery to "
                f"{res['shipping']['label']} ({res['shipping']['city']}) by {fmt_date(res['shipping']['eta'])}, {pay}.{voucher} "
                f"Please review and approve on the card - you can also change the voucher, negotiate or pay on delivery "
                f"there.{otp}")

    def summarize(self, turn: Turn, log: list[dict]) -> str:
        last = next((t["result"] for t in reversed(log) if t["tool"] == "create_checkout"), None)
        if last:
            if not last.get("error") and not last["policy"]["blocked"] and not turn.tool_ctx.pending_approval:
                self.call_tool(turn, "request_user_approval", {"checkout_id": last["checkout_id"]})
            return self._after_checkout_text(last)
        return super().summarize(turn, log)

    def _after_checkout_text(self, res: dict) -> str:
        if res.get("error"):
            return res["message"]
        if res["policy"]["blocked"]:
            return "This purchase is blocked by policy: " + " ".join(
                t["message"] for t in res["policy"]["trace"] if t["outcome"] in {"DENY", "ESCALATE", "REQUIRE_KYC"})
        return f"Checkout ready: total {inr(res['total'])}. Please review and approve on the card."


# ======================================================== Post-purchase
class PostPurchaseAgent(BaseAgent):
    name = "post_purchase"

    def handle(self, turn: Turn, step: dict) -> AgentResult:
        def llm() -> str:
            system = prompts.POST_PURCHASE.format(today=self.p.clock.today().isoformat())
            return self.run_llm_loop(turn, system, f"Shopper message: {turn.llm_message}\nOrchestrator task: {step['task']}\n"
                                                   f"{self.state_text(turn)}")

        text = self.llm_or_fallback(turn, llm, lambda: self._offline(turn))
        self._blocks(turn)
        return AgentResult(text)

    # -------------------------------------------------------------- helpers
    def _order_candidates(self, cid: str) -> list[dict]:
        out = []
        for o in sorted(self.p.store.list("orders", owner=cid), key=lambda o: o["placed_at"], reverse=True):
            for i in o["items"]:
                out.append({"key": o["id"], "name": i["name"], "subcategory": i["subcategory"], "sku": i["sku"],
                            "placed_at": o["placed_at"]})
        return out

    def _resolve_order(self, turn: Turn, pp: dict, prefer: str | None = None) -> tuple[str | None, str | None]:
        if pp.get("order_id"):
            return pp["order_id"], None
        cands = self._order_candidates(turn.customer_id)
        matches = match_items(turn.user_message, cands)
        if matches:
            if prefer == "delayed":
                for mt in matches:
                    if self.p.store.get("orders", mt["key"]).get("exception"):
                        return mt["key"], mt["sku"]
            best = max(matches, key=lambda m: m["placed_at"])
            return best["key"], best["sku"]
        orders = self.p.commerce.list_orders(turn.customer_id, "delayed" if prefer == "delayed" else None, 20)
        if prefer == "active":
            orders = [o for o in orders if o["status"] not in {"delivered", "cancelled", "refunded"}] or orders
        return (orders[0]["order_id"], None) if orders else (None, None)

    def _resolve_sub(self, turn: Turn, pp: dict) -> dict | None:
        subs = self.p.commerce.list_subscriptions(turn.customer_id)
        if pp.get("subscription_id"):
            return next((s for s in subs if s["id"] == pp["subscription_id"]), None)
        cands = [{"key": s["id"], "name": s["name"], "subcategory": self.p.catalog.get(s["sku"])["subcategory"], "sub": s}
                 for s in subs if s["status"] != "cancelled"]
        matches = match_items(turn.user_message, cands)
        if matches:
            return matches[0]["sub"]
        return cands[0]["sub"] if len(cands) == 1 else None

    @staticmethod
    def _status_sentence(v: dict) -> str:
        items = ", ".join(i.split(" ", 1)[1] if " " in i else i for i in v["items"])
        s = f"Order **{v['order_id']}** ({items}) is **{v['status_label'].lower()}**"
        if v["status"] == "delivered":
            s += f" - delivered on {fmt_date(v.get('delivered_on'))}."
        elif v.get("delayed"):
            s += (f". It's delayed: {v['delay_reason']}. New ETA **{fmt_date(v['eta'])}** "
                  f"(originally {fmt_date(v.get('original_eta'))}).")
        elif v["status"] in {"cancelled", "refunded"}:
            s += "."
        else:
            s += f"; expected **{fmt_date(v['eta'])}**."
        return s

    def _offline(self, turn: Turn) -> str:
        pp = parse_post_purchase(turn.user_message)
        intent = pp["intent"]
        call = lambda tool, args: self.call_tool(turn, tool, args)  # noqa: E731
        turn.tracer.event("plan", "post_purchase", f"Intent: {intent}", {k: v for k, v in pp.items() if v and k != "reason"})

        if intent in {"track", "delay_reason", "tracking_number"}:
            oid, _ = self._resolve_order(turn, pp, "delayed" if intent == "delay_reason" else "active")
            if not oid:
                return "I couldn't find any orders on your account."
            v = call("track_order", {"order_id": oid})
            if v.get("error"):
                return v["message"]
            if intent == "tracking_number":
                return f"Order **{oid}** ships with {v['carrier']}, tracking number **{v['tracking_number']}** ({v['status_label']})."
            if intent == "delay_reason" and not v.get("delayed"):
                return f"Order **{oid}** isn't delayed. " + self._status_sentence(v)
            return self._status_sentence(v) + f" Carrier: {v['carrier']} ({v['tracking_number']})."
        if intent == "delayed_list":
            res = call("list_orders", {"status": "delayed"})
            if not res["orders"]:
                return "None of your orders are delayed right now."
            return "Delayed orders:\n" + "\n".join(f"- {self._status_sentence(o)}" for o in res["orders"])
        if intent == "list_orders":
            res = call("list_orders", {"limit": 6})
            return "Your recent orders:\n" + "\n".join(
                f"- **{o['order_id']}** · {o['status_label']} · {inr(o['total'])} · {', '.join(o['items'])}" for o in res["orders"])
        if intent == "cancel":
            oid, _ = self._resolve_order(turn, pp, "active")
            res = call("cancel_order", {"order_id": oid, "reason": "Requested by shopper via CartPilot"})
            if res.get("error"):
                return res["message"]
            if res.get("pay_on_delivery"):
                return f"Order **{oid}** is cancelled. Nothing was charged - it was a Pay on Delivery order."
            return f"Order **{oid}** is cancelled. A refund of {inr(res['total'])} has been initiated to {res['payment']}."
        if intent == "return":
            oid, sku = self._resolve_order(turn, pp)
            res = call("request_return", {"order_id": oid, "reason": pp["reason"], **({"sku": sku} if sku else {})})
            if res.get("error"):
                return res["message"]
            if res["return_status"] == "pending_review":
                return (f"Return **{res['rma']}** for order {oid} is logged. The refund of {inr(res['refund_amount'])} is above the "
                        f"automatic limit, so a human reviewer will approve it shortly - I'll notify you.")
            return (f"Return **{res['rma']}** approved for order {oid}. Pickup is tomorrow and {inr(res['refund_amount'])} "
                    f"will be refunded two days after pickup.")
        if intent == "refund_status":
            oid, _ = self._resolve_order(turn, pp)
            v = call("get_order", {"order_id": oid})
            if v.get("error"):
                return v["message"]
            r = v.get("return")
            if not r:
                return f"There is no return or refund on order **{oid}** ({v['status_label']})."
            return f"Refund for order **{oid}**: {inr(r['refund_amount'])}, status **{r['refund_status']}** (return {r['status']})."
        if intent == "support":
            oid, _ = self._resolve_order(turn, pp)
            res = call("create_support_ticket", {"order_id": oid, "issue": turn.user_message[:300],
                                                 "category": pp["category"] or "other"})
            if res.get("error"):
                return res["message"]
            return f"I'm sorry about that. Ticket **{res['id']}** is open for order {oid}. {res['resolution']}"
        if intent in {"sub_next", "sub_update", "sub_list"}:
            if intent == "sub_list":
                subs = call("list_subscriptions", {})["subscriptions"]
                if not subs:
                    return "You have no subscriptions yet. Say e.g. 'refill my coffee every month'."
                return "Your subscriptions:\n" + "\n".join(
                    f"- **{s['name']}** ×{s['qty']} every {s['interval_days']} days · next {fmt_date(s['next_date'])} · {s['status']}"
                    for s in subs)
            sub = self._resolve_sub(turn, pp)
            if not sub:
                return "Which subscription do you mean? Say 'list my subscriptions' to see them."
            if intent == "sub_next":
                return (f"Your next **{sub['name']}** delivery is scheduled for **{fmt_date(sub['next_date'])}** "
                        f"(every {sub['interval_days']} days, {sub['status']}).")
            args = {"subscription_id": sub["id"], "action": pp["value"]}
            if pp["value"] == "change_interval":
                args["value"] = pp["interval"]
            res = call("update_subscription", args)
            if res.get("error"):
                return res["message"]
            verb = {"skip": "skipped the next delivery", "pause": "paused it", "resume": "resumed it", "cancel": "cancelled it",
                    "change_interval": f"changed it to every {res['interval_days']} days"}[pp["value"]]
            return f"Done - for **{res['name']}** I {verb}. Next delivery: **{fmt_date(res['next_date'])}** (status {res['status']})."
        if intent == "sub_create":
            matches = match_items(turn.user_message, self._order_candidates(turn.customer_id))
            sku = matches[0]["sku"] if matches else None
            if not sku:
                parsed = parse_shopping_intent(turn.user_message, turn.customer, self.p.clock.today())
                res = call("search_catalog", constraints_to_args(parsed["query"], parsed["constraints"]) | {"sort": "rating"})
                sku = res["results"][0]["sku"] if res.get("results") else None
            if not sku:
                return "Which product should I set up a refill for?"
            res = call("create_subscription", {"sku": sku, "qty": 1, "interval_days": pp.get("interval") or 30})
            if res.get("error"):
                return res["message"]
            s = res["subscription"]
            return (f"I've prepared a standing order for **{s['name']}** every {s['interval_days']} days (first on "
                    f"{fmt_date(s['next_date'])}), capped at {inr(s['max_amount'])} per delivery. Please authorise it on the card - "
                    f"this signs an open mandate so I can reorder within those limits without asking each time.")
        if intent == "runout":
            items = call("predict_runout", {})["items"]
            if not items:
                return "I don't see any consumables in your order history yet."
            low = [i for i in items if i["running_low"]]
            lines = [f"- **{i['name']}**: est. run-out {fmt_date(i['estimated_runout'])} ({i['days_left']} days)"
                     + (f" · next delivery {fmt_date(i['next_delivery'])}" if i["covered_by_subscription"] else " · no subscription")
                     for i in items[:5]]
            head = (f"You're running low on {', '.join(i['name'] for i in low)}." if low
                    else "Nothing urgent - your subscriptions cover what's running out.")
            return head + "\n" + "\n".join(lines)
        if intent == "spend":
            res = call("spending_summary", {"days": pp.get("days") or 30})
            cats = ", ".join(f"{k.replace('_', ' ')} {inr(v)}" for k, v in sorted(res["by_category"].items(), key=lambda x: -x[1]))
            return (f"In the last {res['days']} days you placed {res['orders']} order(s) totalling **{inr(res['total_spent'])}**"
                    f" (refunds {inr(res['refunds'])}, net {inr(res['net_spent'])}). By category: {cats or '-'}.")
        if intent == "reorder":
            oid, sku = self._resolve_order(turn, pp)
            res = call("reorder_items", {"sku": sku} if sku else {"order_id": oid})
            if res.get("error"):
                return res["message"]
            return f"Added {', '.join(res['added'])} back to your cart (total {inr(res['cart']['total'])})."
        return "I can help with tracking, returns, refunds, cancellations, subscriptions and spending."

    def _blocks(self, turn: Turn) -> None:
        shown = set()
        for t in turn.tool_log:
            if t["agent"] != self.name or t["result"].get("error"):
                continue
            r = t["result"]
            if t["tool"] in {"track_order", "get_order", "cancel_order"} and r["order_id"] not in shown:
                shown.add(r["order_id"])
                turn.tool_ctx.ui_blocks.append({"type": "order", "order": r})
            elif t["tool"] == "list_orders" and r["orders"]:
                turn.tool_ctx.ui_blocks.append({"type": "orders", "orders": r["orders"]})
            elif t["tool"] in {"list_subscriptions"}:
                turn.tool_ctx.ui_blocks.append({"type": "subscriptions", "subscriptions": r["subscriptions"]})
            elif t["tool"] == "predict_runout":
                turn.tool_ctx.ui_blocks.append({"type": "runout", "items": r["items"]})
            elif t["tool"] == "create_support_ticket":
                turn.tool_ctx.ui_blocks.append({"type": "ticket", "ticket": r})
            elif t["tool"] == "request_return":
                turn.tool_ctx.ui_blocks.append({"type": "return", "return": r})
            elif t["tool"] == "reorder_items":
                turn.tool_ctx.ui_blocks.append({"type": "cart", "cart": r["cart"]})

    def summarize(self, turn: Turn, log: list[dict]) -> str:
        for t in reversed(log):
            r = t["result"]
            if r.get("error"):
                return r["message"]
            if t["tool"] in {"track_order", "get_order"}:
                return self._status_sentence(r)
            if t["tool"] == "request_return":
                return f"Return {r['rma']} for {r['order_id']}: {r['return_status']} (refund {inr(r['refund_amount'])})."
        return super().summarize(turn, log)
