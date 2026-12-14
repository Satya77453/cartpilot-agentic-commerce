"""Search quality on real-style listings, agent hand-off, no re-adding, vouchers, Pay on Delivery and
negotiation from the checkout page."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from cartpilot.commerce.catalog import Catalog
from cartpilot.commerce.pricing import COUPONS, cod_eligibility, coupon_saving
from cartpilot.config import Settings
from cartpilot.data.catalog_spec import activate
from cartpilot.data.live_catalog import LIVE_SPECS, derive_specs
from cartpilot.platform import Platform

# (subcategory, brand, name, price, mrp, rating, ratings) - names styled like Amazon.in listings
ITEMS = [
    ("tablets", "Samsung", "Samsung Galaxy Tab A9 22.10 cm (8.7 inch) Display, RAM 4 GB, ROM 64 GB, Wi-Fi Tablet", 11999, 15999, 4.2, 5321),
    ("tablets", "Samsung", "Samsung Galaxy Tab S9 FE 27.69 cm (10.9 inch) Display, RAM 6 GB, S Pen in-Box, Wi-Fi Tablet", 36999, 44999, 4.4, 2210),
    ("tablets", "Lenovo", "Lenovo Tab M10 FHD Plus (3rd Gen) 10.61 Inch, 4 GB, 64 GB, Wi-Fi + LTE, Storm Grey", 13999, 25000, 4.0, 4021),
    ("tablets", "Apple", "Apple iPad (10th Generation): with A14 Bionic chip, 27.69 cm (10.9 inch) Liquid Retina Display", 34900, 39900, 4.6, 3012),
    ("phone_cases", "Fintie", "Fintie Slim Case for Samsung Galaxy Tab A9 8.7 inch, Lightweight Stand Back Cover", 799, 1999, 4.3, 1200),
    ("chargers", "Samsung", "Samsung Original 25W Type C Fast Charger for Galaxy Tab and Phones, White", 1299, 1999, 4.4, 40210),
    ("chargers", "boAt", "boAt Type C A320 Tangle-free, Sturdy Type C Cable with 3A Fast Charging, 1.5m", 199, 799, 4.1, 94363),
    ("smartwatch", "Samsung", "Samsung Galaxy Watch4 Bluetooth (4.4 cm, Black, Compatible with Android only)", 12999, 26999, 4.1, 18000),
    ("smartwatch", "Fire-Boltt", 'Fire-Boltt Gladiator 1.96" Biggest Display Smart Watch with Bluetooth Calling', 3999, 9999, 4.0, 30000),
    ("smartphones", "Samsung", "Samsung Galaxy M14 5G (Smoky Teal, 6GB, 128GB Storage)", 13490, 17990, 4.1, 30000),
    ("earbuds", "boAt", "boAt Airdopes 141 Bluetooth TWS Earbuds with 42H Playtime, Low Latency Mode", 1099, 4490, 4.1, 280000),
    ("earbuds", "Noise", "Noise Buds VS104 Truly Wireless Earbuds with 45H of Playtime, Quad Mic with ENC", 1199, 3499, 4.0, 51000),
    ("earbuds", "Gizga", "Gizga Essentials Earphone Carrying Case, Multi-Purpose Pocket Storage Travel Organizer", 119, 499, 4.3, 15032),
    ("earbuds", "Sounce", "Sounce 8 in 1 Soft Brush Cleaning Tools Kit for Earbuds, AirPods, Keyboard", 249, 999, 4.6, 201),
    ("power_bank", "Ambrane", "Ambrane 10000mAh Slim Power Bank, 20W Fast Charging, with Type C Cable", 799, 1999, 4.1, 90000),
]


class _Store:
    def __init__(self, ps):
        self.ps = ps

    def list(self, kind, owner=None):
        return list(self.ps) if kind == "products" else []


class _Clock:
    def today(self):
        return date(2026, 12, 8)


def _catalog():
    ps = []
    for i, (sub, brand, name, price, mrp, rating, n) in enumerate(ITEMS):
        ps.append({"sku": f"FX{i:02d}-{100 + i}", "name": name, "brand": brand, "subcategory": sub,
                   "category": LIVE_SPECS[sub]["category"], "subcategory_label": LIVE_SPECS[sub]["label"],
                   "price": price, "mrp": mrp, "rating": rating, "review_count": n, "attributes": {}, "tags": [],
                   "stock": {"BLR": 20}, "return_days": 7, "emoji": "📦", "description": "", "warranty_months": 12,
                   "age_restricted": False})
    activate("live", derive_specs(LIVE_SPECS, ps))
    return Catalog(_Store(ps), _Clock())


class SearchQuality(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = _catalog()

    @classmethod
    def tearDownClass(cls):
        activate("benchmark")

    def names(self, q, c=None, n=3):
        return [r["name"] for r in self.cat.search(q, c or {}, limit=n)["results"]]

    def test_device_beats_its_accessories(self):
        top = self.names("Samsung Galaxy Tab")
        self.assertTrue(all(n.startswith("Samsung Galaxy Tab") for n in top[:2]), top)
        self.assertNotIn("Case", " ".join(top[:2]))
        res = self.cat.search("Samsung Galaxy Tab", {})
        self.assertEqual(res["understood_as"], "tablets")

    def test_agent_search_with_budget(self):
        top = self.names("samsung galaxy tab", {"subcategory": "tablets", "max_price": 50000}, 5)
        self.assertEqual(len(top), 2, top)
        self.assertTrue(all("Samsung Galaxy Tab" in n for n in top))

    def test_typos_are_fixed(self):
        res = self.cat.search("samsng galxy tab", {}, limit=2)
        self.assertEqual([x["meant"] for x in res["spelling"]], ["samsung", "galaxy"])
        self.assertTrue(res["results"][0]["name"].startswith("Samsung Galaxy Tab"))

    def test_named_model_ranks_first(self):
        self.assertTrue(self.names("galaxy watch")[0].startswith("Samsung Galaxy Watch4"))

    def test_browsing_a_category_puts_accessories_last(self):
        names = self.names("", {"subcategory": "earbuds"}, 4)
        self.assertTrue(names[0].startswith(("boAt", "Noise")) and names[1].startswith(("boAt", "Noise")), names)
        self.assertIn(names[-1].split()[0], {"Gizga", "Sounce"})

    def test_devices_with_bundled_extras_are_not_accessories(self):
        from cartpilot.commerce.catalog import accessory_like
        for name in ("Fastrack Reflex 3.0 Smart Band for Men and Women",
                     "Noise ColorFit Pulse Grand Smart Watch with Silicone Strap for Men and Women",
                     "boAt Rockerz 450 Bluetooth On Ear Headphones with Mic, Carry Case",
                     "Samsung Galaxy Tab S9 FE 27.69 cm Display, Protective Case for free"):
            self.assertFalse(accessory_like(name), name)
        for name in ("Fintie Slim Case for Samsung Galaxy Tab A9", "Strap Compatible with Samsung Galaxy Watch 4",
                     "Sounce 8 in 1 Soft Brush Cleaning Tools Kit for Earbuds"):
            self.assertTrue(accessory_like(name), name)

    def test_accessory_query_still_finds_accessories(self):
        self.assertTrue(self.names("earphone case")[0].startswith("Gizga"))
        self.assertTrue(self.names("type c cable")[0].startswith("boAt Type C"))


class ShoppingFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "t.db"), catalog="live", llm_provider="offline",
                                   amazon_catalog_path=str(Path(self.tmp.name) / "none.json")))
        self.cid = "cust_arjun"

    def tearDown(self):
        self.p.close()
        activate("benchmark")
        self.tmp.cleanup()

    def test_out_of_scope_request_is_handed_to_the_right_agent(self):
        res = self.p.chat(self.cid, None, "Samsung Galaxy Tab under 50000", agent_id="agt_style")
        self.assertEqual((res["handoff"]["from"]["id"], res["handoff"]["to"]["id"]), ("agt_style", "agt_gadget"))
        items = next(b for b in res["blocks"] if b["type"] == "products")["items"]
        self.assertTrue(items and all("Galaxy Tab" in i["name"] for i in items))

    def test_buying_again_does_not_add_again(self):
        sku = next(s for s, p in self.p.catalog.products.items() if p["subcategory"] == "tablets")
        self.p.chat(self.cid, "s", f"buy {sku}")
        res = self.p.chat(self.cid, "s", f"buy {sku}")
        self.assertIn("already in your cart", res["text"])
        self.assertEqual([li["qty"] for li in res["cart"]["items"] if li["sku"] == sku], [1])
        more = self.p.chat(self.cid, "s", f"add one more {sku}")
        self.assertEqual([li["qty"] for li in more["cart"]["items"] if li["sku"] == sku], [2])

    def test_every_product_has_a_voucher_and_checkout_applies_the_best(self):
        for p in self.p.catalog.products.values():
            line = [{"sku": p["sku"], "unit_price": p["price"], "qty": max(1, -(-1000 // p["price"]))}]
            best = max(coupon_saving(c, line, self.p.catalog.products, {"loyalty_tier": "silver"}) for c in COUPONS)
            self.assertGreater(best, 0, p["name"])
        sku = next(s for s, p in self.p.catalog.products.items() if p["category"] == "mobiles" and p["price"] > 5000)
        res = self.p.chat(self.cid, "v", f"buy {sku}")
        appr = next(b for b in res["blocks"] if b["type"] == "approval")
        self.assertEqual(appr["checkout"]["coupon_code"], appr["vouchers"][0]["code"])
        out = self.p.checkout_voucher(self.cid, appr["checkout"]["checkout_id"], None, "v")
        self.assertEqual(out["block"]["checkout"]["totals"]["coupon"], 0)       # shopper removed it: it stays off

    def test_negotiate_from_the_checkout_page(self):
        sku = next(s for s, p in self.p.catalog.products.items() if p["price"] > 20000)
        appr = next(b for b in self.p.chat(self.cid, "n", f"buy {sku}")["blocks"] if b["type"] == "approval")
        before = appr["checkout"]["total"]
        out = self.p.negotiate_checkout(self.cid, appr["checkout"]["checkout_id"], "n")
        self.assertTrue(out["negotiation"]["log"])
        self.assertLess(out["block"]["checkout"]["total"], before)
        self.assertEqual(out["block"]["checkout"]["total"], out["negotiation"]["after_total"])
        self.assertTrue(out["block"]["negotiation"]["done"])

    def test_pay_on_delivery(self):
        cheap = next(p for p in self.p.catalog.products.values() if p["price"] < 5000 and cod_eligibility(p)[0])
        appr = next(b for b in self.p.chat(self.cid, "c", f"buy {cheap['sku']} with cash on delivery")["blocks"]
                    if b["type"] == "approval")
        self.assertEqual(appr["checkout"]["payment_method"]["id"], "pm_cod")
        cid = appr["checkout"]["checkout_id"]
        otp = None
        if "otp" in appr["checkout"]["policy"]["requirements"]:
            otp = appr["demo_sms"].split("passcode is ")[1][:6]
        res = self.p.approve_checkout(self.cid, cid, otp, "c")
        self.assertTrue(res["ok"], res)
        self.assertIn("when it arrives", res["message"])
        order = self.p.commerce.get_order(self.cid, res["order"]["order_id"])
        self.assertEqual(order["payment_due"], order["total"])
        cancelled = self.p.commerce.cancel_order(self.cid, order["order_id"])
        self.assertEqual(cancelled["return"]["refund_amount"], 0)
        dear = next(p for p in self.p.catalog.products.values() if p["price"] > 50000)
        self.assertFalse(cod_eligibility(dear)[0])

    def test_conversation_state_reaches_the_agents(self):
        self.p.chat(self.cid, "ctx", "smartphone under 100000")
        session = self.p.store.get("sessions", "ctx")
        self.assertEqual("smartphones", session["last_search"]["constraints"]["subcategory"])
        self.assertIn("[Shown:", session["history"][-1]["text"])
        from cartpilot.agents.base import BaseAgent
        from cartpilot.agents.base import Tracer, Turn
        from cartpilot.tools.registry import ToolContext
        turn = Turn("ctx", self.p.commerce.customer(self.cid), session, ToolContext(self.cid, session), Tracer(), "x", "x", False)
        state = BaseAgent(self.p).state_text(turn)
        self.assertIn("Last search", state)
        self.assertIn("Shown to the shopper", state)

    def test_follow_up_within_days_is_a_delivery_limit_not_a_budget(self):
        self.p.chat(self.cid, "fd", "smartphone under 100000")
        self.p.chat(self.cid, "fd", "within 2 days")
        c = self.p.store.get("sessions", "fd")["last_search"]["constraints"]
        self.assertEqual((c["max_price"], c["deliver_within_days"]), (100000, 2))

    def test_unknown_model_is_not_passed_off_as_a_match(self):
        res = self.p.chat(self.cid, None, "find Samsung Galaxy S99 phone under 30000")
        self.assertIn("not S99", res["text"])
        block = next(b for b in res["blocks"] if b["type"] == "products")
        self.assertTrue(block["relaxed"])
        self.assertTrue(all(any(not c["ok"] for c in i["compliance"]) for i in block["items"]))   # no "verified" badge

    def test_removing_a_voucher_only_affects_that_order(self):
        mid = [p["sku"] for p in self.p.catalog.products.values() if p["category"] == "mobiles" and 3500 < p["price"] < 15000]
        a, b = mid[0], mid[1]
        self.p.commerce.add_to_cart(self.cid, a)
        self.p.commerce.add_to_cart(self.cid, b)
        appr = next(x for x in self.p.chat(self.cid, "vr", f"buy {a}")["blocks"] if x["type"] == "approval")
        out = self.p.checkout_voucher(self.cid, appr["checkout"]["checkout_id"], None, "vr")
        self.p.commerce.clear_cart(self.cid, [a])          # what approving that order does
        nxt = self.p.commerce.create_checkout(self.cid)
        self.assertEqual(out["block"]["checkout"]["totals"]["coupon"], 0)
        self.assertGreater(nxt["totals"]["coupon"], 0)

    def test_negotiate_button_is_per_basket(self):
        skus = [s for s, p in self.p.catalog.products.items() if p["price"] > 8000][:2]
        for s in skus:
            self.p.commerce.add_to_cart(self.cid, s)
        self.p.commerce.auto_negotiate(self.cid)                       # whole cart, all rounds used
        appr = next(x for x in self.p.chat(self.cid, "nb", f"buy {skus[0]}")["blocks"] if x["type"] == "approval")
        self.assertFalse(appr["negotiation"]["done"])                  # a different basket can still negotiate

    def test_budget_gap_instead_of_unaffordable_purchases(self):
        res = self.p.chat(self.cid, None, "smartwatch with GPS under 300")
        self.assertFalse(any(b["type"] == "question" for b in res["blocks"]))
        gap = next(b for b in res["blocks"] if b["type"] == "budget_gap")
        self.assertEqual(gap["cap"], 300)
        self.assertFalse(any(b["type"] in ("near_misses","approval","products") for b in res["blocks"]))


if __name__ == "__main__":
    unittest.main()
