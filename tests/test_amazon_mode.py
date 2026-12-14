"""Amazon-only catalogue: up to 1,000 real listings per category, valid SKUs, no generated products."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock


def fake_rows(n):
    brands = [f"Brand{i}" for i in range(80)]
    return [{"name": f"{brands[i % 80]} Fitness Smartwatch Model {i} with AMOLED Display", "discount_price": f"₹{999 + i}",
             "actual_price": f"₹{1999 + i}", "ratings": "4.1", "no_of_ratings": str(100 + i),
             "image": f"https://m.media-amazon.com/images/I/x{i}.jpg", "link": f"https://www.amazon.in/dp/B0{i:08d}",
             "main_category": "stores", "sub_category": "Watches"} for i in range(1200)]


class AmazonModeTest(unittest.TestCase):
    def test_import_builds_1000_real_listings_with_valid_skus(self):
        with mock.patch.dict(os.environ, {"CATALOG_TARGET": "1000"}):
            import importlib
            import cartpilot.data.import_catalog as ic
            importlib.reload(ic)
            doc = ic.build([], {"ds": [(["smartwatch"], fake_rows(1200))]})
        importlib.reload(ic)          # back to the suite's small-catalogue settings
        watches = [p for p in doc["products"] if p["subcategory"] == "smartwatch"]
        self.assertEqual(len(watches), 1000)
        skus = [p["sku"] for p in doc["products"]]
        self.assertEqual(len(skus), len(set(skus)))
        self.assertTrue(all(re.fullmatch(r"[A-Z]{3}-\d{3}", s) for s in skus))
        self.assertTrue(all(p["source"] == "amazon.in" for p in watches))

    def test_amazon_mode_has_no_generated_products(self):
        from cartpilot.config import Settings
        from cartpilot.data.catalog_spec import activate
        from cartpilot.platform import Platform
        with tempfile.TemporaryDirectory() as t:
            p = Platform(Settings(db_path=str(Path(t) / "t.db"), catalog="amazon", llm_provider="offline",
                                  amazon_catalog_path=str(Path(t) / "none.json")))
            try:
                self.assertTrue(all(x.get("source") in ("amazon.in", "dummyjson") for x in p.catalog.products.values()))
            finally:
                p.close()
                activate("benchmark")


if __name__ == "__main__":
    unittest.main()
