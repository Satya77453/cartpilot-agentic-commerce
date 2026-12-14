"""Compare-page questions keep their context; chips follow the page and the conversation."""
import os
import tempfile
import unittest
from pathlib import Path

from cartpilot.config import Settings
from cartpilot.data.catalog_spec import activate
from cartpilot.platform import Platform


class PageContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "t.db"), catalog="showcase", llm_provider="offline",
                                   amazon_catalog_path=str(Path(self.tmp.name) / "none.json")))
        self.cid = "cust_priya"
        self.skus = sorted(s for s, p in self.p.catalog.products.items() if p["subcategory"] == "sunglasses")[:3]

    def tearDown(self):
        self.p.close()
        activate("benchmark")

    def ctx(self):
        return {"page": {"kind": "compare", "skus": self.skus}, "comparison_skus": self.skus}

    def test_vague_question_on_compare_page_is_answered_about_those_products(self):
        for q in ("I am confused to pick best quality", "which one should I take?", "help me decide"):
            r = self.p.chat(self.cid, None, q, context=self.ctx())
            self.assertIn("My pick", r["text"], q)
            self.assertTrue(any(s in r["text"] for s in self.skus), q)
            self.assertTrue(any(b["type"] == "choice" for b in r["blocks"]))

    def test_quality_criterion(self):
        r = self.p.chat(self.cid, None, "I am confused to pick best quality", context=self.ctx())
        self.assertIn("build quality", r["text"])

    def test_new_search_on_compare_page_is_still_a_search(self):
        r = self.p.chat(self.cid, None, "show me running shoes under 3000", context=self.ctx())
        self.assertNotIn("My pick", r["text"])

    def test_chips_follow_the_page(self):
        sku = self.skus[0]
        chips = self.p.suggestions(self.cid, {"kind": "product", "sku": sku})
        self.assertTrue(any(sku in c["prompt"] for c in chips))
        chips = self.p.suggestions(self.cid, {"kind": "compare", "skus": self.skus})
        self.assertIn("quality", chips[0]["label"])
        chips = self.p.suggestions(self.cid, {"kind": "category", "sub": "smartwatch"})
        self.assertTrue(all("smartwatch" in c["label"].lower() for c in chips[:3]), chips)

    def test_chips_follow_the_conversation(self):
        r = self.p.chat(self.cid, None, "smartwatch under 5000", context={"page": {"kind": "home"}})
        chips = self.p.suggestions(self.cid, {"kind": "home"}, r["session_id"])
        self.assertTrue(any("smartwatch" in c["label"].lower() for c in chips), chips)


if __name__ == "__main__":
    unittest.main()


class ShortlistTest(unittest.TestCase):
    def test_budget_goal_never_picks_luxury(self):
        from cartpilot.commerce.choice import detect_goal, shortlist
        self.assertEqual(detect_goal("analog watch budget friendly and worth the money"), "budget")
        self.assertEqual(detect_goal("worth the money"), "value")
        items = [dict(sku=f"W{i}", name=f"W{i}", price=pr, rating=r, reviews=rv, in_stock=True)
                 for i, (pr, r, rv) in enumerate([(5399, 4.2, 8000), (7799, 3.5, 14000), (746399, 5.0, 1500),
                                                  (4799, 2.9, 300), (123999, 3.9, 900)])]
        picks, steps = shortlist(items, "budget")
        self.assertEqual(picks[0]["sku"], "W0")
        self.assertTrue(all(p["price"] < 20000 for p in picks))
        self.assertTrue(any(s["text"].startswith("Sorted cheapest first") for s in steps))
