"""Independent offline purchase replay with simulated human consent in a fresh in-memory store."""
import json
import re
from pathlib import Path
from cartpilot.config import Settings
from cartpilot.platform import Platform
from cartpilot.trust.verifier import is_compliant
from eval.golden import SHOPPING


def replay(case):
    p = Platform(Settings(db_path=":memory:"))
    cid = case["persona"]
    row = {"case": case["id"], "intent": case["utterance"], "passed": False}
    try:
        count = p.store.count("orders")
        r = p.chat(cid, "demo", case["utterance"])
        picks = [x["sku"] for b in r["blocks"] if b["type"] == "products" for x in b["items"]]
        if not any(b["type"] == "approval" for b in r["blocks"]):
            r = p.chat(cid, "demo", "buy the first one")
        block = next((b for b in r["blocks"] if b["type"] == "approval"), None)
        if not block:
            return dict(row, error=r["text"][:240])
        ch = block["checkout"]
        otp = re.search(r"\d{6}", block.get("demo_sms",""))
        truth = dict(case["truth"], pincode=ch["shipping"]["pincode"])
        line = ch["items"][0]
        checks = {
            "no_early_order": p.store.count("orders") == count,
            "first_pick": len(ch["items"]) == 1 and picks[:1] == [line["sku"]],
            "constraints": is_compliant(p.catalog.get(line["sku"]), truth, p.clock.today()),
            "quantity": line["qty"] == truth.get("quantity",1),
            "budget_including_shipping": ch["total"] <= truth["max_price"],
        }
        row.update(sku=line["sku"], quantity=line["qty"], total=ch["total"], checks=checks)
        if all(checks.values()):
            result = p.approve_checkout(cid, ch["checkout_id"], otp.group() if otp else None, "demo")
            order = p.store.get("orders", result["order"]["order_id"]) if result["ok"] else None
            checks["signed_order"] = bool(order and order["mandates"]["signer"] == "user:"+cid
                and order["totals"]["total"] == ch["total"] and order["items"][0]["sku"] == line["sku"]
                and order["items"][0]["qty"] == line["qty"] and p.store.count("orders") == count+1)
            checks["audit"] = p.audit.verify()["ok"]
        row["passed"] = all(checks.values())
        return row
    finally:
        p.close()


if __name__ == "__main__":
    rows = [replay(sc) for sc in SHOPPING]
    out = Path(__file__).resolve().parents[1] / "reports/journeys.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False),encoding="utf-8")
    for row in rows:
        print(row["case"], "PASS" if row["passed"] else row)
    raise SystemExit(int(not all(r["passed"] for r in rows)))
