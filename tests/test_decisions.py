from unittest import TestCase
from unittest.mock import patch
from cartpilot.config import Settings
from cartpilot.platform import Platform
from cartpilot import amazon


class Decisions(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = Platform(Settings(db_path=":memory:",catalog="showcase"))
        cls.addClassCleanup(cls.p.close)

    def ask(self, msg, **kw):
        return self.p.chat("cust_arjun", self._testMethodName, msg, **kw)

    def test_hard_budget_and_explicit_retry(self):
        for request,cap in [("buy me a best mobile phone under 5000",5000),("Find Tablets under ₹4000",4000)]:
            r = self.ask(request)
            self.assertEqual([b["type"] for b in r["blocks"]], ["budget_gap"])
            b = r["blocks"][0]
            self.assertEqual(b["cap"],cap)
            self.assertGreater(b["floor"],cap)
            self.assertGreater(b["count"],0)
            self.assertEqual(self.p.commerce.cart_view("cust_arjun")["item_count"],0)
            retry = self.ask(f"Under ₹{b['floor']}")
            items = retry["blocks"][0]["items"]
            self.assertTrue(items and all(p["price"] <= b["floor"] and p["subcategory"]==b["sub"] for p in items))

    def test_context(self):
        r = self.ask("Which one is best as per ur suggestion",context={"comparison_skus":["HDP-846","HDP-829"]})
        self.assertEqual(r["blocks"][0]["winner"]["sku"],"HDP-829")
        self.assertGreaterEqual(r["usage"]["tool_calls"],2)
        self.assertEqual(self.ask("What about battery?")["blocks"][0]["winner"]["sku"],"HDP-846")
        self.assertEqual(self.ask("Which one for gym?")["blocks"][0]["winner"]["sku"],"HDP-829")

    def test_legacy_prompt(self):
        r=self.ask("Which one is best as per ur suggestion (comparing HDP-846, HDP-829)")
        self.assertIn("2,670",r["text"])
        self.assertIn("40 vs 58",r["text"])

    def test_no_stale_pick(self):
        self.ask("Compare HDP-846 and HDP-829")
        self.ask("Find tablets under 4000")
        self.assertFalse(any(b["type"] in ("approval","cart") for b in self.ask("buy it")["blocks"]))


class Amazon(TestCase):
    def row(self,price=4200,title="Brand Smartphone",currency="INR",host="www.amazon.in"):
        return dict(asin="B123456789",detailPageURL="https://"+host+"/dp/B123456789",
                    itemInfo=dict(title=dict(displayValue=title)),
                    offersV2=dict(listings=[dict(price=dict(money=dict(amount=price,currency=currency)))]))

    def test_filter(self):
        for row in [self.row(5000.5),self.row(currency="USD"),self.row(host="example.org"),
                    self.row(title="Smartphone charger"),self.row(title="Tablet"),self.row(-1),{},self.row(None)]:
            self.assertFalse(amazon.offers([row],"smartphone",5000))
        self.assertEqual(len(amazon.offers([self.row(),self.row()],"smartphone",5000)),1)

    @patch.dict("os.environ",{},clear=True)
    @patch("cartpilot.amazon.requests.post")
    def test_disconnected(self,post):
        self.assertEqual(amazon.search("tablets",4000)["status"],"unconfigured")
        self.assertEqual(amazon.search("private text",4000)["status"],"invalid")
        post.assert_not_called()

    @patch.dict("os.environ",AMAZON_CLIENT_ID="i",AMAZON_CLIENT_SECRET="s",AMAZON_PARTNER_TAG="t")
    @patch("cartpilot.amazon._expires",0)
    @patch("cartpilot.amazon._token","")
    @patch("cartpilot.amazon._post")
    def test_api_contract(self,post):
        post.side_effect=[{"access_token":"token"},{"searchResult":{"items":[self.row(),self.row(5100)]}},
                          amazon.requests.Timeout()]
        r=amazon.search("smartphones",5000)
        self.assertEqual(r["items"][0]["price"],4200)
        self.assertEqual(post.call_args.args[1]["keywords"],"smartphone")
        self.assertEqual(amazon.search("smartphones",5000)["status"],"unavailable")
        self.assertEqual(post.call_count,3)
