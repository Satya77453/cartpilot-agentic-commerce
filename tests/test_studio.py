"""Operator studio: self sign-up and admin-created shoppers, custom agents (skills, category scope, order cap),
custom policies enforced by the Guardian, policy simulation and the agentic compare."""
import tempfile
import unittest
from pathlib import Path

from cartpilot.commerce.service import CommerceError
from cartpilot.config import Settings
from cartpilot.platform import Platform

NEW_USER = {"name": "Kavya Rao", "email": "kavya@example.com", "phone": "98860 12345", "line1": "14, 2nd Main, Indiranagar",
            "city": "Bengaluru", "state": "Karnataka", "pincode": "560038", "style": "fitness", "monthly_budget": "25000",
            "favorite_brands": "Nike, Boldfit"}


class StudioTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "s.db")), reset=True)

    def tearDown(self):
        self.p.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------------ users
    def test_signup_creates_a_working_shopper(self):
        u = self.p.studio.create_user(NEW_USER, created_by="self")
        self.assertEqual((u["role"], u["avatar"], u["loyalty_tier"]), ("shopper", "KR", "new"))
        self.assertEqual(u["guardrails"]["monthly_limit"], 25000)
        self.assertEqual(u["preferences"]["favorite_brands"], ["Nike", "Boldfit"])
        self.assertEqual(u["addresses"][0]["phone"], "+91 98860 12345")
        login = self.p.login(u["id"])
        self.assertEqual(login["profile"]["name"], "Kavya Rao")
        self.assertTrue(any(x["id"] == u["id"] and x["created"] for x in self.p.personas()))
        turn = self.p.chat(u["id"], None, "hi")
        self.assertIn("Kavya", turn["text"])
        with self.assertRaises(CommerceError):
            self.p.studio.create_user({**NEW_USER, "pincode": "12"})
        with self.assertRaises(CommerceError):
            self.p.studio.delete_user("cust_arjun", "ops_admin")          # built-in shoppers are protected
        self.p.studio.update_user(u["id"], {"tier": "gold", "guardrails": {"per_order_limit": 9000}}, "ops_admin")
        self.assertEqual(self.p.commerce.customer(u["id"])["guardrails"]["per_order_limit"], 9000)
        self.p.studio.delete_user(u["id"], "ops_admin")
        self.assertFalse(any(x["id"] == u["id"] for x in self.p.personas()))

    # ----------------------------------------------------------------- agents
    def test_custom_agent_skills_scope_and_order_cap(self):
        st = self.p.studio
        care = next(a for a in st.agents() if a["id"] == "agt_care")
        self.assertEqual(care["skills"], ["post_purchase"])
        res = self.p.chat("cust_arjun", None, "noise cancelling headphones under 10000", agent_id="agt_care")
        # Care Desk can't search, so it hands the request to the agent that covers headphones instead of refusing
        self.assertEqual(res["handoff"]["from"]["id"], "agt_care")
        self.assertIn(res["handoff"]["to"]["id"], {"agt_gadget", "cartpilot"})
        self.assertIn("can't do finding products", res["handoff"]["reason"])
        self.assertTrue(any(b["type"] == "products" and b["items"] for b in res["blocks"]))
        self.assertTrue(any(e["kind"] == "handoff" and "handed this to" in e["title"] for e in res["trace"]))
        agent = st.save_agent({"name": "Audio Only", "icon": "🎧", "skills": ["search", "cart", "checkout"],
                               "categories": ["electronics"], "max_order_value": 3000,
                               "instructions": "Only audio gear."}, "ops_admin")
        self.assertIn(agent["id"], [a["id"] for a in st.agents_for("cust_arjun")])
        res = self.p.chat("cust_arjun", None, "noise cancelling headphones under 10000", agent_id=agent["id"])
        for b in res["blocks"]:
            for item in b.get("items", []) or []:
                self.assertEqual(item.get("subcategory"), "headphones")
        sim = st.simulate({"customer_id": "cust_arjun", "amount": 8000, "subcategory": "headphones",
                           "agent_id": agent["id"]})
        self.assertEqual(sim["decision"], "DENY")
        self.assertIn("agent.max_order_value", [t["rule"] for t in sim["trace"]])
        draft = st.save_agent({"status": "draft"}, "ops_admin", agent["id"])
        self.assertNotIn(draft["id"], [a["id"] for a in st.agents_for("cust_arjun")])

    # --------------------------------------------------------------- policies
    def test_custom_policy_is_enforced_at_checkout(self):
        st = self.p.studio
        base = st.simulate({"customer_id": "cust_arjun", "amount": 2000, "subcategory": "headphones", "brand": "Sonique"})
        self.assertNotEqual(base["decision"], "DENY")
        rule = st.save_rule({"type": "brand_block", "name": "No Sonique", "params": {"brands": "Sonique"},
                             "action": "DENY"}, "ops_admin")
        sim = st.simulate({"customer_id": "cust_arjun", "amount": 2000, "subcategory": "headphones", "brand": "Sonique"})
        self.assertEqual(sim["decision"], "DENY")
        self.assertIn(f"custom.{rule['id']}", [t["rule"] for t in sim["trace"]])
        st.save_rule({"enabled": False}, "ops_admin", rule["id"])
        self.assertNotEqual(st.simulate({"customer_id": "cust_arjun", "amount": 2000, "subcategory": "headphones",
                                         "brand": "Sonique"})["decision"], "DENY")
        st.save_rule({"type": "order_value_above", "params": {"amount": 1000}, "action": "ESCALATE",
                      "scope": {"customers": ["cust_meera"]}}, "ops_admin")
        self.assertEqual(st.simulate({"customer_id": "cust_meera", "amount": 1500})["decision"], "ESCALATE")
        self.assertNotEqual(st.simulate({"customer_id": "cust_priya", "amount": 1500})["decision"], "ESCALATE")
        settings = st.save_settings({"spending.max_qty_per_sku": 999}, "ops_admin")
        self.assertEqual(next(x for x in settings if x["path"] == "spending.max_qty_per_sku")["value"], 50)
        self.assertTrue(self.p.audit.verify()["ok"])

    def test_policy_applies_to_a_real_checkout(self):
        self.p.studio.save_rule({"type": "order_value_above", "params": {"amount": 100}, "action": "DENY",
                                 "name": "Tiny budget"}, "ops_admin")
        sku = next(iter(self.p.catalog.products))
        self.p.commerce.add_to_cart("cust_priya", sku, 1)
        res = self.p.commerce.create_checkout("cust_priya")
        self.assertEqual(res["policy"]["decision"], "DENY")
        self.assertTrue(any("Tiny budget" in t["message"] for t in res["policy"]["trace"]))

    # ---------------------------------------------------------------- compare
    def test_agentic_compare(self):
        skus = [p["sku"] for p in self.p.catalog.products.values() if p["subcategory"] == "headphones"][:3]
        res = self.p.compare("cust_arjun", skus)
        self.assertEqual(len(res["products"]), 3)
        self.assertIn(res["verdict"]["winner"], skus)
        self.assertEqual([x["label"] for x in res["verdict"]["picks"]],
                         ["Best overall", "Best value", "Top rated", "Fastest delivery"])
        price = next(r for r in res["rows"] if r["key"] == "price")
        self.assertTrue(price["best"] and all(price["values"][i] == min(price["values"]) for i in price["best"]))
        with self.assertRaises(CommerceError):
            self.p.compare("cust_arjun", skus[:1])


if __name__ == "__main__":
    unittest.main()
