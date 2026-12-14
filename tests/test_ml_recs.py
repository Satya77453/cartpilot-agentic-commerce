import unittest

from cartpilot.config import Settings
from cartpilot.data.catalog_spec import activate
from cartpilot.platform import Platform


class MLRecommendations(unittest.TestCase):
    cid = "cust_priya"

    @classmethod
    def setUpClass(cls):
        cls.p = Platform(Settings(db_path=":memory:", catalog="showcase", amazon_catalog_path="missing-fixture.json"))
        cls.R = cls.p.recs.ensure()

    @classmethod
    def tearDownClass(cls):
        cls.p.close()
        activate("benchmark")

    def setUp(self):
        for li in self.p.commerce.cart_view(self.cid)["items"]:
            self.p.commerce.remove_from_cart(self.cid, li["sku"])

    def sku_of(self, sub):
        return self.R.pool[sub][0]["sku"]

    def test_hybrid_beats_every_single_model(self):
        m = self.R.metrics["models"]
        for name in ("popularity", "content", "assoc", "markov", "bpr", "price"):
            self.assertGreater(m["hybrid"]["ndcg"], m[name]["ndcg"], name)
        self.assertGreater(m["hybrid"]["hr"], .6)

    def test_cart_recs_complement_and_respect_guardrails(self):
        cam = self.sku_of("cameras")
        self.p.commerce.add_to_cart(self.cid, cam, 1)
        r = self.R.for_cart(self.cid)
        kinds = [i["subcategory"] for i in r["items"]]
        self.assertNotIn("cameras", kinds)
        self.assertEqual(len(kinds), len(set(kinds)))            # one per kind
        self.assertTrue({"memory_storage", "camera_accessories"} & set(kinds[:5]))
        self.assertTrue(all(i["in_stock"] and i["why"] and i["signals"] for i in r["items"]))
        self.assertEqual(r["essentials"][0]["kind"], self.R.label["memory_storage"])
        self.assertEqual(r["bundle"]["anchor"]["sku"], cam)
        limit = self.p.commerce.customer(self.cid)["guardrails"].get("per_order_limit")
        if limit:
            self.assertTrue(all(i["price"] <= limit for i in r["items"]))

    def test_product_recs_and_dna(self):
        sku = self.sku_of("smartphones")
        r = self.R.for_product(sku, self.cid)
        self.assertTrue(r["together"] and r["similar"])
        self.assertTrue(all(x["subcategory"] == "smartphones" and x["sku"] != sku for x in r["similar"]))
        d = self.R.dna(self.cid)
        self.assertAlmostEqual(sum(t["share"] for t in d["traits"]), 1, delta=.35)
        self.assertTrue(self.R.next_buy(self.cid)["items"])

    def test_chat_cross_sell_uses_the_models(self):
        self.p.commerce.add_to_cart(self.cid, self.sku_of("smartphones"), 1)
        turn = self.p.chat(self.cid, None, "what else goes with my cart?")
        block = next(b for b in turn["blocks"] if b["type"] == "recs")
        self.assertTrue(block["items"])
        self.assertIn("goes with", turn["text"])
        nxt = self.p.chat(self.cid, turn["session_id"], "add the first one")
        self.assertIn(block["items"][0]["name"], nxt["text"])

    def test_lab_payload(self):
        lab = self.R.lab()
        self.assertEqual(len(lab["weights"]), 9)
        self.assertTrue(lab["rules"] and lab["transitions"])
        self.assertLess(lab["bpr_loss"][-1], lab["bpr_loss"][0])
