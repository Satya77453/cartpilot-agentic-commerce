"""Seller inventory (restock, price, AI plan) and plan-first live mode."""
import os
import tempfile
import time
import unittest
from pathlib import Path

from cartpilot.config import Settings
from cartpilot.data.catalog_spec import activate
from cartpilot.inventory import Inventory, InventoryError
from cartpilot.live_plan import propose
from cartpilot.platform import Platform


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "t.db"), catalog="showcase", llm_provider="offline",
                                   amazon_catalog_path=str(Path(self.tmp.name) / "none.json")))
        self.inv = Inventory(self.p)
        self.sku = sorted(s for s, x in self.p.catalog.products.items() if x["subcategory"] == "smartwatch")[0]

    def tearDown(self):
        self.p.close()
        activate("benchmark")

    def test_restock_is_live_persisted_and_audited(self):
        before = self.inv.list(q=self.sku)["rows"][0]["units"]
        fp = self.p.sync_state("cust_arjun")["parts"]["catalog"]
        row = self.inv.adjust(self.sku, "BLR", 25, "ops_admin")
        self.assertEqual(row["units"], before + 25)
        self.assertEqual(self.p.store.get("products", self.sku)["stock"]["BLR"], row["stock"]["BLR"])
        self.assertNotEqual(self.p.sync_state("cust_arjun")["parts"]["catalog"], fp)
        with self.assertRaises(InventoryError):
            self.inv.adjust(self.sku, "BLR", -10**6, "ops_admin")

    def test_price_edit_moves_floor(self):
        row = self.inv.price(self.sku, 999, 1999, "ops_admin")
        self.assertEqual(row["price"], 999)
        self.assertLessEqual(self.p.catalog.get(self.sku)["floor_price"], 999)

    def test_plan_fixes_out_of_stock_quickly(self):
        self.inv.adjust(self.sku, "BLR", 0, "ops_admin", "set")
        for w in ("MAA", "HYD", "BOM", "DEL"):
            self.inv.adjust(self.sku, w, 0, "ops_admin", "set")
        plan = self.inv.plan()
        self.assertTrue(any(x["sku"] == self.sku for x in plan))
        t0 = time.time()
        self.inv.apply_plan(plan, "ops_admin")
        self.assertLess(time.time() - t0, 3)
        self.assertEqual(self.inv.list(status="out")["kpi"]["out"], 0)

    def test_live_plan_has_approval_gate(self):
        plan = propose(self.p, "cust_arjun", "Buy a budget friendly smartwatch with AMOLED under 5000", None)
        kinds = [s["kind"] for s in plan["steps"]]
        self.assertTrue(plan["writes"])
        self.assertEqual(kinds[-1], "gate")
        self.assertTrue(any("cheapest first" in s["text"] for s in plan["steps"]))
        self.assertFalse(propose(self.p, "cust_arjun", "show me running shoes", None)["writes"])


if __name__ == "__main__":
    unittest.main()
