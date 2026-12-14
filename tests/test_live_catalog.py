"""Live (real-product) catalog: bundled DummyJSON products, the Amazon.in importer's parser and a
live-mode platform. The benchmark catalog used by the evaluation is covered by the other tests."""
import json
import tempfile
import unittest
from pathlib import Path

from cartpilot.config import Settings
from cartpilot.data.catalog_spec import SUBCATEGORIES, activate
from cartpilot.data.import_amazon_in import normalize_rows, parse_reviews, short_name
from cartpilot.data.live_catalog import build_live
from cartpilot.platform import Platform

# Rows in the shape returned by the Hugging Face dataset-viewer API (values abridged from the dataset).
ROWS = [
    {"product_id": "B07JW9H4J1", "product_name": "Wayona Nylon Braided USB to Lightning Fast Charging and Data Sync Cable Compatible for iPhone 13, 12,11, X, 8, 7, 6, 5, iPad Air, Pro, Mini (3 FT Pack of 1, Grey)",
     "category": "Computers&Accessories|Accessories&Peripherals|Cables&Accessories|Cables|USBCables",
     "discounted_price": "₹399", "actual_price": "₹1,099", "discount_percentage": "64%", "rating": "4.2", "rating_count": "24,269",
     "about_product": "High Compatibility : Compatible With iPhone 12, 11, X/XsMax/Xr|Fast Charge&Data Sync : It can charge and sync simultaneously at a rapid speed",
     "user_id": "A1,A2,A3", "user_name": "Manav,Adarsh gupta,Sundeep", "review_id": "R1,R2,R3",
     "review_title": "Satisfied,Charging is really fast,Value for money",
     "review_content": "Looks durable Charging is fine tooNo complains,Charging is really fast, good product.,Till now satisfied with the quality. Cost 1,099 earlier",
     "img_link": "https://m.media-amazon.com/images/W/WEBP_402378-T1/images/I/51UsScvHQNL._SX300_SY300_QL70_FMwebp_.jpg",
     "product_link": "https://www.amazon.in/dp/B07JW9H4J1"},
    {"product_id": "B0B6F7LX4C", "product_name": "MI 80 cm (32 inches) 5A Series HD Ready Smart Android LED TV L32M7-5AIN (Black)",
     "category": "Electronics|HomeTheater,TV&Video|Televisions|SmartTelevisions", "discounted_price": "₹13,999",
     "actual_price": "₹24,999", "rating": "4.2", "rating_count": "32,840",
     "about_product": "Resolution : HD Ready (1366 x 768)|Sound: 20 Watts Output", "user_name": "Manoj,Saumil",
     "review_id": "R9,R10", "review_title": "Best tv in budget,Good price but the OS lags",
     "review_content": "It is the best tv if you are getting it in 10-12k,The product in this price range is good but it lags.",
     "img_link": "https://m.media-amazon.com/images/I/81ZfJk4fY9L._SX300_SY300_.jpg", "product_link": ""},
    {"product_id": "TESTWATCH1", "product_name": "Noise ColorFit Test Smart Watch with Bluetooth Calling, 1.96\" AMOLED Display, SpO2, 7 days battery (Jet Black)",
     "category": "Electronics|WearableTechnology|SmartWatches", "discounted_price": "₹2,999", "actual_price": "₹5,999",
     "rating": "4.1", "rating_count": "1,234", "about_product": "Bluetooth calling|AMOLED display|Up to 7 days battery",
     "user_name": "A,B", "review_id": "R1,R2", "review_title": "Nice,Strap issue",
     "review_content": "Display is bright and battery lasts a week,Strap broke after a month",
     "img_link": "https://m.media-amazon.com/images/I/61abc+def.jpg", "product_link": ""},
    {"product_id": "B0B6F7LX4C", "product_name": "duplicate row", "category": "Electronics|X", "discounted_price": "₹1",
     "rating": "4", "img_link": ""},
    {"product_id": "BADRATING", "product_name": "Bad rating row", "category": "Electronics|X", "discounted_price": "₹1",
     "rating": "|", "img_link": ""},
]


class AmazonImportParserTest(unittest.TestCase):
    def test_rows_become_products(self):
        doc = normalize_rows(ROWS)
        by = {p["full_title"][:5]: p for p in doc["products"]}
        self.assertEqual(len(doc["products"]), 3)                       # duplicate + bad rating dropped
        cable, tv, watch = by["Wayon"], by["MI 80"], by["Noise"]
        self.assertEqual((cable["subcategory"], cable["price"], cable["mrp"], cable["review_count"]), ("chargers", 399, 1099, 24269))
        self.assertTrue(cable["image"].startswith("https://m.media-amazon.com/images/I/51UsScvHQNL."))
        self.assertEqual(tv["subcategory"], "televisions")
        self.assertEqual((tv["attributes"]["screen_inches"], tv["attributes"]["resolution"]), (32, "HD Ready"))
        self.assertEqual(watch["subcategory"], "smartwatch")
        self.assertEqual({k: watch["attributes"][k] for k in ("display", "calling", "spo2", "battery_days", "color")},
                         {"display": "AMOLED", "calling": True, "spo2": True, "battery_days": 7, "color": "jet black"})
        self.assertRegex(watch["sku"], r"^SWT-5\d\d$")
        self.assertEqual(watch["source"], "amazon.in")

    def test_review_splitting(self):
        revs = parse_reviews(ROWS[0])
        self.assertEqual(len(revs), 3)
        self.assertEqual(revs[1]["text"], "Charging is really fast, good product.")
        self.assertEqual(revs[2]["author"], "Sundeep")
        self.assertIn("1,099", revs[2]["text"])                          # digits after a comma do not split

    def test_short_name(self):
        self.assertEqual(short_name(ROWS[2]["product_name"]), "Noise ColorFit Test Smart Watch")
        self.assertTrue(short_name(ROWS[1]["product_name"]).startswith("MI 80 cm (32 inches) 5A Series HD Ready"))


class LiveCatalogTest(unittest.TestCase):
    def test_bundled_real_catalog(self):
        specs, products, info = build_live(None)
        self.assertGreaterEqual(info["dummyjson"], 170)
        self.assertTrue(all(p["image"] and p["image"].startswith("https://") for p in products))
        self.assertTrue(all(p["real_reviews"] for p in products))
        self.assertEqual(len({p["sku"] for p in products}), len(products))
        self.assertIn("smartphones", specs)

    def test_live_platform_with_imported_amazon_catalog(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            amazon = Path(tmp.name) / "amazon.json"
            amazon.write_text(json.dumps(normalize_rows(ROWS)), encoding="utf-8")
            p = Platform(Settings(db_path=str(Path(tmp.name) / "live.db"), catalog="live",
                                  amazon_catalog_path=str(amazon)), reset=True)
            try:
                self.assertEqual(p.catalog_info["amazon_in"], 3)
                self.assertIn("televisions", SUBCATEGORIES)
                res = p.catalog.search("smartwatch amoled calling", {"subcategory": "smartwatch", "max_price": 5000})
                self.assertEqual([r["name"] for r in res["results"]], ["Noise ColorFit Test Smart Watch"])
                orders = [p.store.get("orders", o["order_id"] if "order_id" in o else o["id"])
                          for o in p.commerce.list_orders("cust_arjun", limit=10)]
                self.assertTrue(any("Apple Watch" in i["name"] for o in orders for i in o["items"]))
                turn = p.chat("cust_arjun", None, "summarize reviews for " + res["results"][0]["sku"])
                self.assertIn("written reviews", turn["text"])
                self.assertIn("Display is bright", turn["text"])
            finally:
                p.close()
        finally:
            activate("benchmark")
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()


class AddressBookAndLiveHints(unittest.TestCase):
    """Address CRUD, re-quoting a checkout for another address, and the UI hints live mode replays."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "a.db")), reset=True)

    def tearDown(self):
        self.p.close()
        self.tmp.cleanup()

    def test_address_crud_and_validation(self):
        c = self.p.commerce
        book = c.add_address("cust_arjun", {"name": "Arjun Mehta", "phone": "+91 98200 11223", "pincode": "411001",
                                            "line1": "Flat 5, Sunshine Towers, MG Road", "city": "Pune", "label": "Work"})
        new = book[-1]
        self.assertEqual((len(book), new["phone"], new["used_before"], new["default"]), (2, "+91 98200 11223", False, False))
        with self.assertRaises(Exception) as e:
            c.add_address("cust_arjun", {"name": "A", "phone": "123", "pincode": "012345", "line1": "x", "city": ""})
        self.assertIn("10-digit mobile number", str(e.exception))
        book = c.update_address("cust_arjun", new["id"], {"landmark": "Opp. City Mall", "default": True})
        self.assertTrue(next(a for a in book if a["id"] == new["id"])["default"])
        self.assertEqual(sum(a["default"] for a in book), 1)
        book = c.delete_address("cust_arjun", new["id"])
        self.assertEqual(len(book), 1)
        self.assertTrue(book[0]["default"])
        with self.assertRaises(Exception):
            c.delete_address("cust_arjun", book[0]["id"])                    # keep at least one

    def test_switch_address_requires_passcode_for_new_place(self):
        res = self.p.chat("cust_meera", "s1", "buy BOT-101")
        appr = next(b for b in res["blocks"] if b["type"] == "approval")
        self.assertEqual(len(appr["addresses"]), 1)
        book = self.p.commerce.add_address("cust_meera", {"name": "Meera Iyer", "phone": "9444024680", "pincode": "600020",
                                                          "line1": "4 Beach Road, Adyar", "city": "Chennai"})
        out = self.p.switch_address("cust_meera", appr["checkout"]["checkout_id"], book[-1]["id"], "s1")
        ch = out["block"]["checkout"]
        self.assertEqual(ch["shipping"]["pincode"], "600020")
        self.assertIn("otp", ch["policy"]["requirements"])
        self.assertTrue(any(t["rule"] == "consent.step_up_new_address" for t in ch["policy"]["trace"]))

    def test_tool_events_carry_ui_hints(self):
        res = self.p.chat("cust_arjun", "s2", "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000, not Sonique")
        hints = [e["ui"] for e in res["trace"] if e.get("ui")]
        search = next(h for h in hints if h["action"] == "search")
        self.assertTrue(search["products"] and all("price" in x and "sku" in x for x in search["products"]))
        self.assertIn("present", [h["action"] for h in hints])
        res = self.p.chat("cust_arjun", "s2", "cancel ORD-2001")
        self.assertIn({"action": "orders", "tool": "cancel_order", "order_id": "ORD-2001"}, [e["ui"] for e in res["trace"] if e.get("ui")])
