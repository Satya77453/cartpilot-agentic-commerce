"""1,000 products per category, unique AAA-999 SKUs, browse mode for broad requests, no crash on empty shortlists."""
import os
import re
import unittest
from collections import Counter
from unittest import mock

from cartpilot.commerce.choice import shortlist


class BigCatalogTest(unittest.TestCase):
    def test_every_category_reaches_1000(self):
        from cartpilot.data.showcase import build_showcase
        with mock.patch.dict(os.environ, {"CATALOG_TARGET": "1000"}):
            _, products, _ = build_showcase("/nonexistent.json")
        counts = Counter(p["subcategory"] for p in products)
        self.assertTrue(all(n >= 1000 for n in counts.values()), counts.most_common()[-3:])
        skus = [p["sku"] for p in products]
        self.assertEqual(len(skus), len(set(skus)))
        self.assertTrue(all(re.fullmatch(r"[A-Z]{3}-\d{3}", s) for s in skus))
        self.assertTrue(any(p["name"].startswith("Tomato") for p in products))

    def test_shortlist_never_crashes(self):
        bad = [dict(sku=str(i), name="x", price=10 + i, rating=2.0, reviews=1, in_stock=True) for i in range(4)]
        for goal in ("budget", "value", "premium", "top_rated"):
            shortlist([], goal)
            shortlist(bad, goal)


if __name__ == "__main__":
    unittest.main()
