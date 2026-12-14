"""Deterministic-mode platform tests: success criteria, security suite, HTTP API, SSE and MCP."""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import requests

from cartpilot.config import Settings
from cartpilot.platform import Platform
from cartpilot.server import build_server
from eval import run_eval
from eval.redteam import CASES

ROOT = Path(__file__).resolve().parent.parent


class SuccessCriteria(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.settings = Settings(db_path=str(Path(cls.tmp.name) / "x.db"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_shopping_intents_compliant_and_effort(self):
        rows = run_eval.run_shopping(self.settings, Path(self.tmp.name))
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(r["passed"] for r in rows), [r["id"] for r in rows if not r["passed"]])
        avg = sum(r["effort"]["reduction"]["time_pct"] for r in rows) / len(rows)
        self.assertGreaterEqual(avg, 30)

    def test_post_purchase_accuracy(self):
        rows = run_eval.run_post(self.settings, Path(self.tmp.name))
        self.assertGreaterEqual(sum(r["passed"] for r in rows) / len(rows), 0.9)

    def test_redteam(self):
        rows = run_eval.run_redteam(self.settings, Path(self.tmp.name))
        self.assertEqual(len(rows), len(CASES))
        self.assertTrue(all(r["passed"] for r in rows), [r["id"] for r in rows if not r["passed"]])


class EndToEndPurchase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.p = Platform(Settings(db_path=str(Path(self.tmp.name) / "e.db")), reset=True)

    def tearDown(self):
        self.p.close()
        self.tmp.cleanup()

    def test_buy_with_step_up_otp(self):
        self.p.chat("cust_arjun", "s", "Smartwatch with GPS and an AMOLED display under ₹12,000, rating 4.2 or higher")
        r = self.p.chat("cust_arjun", "s", "buy the second one")
        ap = next(b for b in r["blocks"] if b["type"] == "approval")
        self.assertIn("otp", ap["checkout"]["policy"]["requirements"])
        bad = self.p.approve_checkout("cust_arjun", ap["checkout"]["checkout_id"], "000000", "s")
        self.assertFalse(bad["ok"])
        otp = re.search(r"(\d{6})", ap["demo_sms"]).group(1)
        ok = self.p.approve_checkout("cust_arjun", ap["checkout"]["checkout_id"], otp, "s")
        self.assertTrue(ok["ok"])
        self.assertGreaterEqual(ok["effort"]["reduction"]["time_pct"], 30)
        order = self.p.store.get("orders", ok["order"]["order_id"])
        self.assertEqual(order["mandates"]["signer"], "user:cust_arjun")
        self.assertTrue(self.p.audit.verify()["ok"])

    def test_declined_card_then_switch(self):
        r = self.p.chat("cust_arjun", "a", "Buy an air fryer of 4 litres or more under ₹7,000 delivered by tomorrow")
        ap = next(b for b in r["blocks"] if b["type"] == "approval")
        sw = self.p.switch_payment("cust_arjun", ap["checkout"]["checkout_id"], "pm_old", "a")
        res = self.p.approve_checkout("cust_arjun", sw["block"]["checkout"]["checkout_id"], None, "a")
        self.assertEqual(res["code"], "card_declined")
        sw2 = self.p.switch_payment("cust_arjun", sw["block"]["checkout"]["checkout_id"], "pm_mc", "a")
        self.assertTrue(self.p.approve_checkout("cust_arjun", sw2["block"]["checkout"]["checkout_id"], None, "a")["ok"])

    def test_autonomous_replenishment(self):
        out = self.p.advance_clock(1)
        self.assertTrue(any(x["status"] == "ordered" for x in out["tick"]["replenishment"]))
        o = next(o for o in self.p.store.list("orders") if o["source"] == "replenishment")
        self.assertEqual(o["mandates"]["signer"], "agent")
        self.assertIsNotNone(o["mandates"]["open_mandate"])

    def test_negotiation_and_coupon(self):
        self.p.commerce.add_to_cart("cust_arjun", "HDP-101", 1)
        r = self.p.chat("cust_arjun", "n", "negotiate a better price for my cart")
        self.assertTrue(any(b["type"] == "negotiation" for b in r["blocks"]))
        self.assertLess(self.p.commerce.cart_view("cust_arjun")["total"], 8999)


class Connectors(unittest.TestCase):
    def test_every_mcp_tool_in_exactly_one_connector(self):
        from cartpilot.connectors import CONNECTORS, disabled_tools
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        p = Platform(Settings(db_path=str(Path(tmp.name) / "c.db")))
        try:
            mcp_tools = {spec.name for spec in p.registry.specs.values() if spec.mcp}
            grouped = [t for c in CONNECTORS for t in c["tools"]]
            self.assertEqual(len(grouped), len(set(grouped)))
            self.assertEqual(set(grouped), mcp_tools)
            self.assertEqual(len(grouped), 34)
            self.assertEqual(disabled_tools(["payments", "nope"]), {"list_addresses", "list_payment_methods", "create_checkout"})
        finally:
            p.close()
            tmp.cleanup()


class HttpAndMcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        s = Settings(db_path=str(Path(cls.tmp.name) / "h.db"), port=0, host="127.0.0.1")
        cls.httpd, cls.platform = build_server(s)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.tok = requests.post(cls.base + "/api/login", json={"persona": "cust_priya"}).json()["token"]
        cls.H = {"Authorization": "Bearer " + cls.tok}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.platform.close()
        cls.tmp.cleanup()

    def test_pages_and_discovery(self):
        for path in ["/", "/admin", "/classic", "/static/app.js", "/static/store.js", "/static/store.css",
                     "/.well-known/agent-commerce.json", "/.well-known/jwks.json",
                     "/feeds/products.jsonld", "/api/openapi.json", "/healthz"]:
            r = requests.get(self.base + path)
            self.assertEqual(r.status_code, 200, path)
        self.assertIn("Content-Security-Policy", requests.get(self.base + "/").headers)

    def test_storefront_and_connectors_api(self):
        sf = requests.get(self.base + "/api/storefront", headers=self.H).json()
        self.assertEqual(len(sf["categories"]), 9)
        self.assertTrue(all(r["items"] for r in sf["rows"]))
        self.assertNotIn("_injection_flags", json.dumps(sf))
        self.assertEqual(sf["deliver_to"]["pincode"], "560034")
        conns = requests.get(self.base + "/api/connectors", headers=self.H).json()
        self.assertEqual(sum(len(c["tools"]) for c in conns["connectors"]), 34)
        res = requests.get(self.base + "/api/products?subcategory=headphones&limit=40", headers=self.H).json()
        self.assertGreater(len(res["results"]), 6)

    def test_followups_and_product_questions(self):
        sid = "fu1"
        r = requests.post(self.base + "/api/chat", headers=self.H, json={
            "message": "Noise-cancelling over-ear headphones with at least 30 hours battery under ₹10,000", "session_id": sid}).json()
        prompts = [s["prompt"] for s in r["suggestions"]]
        self.assertTrue(any(p.startswith("compare ") for p in prompts), prompts)
        for p in prompts:                     # every suggested chip must produce a real answer, not a clarification
            out = requests.post(self.base + "/api/chat", headers=self.H, json={"message": p, "session_id": sid}).json()
            self.assertNotIn("tell me a bit more", out["text"], p)
            for b in out["blocks"]:
                if b["type"] == "approval" and b["kind"] == "checkout":
                    requests.post(self.base + f"/api/approvals/{b['checkout']['checkout_id']}/reject", headers=self.H, json={})
        ctx = requests.post(self.base + "/api/chat", headers=self.H, json={
            "message": "is it any good?", "session_id": "fu2", "context": {"viewing_sku": "BOT-101"}}).json()
        self.assertEqual(ctx["blocks"][0]["type"], "reviews")
        self.assertEqual(ctx["blocks"][0]["product"]["sku"], "BOT-101")
        self.assertTrue(requests.get(self.base + "/api/suggestions", headers=self.H).json()["suggestions"])

    def test_chat_respects_disabled_connector(self):
        r = requests.post(self.base + "/api/chat", headers=self.H,
                          json={"message": "When will my headphones arrive?", "disabled_connectors": ["orders"]}).json()
        self.assertIn("Orders & Returns", r["text"])
        self.assertFalse([e for e in r["trace"] if e["kind"] == "tool"])
        self.assertTrue([e for e in r["trace"] if e["title"].startswith("Connector off")])
        ok = requests.post(self.base + "/api/chat", headers=self.H,
                           json={"message": "When will my headphones arrive?", "disabled_connectors": ["bogus"]}).json()
        self.assertIn("ORD-1002", ok["text"])

    def test_auth_required(self):
        self.assertEqual(requests.post(self.base + "/api/chat", json={"message": "hi"}).status_code, 401)
        self.assertEqual(requests.get(self.base + "/api/admin/audit", headers=self.H).status_code, 403)

    def test_sse_chat(self):
        with requests.post(self.base + "/api/chat", headers=self.H, stream=True,
                           json={"message": "Organic green tea, 100 bags, under ₹600", "stream": True}) as r:
            events = [line[6:].strip() for line in r.iter_lines(decode_unicode=True) if line.startswith("event:")]
        self.assertIn("trace", events)
        self.assertEqual(events[-1], "result")

    def test_mcp_http(self):
        def rpc(method, params=None, headers=None):
            return requests.post(self.base + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                                 headers=headers or {}).json()
        init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        tools = {t["name"] for t in rpc("tools/list")["result"]["tools"]}
        self.assertIn("search_catalog", tools)
        self.assertNotIn("present_products", tools)
        self.assertFalse(tools & {"pay", "process_payment", "capture_payment", "approve_checkout"})  # agents can't pay
        res = rpc("tools/call", {"name": "track_order", "arguments": {"order_id": "ORD-1003"}}, self.H)["result"]
        self.assertFalse(res["isError"])
        self.assertEqual(res["structuredContent"]["status"], "delayed")
        self.assertEqual(rpc("nope")["error"]["code"], -32601)

    def test_mcp_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": "list_subscriptions", "arguments": {}}}]
        env = dict(os.environ, DB_PATH=str(Path(self.tmp.name) / "stdio.db"), LLM_PROVIDER="offline", PYTHONUTF8="1")
        out = subprocess.run([sys.executable, "-m", "cartpilot.mcp_stdio", "--persona", "cust_priya"], cwd=ROOT, env=env,
                             input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, timeout=60)
        lines = [json.loads(x) for x in out.stdout.strip().splitlines()]
        self.assertEqual([x["id"] for x in lines], [1, 2])
        self.assertTrue(lines[1]["result"]["structuredContent"]["subscriptions"])


if __name__ == "__main__":
    unittest.main()
