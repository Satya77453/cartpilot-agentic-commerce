"""LLM code path, exercised against a scripted OpenAI-compatible server."""
import tempfile
import unittest
from pathlib import Path

from cartpilot.config import Settings
from cartpilot.platform import Platform
from tests.fake_llm import FakeLLM


class LLMAgentTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeLLM()
        port = self.fake.start()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        s = Settings(llm_provider="azure", azure_endpoint=f"http://127.0.0.1:{port}", azure_api_key="test-key",
                     azure_deployment="gpt-5.4-mini", db_path=str(Path(self.tmp.name) / "t.db"))
        self.p = Platform(s, reset=True)

    def tearDown(self):
        self.fake.stop()
        self.p.close()
        self.tmp.cleanup()

    def test_azure_v1_request_shape(self):
        self.p.chat("cust_priya", "s1", "waterproof running shoes size 7 under 4000 within 3 days")
        req = self.fake.requests[0]
        self.assertEqual(req["path"], "/openai/v1/chat/completions")
        self.assertEqual(req["headers"].get("api-key"), "test-key")
        self.assertEqual(req["body"]["model"], "gpt-5.4-mini")
        self.assertIn("max_completion_tokens", req["body"])
        self.assertEqual(req["body"]["response_format"]["type"], "json_schema")   # orchestrator plan
        tool_req = next(r for r in self.fake.requests if r["body"].get("tools"))
        names = {t["function"]["name"] for t in tool_req["body"]["tools"]}
        self.assertIn("search_catalog", names)
        self.assertNotIn("create_checkout", names)            # least privilege for the search agent

    def test_explicit_buy_command_skips_llm_planner(self):
        r = self.p.chat("cust_priya", "s1", "buy SHO-101")
        self.assertIn("approval", [b["type"] for b in r["blocks"]])
        self.assertTrue(any("Fast path" in e["title"] for e in r["trace"]))
        self.assertFalse(any(q["body"].get("response_format") for q in self.fake.requests))   # planner LLM not called

    def test_reviews_of_product_in_focus(self):
        self.p.chat("cust_priya", "s1", "waterproof running shoes size 7 under 4000 within 3 days")
        r = self.p.chat("cust_priya", "s1", "Can you summarize the reviews for the current product?")
        self.assertIn("reviews", [b["type"] for b in r["blocks"]])
        self.assertIn("get_reviews", [e["title"] for e in r["trace"] if e["kind"] == "tool"])
        self.assertIn("waterproof", r["text"])
        prompts = [x["prompt"] for x in r["suggestions"]]
        self.assertTrue(any(x.startswith("buy ") for x in prompts), prompts)

    def test_tool_loop_and_presentation(self):
        r = self.p.chat("cust_priya", "s1", "waterproof running shoes size 7 under 4000 within 3 days")
        self.assertEqual(r["mode"], "llm")
        products = [b for b in r["blocks"] if b["type"] == "products"][0]
        self.assertTrue(products["items"])
        self.assertTrue(all(c["ok"] for i in products["items"] for c in i["compliance"]))
        self.assertIn("₹3,499", r["text"])
        self.assertGreater(r["usage"]["tokens"], 0)
        self.assertGreater(self.p.meter.totals()["cost_usd"], 0)

    def test_verifier_rejects_noncompliant_llm_pick(self):
        self.fake.mode = "noncompliant"
        r = self.p.chat("cust_priya", "s1", "waterproof running shoes size 7 under 4000 within 3 days")
        products = [b for b in r["blocks"] if b["type"] == "products"][0]
        self.assertNotIn("SHO-103", [i["sku"] for i in products["items"]])
        self.assertTrue(any(x["sku"] == "SHO-103" for x in products["rejected"]))
        self.assertTrue(any(e["title"].startswith("Verifier rejected") for e in r["trace"]))

    def test_grounding_replaces_hallucinated_price(self):
        self.fake.mode = "hallucinate"
        r = self.p.chat("cust_priya", "s1", "waterproof running shoes size 7 under 4000 within 3 days")
        self.assertNotIn("1,234", r["text"])
        self.assertTrue(r["fallbacks"])
        self.assertTrue(any("Output validation failed" in e["title"] for e in r["trace"]))

    def test_retry_after_429(self):
        self.fake.fail_first = 1
        r = self.p.chat("cust_priya", "s1", "Where is my order ORD-1003?")
        self.assertEqual(r["mode"], "llm")
        self.assertIn("ORD-1003", r["text"])
        self.assertFalse(r["fallbacks"])

    def test_outage_falls_back_to_deterministic(self):
        self.fake.mode = "fail"
        r = self.p.chat("cust_priya", "s1", "Where is my order ORD-1003?")
        self.assertIn("ORD-1003", r["text"])
        self.assertTrue(r["fallbacks"])

    def test_pii_redacted_before_llm(self):
        self.p.chat("cust_priya", "s1", "track ORD-1003, my card is 4111 1111 1111 1111 and phone +91 98450 12345")
        sent = " ".join(str(m.get("content")) for r in self.fake.requests for m in r["body"]["messages"])
        self.assertNotIn("4111 1111 1111 1111", sent)
        self.assertNotIn("98450 12345", sent)


if __name__ == "__main__":
    unittest.main()
