"""Checkout regressions for delivery, stale offers, concurrency and shopper separation."""
from concurrent.futures import ThreadPoolExecutor
import unittest

from cartpilot.commerce.service import CommerceError
from cartpilot.config import Settings
from cartpilot.platform import Platform


class CheckoutIntegrity(unittest.TestCase):
    cid = "cust_priya"
    sku = "SHO-101"

    def setUp(self):
        self.p = Platform(Settings(db_path=":memory:"))
        self.addCleanup(self.p.close)
        self.c = self.p.commerce
        self.before = self.p.store.count("orders")

    def prepare(self):
        self.c.add_to_cart(self.cid, self.sku)
        return self.c.create_checkout(self.cid)["checkout_id"]

    def stale(self, checkout):
        result = self.p.approve_checkout(self.cid, checkout)
        self.assertEqual(result["code"], "stale_checkout")
        self.assertEqual(self.p.store.count("orders"), self.before)
        self.assertEqual(self.p.store.count("payments"), 0)
        self.assertTrue(self.p.audit.verify()["ok"])

    def test_quantity_and_single_warehouse(self):
        self.c.add_to_cart(self.cid, self.sku)
        for q in (-1, 2.5, True, 21):
            for fn in (self.c.add_to_cart, self.c.update_cart_item):
                with self.assertRaises(CommerceError):
                    fn(self.cid, self.sku, q)
        with self.assertRaises(CommerceError):
            self.c.add_to_cart(self.cid, self.sku, 0)
        self.assertEqual(self.c.cart_view(self.cid)["item_count"], 1)

    def test_quantity_changed_before_consent(self):
        checkout = self.prepare()
        self.c.update_cart_item(self.cid, self.sku, 2)
        self.stale(checkout)
        self.assertEqual(self.c.cart_view(self.cid)["item_count"], 2)

    def test_price_changed(self):
        checkout = self.prepare()
        self.p.catalog.get(self.sku)["price"] += 1
        self.stale(checkout)

    def test_warehouse_sold_out(self):
        checkout = self.prepare()
        self.p.catalog.get(self.sku)["stock"] = {}
        self.stale(checkout)

    def test_budget_tightened(self):
        checkout = self.prepare()
        self.p.update_guardrails(self.cid, {"per_order_limit": 500})
        self.stale(checkout)

    def test_address_edited_in_place(self):
        checkout = self.prepare()
        c = self.c.customer(self.cid)
        self.c.address(c,None)["line1"] = "42 Example Street"
        self.c.save_customer(c)
        self.stale(checkout)

    def test_parallel_approval_and_late_rejection(self):
        checkout = self.prepare()
        with ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda _: self.p.approve_checkout(self.cid, checkout), range(4)))
        self.assertEqual(sum(a["ok"] for a in answers),1)
        self.assertFalse(self.p.reject_checkout(self.cid, checkout)["ok"])
        self.assertEqual(self.p.store.count("orders"), self.before+1)
        self.assertTrue(self.p.audit.verify()["ok"])

    def test_duplicate_open_sheets(self):
        first = self.prepare()
        second = self.c.create_checkout(self.cid)["checkout_id"]
        self.assertTrue(self.p.approve_checkout(self.cid, first)["ok"])
        self.assertFalse(self.p.approve_checkout(self.cid, second)["ok"])
        self.assertEqual(self.p.store.count("orders"), self.before+1)

    def test_no_coupon_beats_shipping_cliff(self):
        product = self.p.catalog.get(self.sku)
        product.update(price=167, category="fashion", attributes={})
        view = self.c.add_to_cart(self.cid, self.sku, 3)
        self.assertEqual(view["price_paths"][0]["total"], 501)
        self.assertEqual(view["price_paths"][1]["total"], 510)
        self.assertIsNone(self.c.apply_best_coupon(self.cid)["coupon"])
        self.assertEqual(self.c.create_checkout(self.cid)["total"],501)

    def test_negotiation_cannot_raise_delivered_price(self):
        self.p.catalog.get(self.sku).update(price=500, floor_price=100)
        self.c.add_to_cart(self.cid, self.sku)
        result = self.c.negotiate_price(self.cid, 2)
        self.assertEqual(result["cart"]["total"],500)
        self.assertIsNone(result["cart"]["negotiated"])

    def test_session_stays_with_shopper(self):
        self.p.chat(self.cid, "same", "show my cart")
        original = self.p.store.get("sessions","same")
        with self.assertRaises(CommerceError):
            self.p.chat("cust_arjun","same","show my cart")
        self.p._append_history("same","cust_arjun","unrelated")
        self.assertEqual(self.p.store.get("sessions","same"),original)


class LocalContinuity(unittest.TestCase):
    def test_catalog_backup_and_key_continuity(self):
        import tempfile
        from pathlib import Path
        from cartpilot.store import Store
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(db_path=str(Path(folder) / "demo.db"))
            p = Platform(settings)
            p.store.kv_set("example", "preserved")
            key = settings.local_signing_seed()
            p.store.kv_set("catalog_fingerprint","previous")
            p.close()
            fresh = Platform(settings)
            self.assertEqual(key, settings.local_signing_seed())
            fresh.close()
            backup = Store(str(next(Path(folder).glob("demo.db.before-*.db"))))
            self.assertEqual(backup.kv_get("example"), "preserved")
            backup.close()
