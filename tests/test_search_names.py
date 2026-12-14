"""Model names the shopper says ("Gladiator") lock search to that model; dictation slips ("5 volt") are repaired."""
import unittest
from datetime import date

from cartpilot.commerce.catalog import Catalog
from cartpilot.commerce.reviews import reviews_for
from cartpilot.commerce.spoken import fix_spoken
from cartpilot.trust.verifier import check_product

NAMES = [
    ("Fire-Boltt", 'Fire-Boltt Gladiator 1.96" Biggest Display Smart Watch with Bluetooth Calling', 3999),
    ("Fire-Boltt", "Fire-Boltt Gladiator Pro AMOLED Smart Watch, Metal Strap", 4999),
    ("Fire-Boltt", 'Fire-Boltt Visionary 1.78" AMOLED Bluetooth Calling Smartwatch', 3999),
    ("Fire-Boltt", 'Fire-Boltt Tank 1.85" Bluetooth Calling Smart Watch', 2999),
    ("Fire-Boltt", "Fire-Boltt Ninja 3 Smartwatch Full Touch 1.69", 1499),
    ("Fire-Boltt", "Fire-Boltt Phoenix Smart Watch with Bluetooth Calling", 1999),
    ("Noise", "Noise ColorFit Pro 4 Alpha Bluetooth Calling Smart Watch", 3499),
    ("Noise", "Noise Pulse 2 Max Advanced Bluetooth Calling Smart Watch", 1799),
    ("Fossil", "Fossil Gen 5 Touchscreen Men's Smartwatch", 9198),
    ("boAt", "boAt Wave Call Smart Watch with Bluetooth Calling", 1299),
    ("Amazfit", "Amazfit GTS 4 Mini Smart Watch AMOLED Display", 6999),
    ("Titan", "Titan Smart Pro AMOLED Smartwatch", 7999),
]


class _Store:
    def __init__(self, products):
        self.products = products

    def list(self, kind, owner=None):
        return list(self.products) if kind == "products" else []


class _Clock:
    def today(self):
        return date(2026, 12, 8)


def _product(i, brand, name, price):
    return {"sku": f"SWT-{900 + i}", "name": name, "brand": brand, "subcategory": "smartwatch", "category": "mobiles",
            "price": price, "mrp": price * 2, "rating": 4.2, "review_count": 1000 + i, "attributes": {"display": "AMOLED"},
            "tags": [], "stock": {"BLR": 20}, "return_days": 7, "emoji": "⌚", "description": "", "warranty_months": 12,
            "age_restricted": False}


class SearchNamesTest(unittest.TestCase):
    def setUp(self):
        self.cat = Catalog(_Store([_product(i, *x) for i, x in enumerate(NAMES)]), _Clock())

    def test_dictation_slip_is_repaired(self):
        text, heard = fix_spoken("5 volt Gladiator watch smartwatch men under 5000")
        self.assertTrue(text.startswith("Fire-Boltt Gladiator"))
        self.assertEqual(heard[0]["heard"], "5 volt")
        self.assertEqual(fix_spoken("5 volt charger adapter")[1], [])   # a real 5 V charger stays a charger

    def test_model_name_locks_results(self):
        res = self.cat.search("5 volt Gladiator watch smartwatch men under", {"subcategory": "smartwatch"}, limit=10)
        names = [r["name"] for r in res["results"]]
        self.assertEqual(len(names), 2, names)
        self.assertTrue(all("Gladiator" in n for n in names))
        self.assertEqual(res["applied_constraints"]["name_terms"], ["gladiator"])
        self.assertEqual(res["corrected_query"].split()[0], "Fire-Boltt")

    def test_alternative_models_are_any_of(self):
        res = self.cat.search("Fire-Boltt Gladiator or Ninja smartwatch", {"subcategory": "smartwatch"}, limit=10)
        names = [r["name"] for r in res["results"]]
        self.assertTrue(res["applied_constraints"].get("name_any"))
        self.assertTrue(any("Ninja" in n for n in names) and any("Gladiator" in n for n in names), names)
        self.assertTrue(all("Ninja" in n or "Gladiator" in n for n in names), names)

    def test_descriptive_words_do_not_lock(self):
        res = self.cat.search("smartwatch with amoled display and bluetooth calling", {"subcategory": "smartwatch"}, limit=20)
        self.assertNotIn("name_terms", res["applied_constraints"])
        self.assertGreater(len(res["results"]), 5)

    def test_excluded_brand_is_not_a_model(self):
        res = self.cat.search("smartwatch not Fossil", {"subcategory": "smartwatch", "brands_exclude": ["Fossil"]}, limit=20)
        self.assertNotIn("name_terms", res["applied_constraints"])
        self.assertTrue(all(r["brand"] != "Fossil" for r in res["results"]))

    def test_verifier_rejects_a_different_model(self):
        c = {"subcategory": "smartwatch", "name_terms": ["gladiator"]}
        tank = next(p for p in self.cat.products.values() if "Tank" in p["name"])
        glad = next(p for p in self.cat.products.values() if "Gladiator" in p["name"])
        self.assertFalse(all(x["ok"] for x in check_product(tank, c, date(2026, 12, 8))))
        self.assertTrue(all(x["ok"] for x in check_product(glad, c, date(2026, 12, 8))))


class ReviewThemesTest(unittest.TestCase):
    def _themes(self, name, sub, cat):
        p = {"sku": "LGA-501", "name": name, "subcategory": sub, "category": cat, "rating": 4.4, "review_count": 400,
             "attributes": {}}
        r = reviews_for(p, date(2026, 12, 8))
        return " ".join(x["theme"] for x in r["liked"] + r["disliked"]).lower()

    def test_washing_machine_reviews_talk_about_washing(self):
        text = self._themes("Bosch 8 kg 5 Star Inverter Fully Automatic Front Load Washing Machine", "large_appliances", "appliances")
        self.assertNotIn("bluetooth", text)
        self.assertNotIn("sound quality", text)
        self.assertRegex(text, r"wash|spin|drum|vibrat|cycle|install|quiet|noise")

    def test_every_department_has_relevant_themes(self):
        for name, sub, cat, bad in [("Prestige Electric Kettle 1.5 L", "kettles", "appliances", "bluetooth"),
                                    ("Lakme 9to5 Lipstick", "makeup", "beauty", "bluetooth"),
                                    ("Samsung Galaxy M14 5G", "smartphones", "mobiles", "case feels plasticky"),
                                    ("Wooden Study Table", "furniture", "home_kitchen", "bluetooth"),
                                    ("LEGO Classic Bricks", "toys", "toys", "bluetooth")]:
            self.assertNotIn(bad, self._themes(name, sub, cat), name)


if __name__ == "__main__":
    unittest.main()
