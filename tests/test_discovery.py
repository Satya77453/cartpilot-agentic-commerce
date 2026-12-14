import unittest
from cartpilot.config import Settings
from cartpilot.platform import Platform
from cartpilot.data.catalog_spec import activate
from cartpilot.commerce.discovery import recommend


class ShoppingDiscovery(unittest.TestCase):
    cid = "cust_priya"

    @classmethod
    def setUpClass(cls):
        cls.p = Platform(Settings(db_path=":memory:", catalog="showcase", amazon_catalog_path="missing-fixture.json"))

    @classmethod
    def tearDownClass(cls):
        cls.p.close()
        activate("benchmark")

    def test_inventory(self):
        products = list(self.p.catalog.products.values())
        self.assertEqual(len(products),1969)
        self.assertEqual(len({p["name"] for p in products if p.get("source")=="showcase"}),1792)
        self.assertTrue(all(p["price"]>0 and p["price"]<=p["mrp"] for p in products))

    def test_filters(self):
        for key in ["budget","rated"]:
            items=recommend(self.p,self.cid,[],[],key)["items"]
            self.assertEqual(len(items),12)
            self.assertTrue(all((p["price"]<=999 if key=="budget" else p["rating"]>=4.5)
                                and p["in_stock"] and "floor_price" not in p for p in items))

    def test_signals_and_exclusions(self):
        items=recommend(self.p,self.cid,["HDP-806"],["HDP-805"])["items"]
        self.assertEqual(items[0]["subcategory"],"headphones")
        self.assertTrue(all(p["sku"] not in ("HDP-805","HDP-806") for p in items))
        self.assertIn("saved",items[0]["why"])

    def test_shortlist_pricing(self):
        p=self.p
        before=p.commerce.cart_view(self.cid)
        for prompt,sub in [
            ("Wireless earbuds under ₹3,000","earbuds"),
            ("Noise cancelling headphones with 30 hours battery under ₹5,000","headphones"),
            ("Smartwatch with GPS and AMOLED under ₹5,000","smartwatch"),
            ("Waterproof running shoes in UK size 7 under ₹4,000","running_shoes"),
            ("Laptop with 16 GB RAM under ₹60000","laptop"),
            ("5G smartphone under ₹20000","smartphones")]:
            with self.subTest(prompt=prompt):
                turn=p.chat(self.cid,None,prompt)
                items=next(b["items"] for b in turn["blocks"] if b["type"]=="products")
                self.assertGreaterEqual(len(items),2)
                for item in items:
                    self.assertEqual(item["subcategory"],sub)
                    self.assertTrue(all(x["ok"] for x in item["compliance"]))
                    quote=item["estimate"]
                    self.assertEqual(quote["total"],item["price"]-quote["saving"]+quote["shipping"])
        self.assertEqual(p.commerce.cart_view(self.cid),before)

    def test_connector_respected(self):
        turn=self.p.chat(self.cid,None,"Wireless earbuds under ₹3,000",disabled_connectors=["cart"])
        items=next(b["items"] for b in turn["blocks"] if b["type"]=="products")
        self.assertTrue(all("estimate" not in item for item in items))
