"""Live sync fingerprints (the UI polls them every second) and the removed order-velocity guardrail."""
import re
import tempfile
import unittest
from pathlib import Path

from cartpilot.config import Settings
from cartpilot.platform import Platform


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "y.db")), reset=True)

    def tearDown(self):
        self.p.close()
        self.tmp.cleanup()

    def _buy(self, session: str, prompt: str) -> dict:
        r = self.p.chat("cust_arjun", session, prompt)
        ap = next(b for b in r["blocks"] if b["type"] == "approval")
        m = re.search(r"(\d{6})", ap.get("demo_sms") or "")
        res = self.p.approve_checkout("cust_arjun", ap["checkout"]["checkout_id"], m.group(1) if m else None, session)
        self.assertTrue(res["ok"], res)
        return res["order"]

    def test_fingerprints_follow_agent_actions(self):
        a = self.p.sync_state("cust_arjun")
        self.assertEqual(a["rev"], self.p.sync_state("cust_arjun")["rev"])        # idle: nothing changes
        admin = self.p.admin_sync()
        self.assertEqual(admin["rev"], self.p.admin_sync()["rev"])
        sku = next(iter(self.p.catalog.products))
        self.p.commerce.add_to_cart("cust_arjun", sku, 1)
        b = self.p.sync_state("cust_arjun")
        self.assertNotEqual(a["parts"]["cart"], b["parts"]["cart"])
        self.assertEqual(a["parts"]["orders"], b["parts"]["orders"])
        self.assertEqual(b["cart_count"], 1)
        order = self._buy("s1", "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow")
        c = self.p.sync_state("cust_arjun")
        self.assertNotEqual(b["parts"]["orders"], c["parts"]["orders"])
        self.p.chat("cust_arjun", "s1", f"cancel {order['order_id']}")          # the agent cancels in chat ...
        d = self.p.sync_state("cust_arjun")
        self.assertNotEqual(c["parts"]["orders"], d["parts"]["orders"])           # ... and the orders page sees it
        status = {o["order_id"]: o["status"] for o in self.p.commerce.list_orders("cust_arjun", limit=50)}
        self.assertIn(status[order["order_id"]], {"cancelled", "refunded"})
        self.assertNotEqual(admin["parts"]["orders"], self.p.admin_sync()["parts"]["orders"])

    def test_no_order_velocity_limit(self):
        for i in range(6):   # more orders in an hour than the old fraud-velocity rule allowed (5)
            self._buy(f"v{i}", "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow")
        rules = {t["rule"] for o in self.p.store.list("checkouts") for t in (o.get("policy") or {}).get("trace", [])}
        self.assertFalse(any(r.startswith("velocity") for r in rules))


if __name__ == "__main__":
    unittest.main()
