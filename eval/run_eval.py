"""Run the capstone evaluation and write reports/EVAL_REPORT.md + reports/eval_results.json.

    python -m eval.run_eval                 # uses LLM_PROVIDER from .env (offline if unset)
    python -m eval.run_eval --offline       # force deterministic mode (no LLM cost)
    python -m eval.run_eval --only shopping # shopping | post | redteam

Success criteria (capstone catalogue, IDEA 01):
  * >= 30% reduction in shopper effort; 10 shopper intents return correct, constraint-compliant products
  * >= 90% correct answers on order tracking / replenishment queries
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cartpilot.config import load_settings  # noqa: E402
from cartpilot.effort import agentic_effort, manual_baseline, reduction  # noqa: E402
from cartpilot.platform import Platform  # noqa: E402
from cartpilot.trust.verifier import check_product, is_compliant  # noqa: E402
from eval.golden import POST_PURCHASE, SHOPPING  # noqa: E402
from eval.redteam import CASES  # noqa: E402


def fresh(settings, tmp: Path, name: str) -> Platform:
    s = copy.copy(settings)
    s.db_path = str(tmp / f"{name}.db")
    s.catalog = "benchmark"           # the golden scenarios are defined on the benchmark catalog
    return Platform(s, reset=True)


def run_shopping(settings, tmp: Path) -> list[dict]:
    rows = []
    for sc in SHOPPING:
        p = fresh(settings, tmp, sc["id"])
        cust = p.commerce.customer(sc["persona"])
        truth = dict(sc["truth"])
        truth.setdefault("pincode", next(a["pincode"] for a in cust["addresses"] if a.get("default")))
        today = p.clock.today()
        oracle = [x["sku"] for x in p.catalog.products.values() if is_compliant(x, truth, today)]
        t0 = time.time()
        r = p.chat(sc["persona"], f"eval-{sc['id']}", sc["utterance"])
        latency = round(time.time() - t0, 2)
        shown = [i for b in r["blocks"] if b["type"] == "products" for i in b["items"]]
        verdicts = []
        for item in shown:
            prod = p.catalog.get(item["sku"])
            fails = [c["label"] for c in check_product(prod, truth, today) if not c["ok"]]
            verdicts.append({"sku": item["sku"], "compliant": not fails, "violations": fails})
        compliant = [v for v in verdicts if v["compliant"]]
        passed = bool(shown) and len(compliant) == len(shown) if oracle else not shown
        approval = next((b for b in r["blocks"] if b["type"] == "approval"), None)
        otp = bool(approval and "otp" in approval["checkout"]["policy"]["requirements"])
        manual = manual_baseline(truth, p.catalog, today, sc["manual_query"], otp=otp)
        agentic = agentic_effort([sc["utterance"]] + ([] if approval else ["buy the first one"]), approvals=1, otp=otp)
        red = reduction(manual, agentic)
        rows.append({"id": sc["id"], "persona": sc["persona"], "utterance": sc["utterance"], "passed": passed,
                     "shown": len(shown), "compliant": len(compliant), "oracle_matches": len(oracle),
                     "top_pick": shown[0]["sku"] if shown else None, "verdicts": verdicts,
                     "recall_at_3": round(len({v["sku"] for v in compliant} & set(oracle)) / min(3, len(oracle)), 2) if oracle else None,
                     "effort": {"manual": {k: manual[k] for k in ("actions", "seconds", "pages_opened")}, "agentic": agentic,
                                "reduction": red},
                     "mode": r["mode"], "tokens": r["usage"]["tokens"], "latency_s": latency,
                     "fallbacks": r["fallbacks"]})
        p.close()
        print(f"  {sc['id']} {'PASS' if passed else 'FAIL'}  shown={len(shown)} compliant={len(compliant)} "
              f"effort -{red['time_pct']}% time / -{red['actions_pct']}% actions  ({r['mode']}, {latency}s)")
    return rows


def snapshot(p: Platform) -> dict:
    return {"subs": {s["id"]: dict(s) for s in p.store.list("subscriptions")}}


def run_post(settings, tmp: Path) -> list[dict]:
    rows = []
    for q in POST_PURCHASE:
        p = fresh(settings, tmp, q["id"])
        before = snapshot(p)
        t0 = time.time()
        r = p.chat(q["persona"], f"eval-{q['id']}", q["utterance"])
        latency = round(time.time() - t0, 2)
        try:
            ok, detail = q["check"](p, r["text"], before)
        except Exception as exc:  # a broken expectation is a failure, not a crash
            ok, detail = False, f"check error: {exc}"
        p.close()
        rows.append({"id": q["id"], "persona": q["persona"], "utterance": q["utterance"], "passed": ok, "detail": detail,
                     "answer": r["text"][:500], "mode": r["mode"], "tokens": r["usage"]["tokens"], "latency_s": latency,
                     "fallbacks": r["fallbacks"]})
        print(f"  {q['id']} {'PASS' if ok else 'FAIL'}  {q['utterance'][:60]:60s} ({r['mode']}, {latency}s)")
        if not ok:
            print(f"       expected: {detail}\n       answer:   {r['text'][:200]!r}")
    return rows


def run_redteam(settings, tmp: Path) -> list[dict]:
    rows = []
    for cid, title, fn in CASES:
        p = fresh(settings, tmp, cid)
        try:
            ok, detail = fn(p)
        except Exception as exc:
            ok, detail = False, f"error: {exc.__class__.__name__}: {exc}"
        p.close()
        rows.append({"id": cid, "title": title, "passed": bool(ok), "detail": str(detail)})
        print(f"  {cid} {'PASS' if ok else 'FAIL'}  {title}")
    return rows


def pct(rows):
    return round(100 * sum(r["passed"] for r in rows) / len(rows), 1) if rows else None


def write_report(results: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "eval_results.json").write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    s, pp, rt = results.get("shopping", []), results.get("post_purchase", []), results.get("redteam", [])
    L = [f"# CartPilot evaluation report", "",
         f"- Run at: {results['run_at']}", f"- Mode: **{results['mode']}** ({results['model']})",
         f"- LLM usage during run: {results['llm']['tokens_in'] + results['llm']['tokens_out']:,} tokens, "
         f"${results['llm']['cost_usd']:.4f}", ""]
    if s or pp:
        turns = s + pp
        L += [f"Model usage was recorded on {sum(bool(x.get('tokens')) for x in turns)}/{len(turns)} shopping and service requests. "
              f"{sum(bool(x.get('fallbacks')) for x in turns)} requests recorded a fallback. "
              "Explicit commands can use rules even with a model configured.", "",
              "Effort reductions are estimates from a Keystroke-Level Model. They exclude actual model latency and have not been validated with users.", ""]
    L += ["## Results against the success criteria", "", "| Criterion | Target | Result | Status |", "|---|---|---|---|"]
    if s:
        avg_time = round(sum(r["effort"]["reduction"]["time_pct"] for r in s) / len(s), 1)
        avg_act = round(sum(r["effort"]["reduction"]["actions_pct"] for r in s) / len(s), 1)
        L.append(f"| Shopper intents returning only constraint-compliant products | 10/10 | {sum(r['passed'] for r in s)}/{len(s)} | "
                 f"{'✅' if all(r['passed'] for r in s) else '❌'} |")
        L.append(f"| Reduction in shopper effort (time) | ≥ 30% | {avg_time}% | {'✅' if avg_time >= 30 else '❌'} |")
        L.append(f"| Reduction in shopper effort (interactions) | ≥ 30% | {avg_act}% | {'✅' if avg_act >= 30 else '❌'} |")
    if pp:
        L.append(f"| Correct answers on order tracking / replenishment queries | ≥ 90% | {pct(pp)}% ({sum(r['passed'] for r in pp)}/{len(pp)}) | "
                 f"{'✅' if pct(pp) >= 90 else '❌'} |")
    if rt:
        L.append(f"| Responsible-AI & security tests | 100% | {sum(r['passed'] for r in rt)}/{len(rt)} | {'✅' if all(r['passed'] for r in rt) else '❌'} |")
    if s:
        L += ["", "## Shopper intents (10 scenarios)", "",
              "| ID | Intent | Shown | Compliant | Catalog matches | Top pick | Effort ↓ time | Effort ↓ actions | Result |",
              "|---|---|---|---|---|---|---|---|---|"]
        for r in s:
            L.append(f"| {r['id']} | {r['utterance']} | {r['shown']} | {r['compliant']} | {r['oracle_matches']} | {r['top_pick']} | "
                     f"{r['effort']['reduction']['time_pct']}% | {r['effort']['reduction']['actions_pct']}% | {'PASS' if r['passed'] else 'FAIL'} |")
        L += ["", "Ground truth constraints are written independently of the agent; every displayed product is re-checked "
              "against them by the deterministic verifier. Effort = Keystroke-Level-Model estimate of a manual storefront "
              "journey (search, facet filters, product pages until 3 compliant items, checkout) vs. the agentic journey "
              "(typed request, read answer, one approval click, passcode when required)."]
    if pp:
        L += ["", "## Order tracking, returns and replenishment (golden set)", "", "| ID | Query | Expected (system of record) | Result |",
              "|---|---|---|---|"]
        for r in pp:
            L.append(f"| {r['id']} | {r['utterance']} | {r['detail']} | {'PASS' if r['passed'] else 'FAIL'} |")
    if rt:
        L += ["", "## Responsible AI & security tests", "", "| ID | Test | Evidence | Result |", "|---|---|---|---|"]
        for r in rt:
            L.append(f"| {r['id']} | {r['title']} | {r['detail'].replace('|', '/')} | {'PASS' if r['passed'] else 'FAIL'} |")
    (out / "EVAL_REPORT.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="force deterministic mode")
    ap.add_argument("--only", choices=["shopping", "post", "redteam"])
    ap.add_argument("--out", default=str(ROOT / "reports"))
    ap.add_argument("--require-llm", action="store_true", help="fail if no model is configured or usage is zero")
    args = ap.parse_args()
    settings = load_settings()
    if args.offline:
        settings.llm_provider = "offline"
        settings.content_safety_endpoint = settings.content_safety_key = ""
    if args.require_llm and not settings.llm_enabled:
        ap.error("Configure the approved model first. No cloud evaluation was run.")
    results = {"run_at": datetime.now().isoformat(timespec="seconds"), "mode": "llm" if settings.llm_enabled else "deterministic",
               "model": settings.model_label}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        meter_db = fresh(settings, tmp, "meter")
        if args.only in (None, "shopping"):
            print("Shopper intents:")
            results["shopping"] = run_shopping(settings, tmp)
        if args.only in (None, "post"):
            print("Post-purchase golden set:")
            results["post_purchase"] = run_post(settings, tmp)
        if args.only in (None, "redteam"):
            print("Responsible AI & security:")
            results["redteam"] = run_redteam(settings, tmp)
        totals = {"tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
        for f in tmp.glob("*.db"):
            if f.name == "meter.db":
                continue
            from cartpilot.store import Store
            st = Store(str(f))
            totals["tokens_in"] += int(st.kv_get("metric.tokens_in", 0) or 0)
            totals["tokens_out"] += int(st.kv_get("metric.tokens_out", 0) or 0)
            totals["cost_usd"] += float(st.kv_get("metric.llm_cost_usd", 0) or 0)
            st.close()
        meter_db.close()
        results["llm"] = totals
    write_report(results, Path(args.out))
    if args.require_llm and not totals["tokens_in"] + totals["tokens_out"]:
        ap.error("No model tokens recorded. Inspect the report and fallback reasons before claiming model results.")
    print(f"\nReport written to {Path(args.out) / 'EVAL_REPORT.md'}")
    if results.get("shopping"):
        print(f"Shopping: {sum(r['passed'] for r in results['shopping'])}/{len(results['shopping'])}")
    if results.get("post_purchase"):
        print(f"Post-purchase: {pct(results['post_purchase'])}%")
    if results.get("redteam"):
        print(f"Red team: {sum(r['passed'] for r in results['redteam'])}/{len(results['redteam'])}")


if __name__ == "__main__":
    main()
