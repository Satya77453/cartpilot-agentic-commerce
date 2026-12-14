"""A scripted, OpenAI-compatible Chat Completions server for testing the LLM code path
(tool-calling loop, structured outputs, retries, grounding) without any cloud cost."""
from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeLLM:
    def __init__(self):
        self.requests: list[dict] = []
        self.mode = "good"          # good | hallucinate | noncompliant | fail
        self.fail_first = 0         # return 429 this many times first
        self._srv = None

    # --------------------------------------------------------------- brain
    def respond(self, body: dict) -> dict:
        msgs = body["messages"]
        system = msgs[0]["content"]
        if body.get("response_format"):
            user = msgs[-1]["content"].lower()
            if "where is" in user or "track" in user:
                steps = [{"agent": "post_purchase", "task": "track the order", "sku": None}]
            else:
                steps = [{"agent": "search", "task": "find products", "sku": None}]
            return self._msg(json.dumps({"steps": steps, "reply": None}))
        tool_msgs = [m for m in msgs if m["role"] == "tool"]
        if "SEARCH & DISCOVERY" in system:
            if not tool_msgs:
                return self._call("search_catalog", {
                    "query": "waterproof running shoes", "subcategory": "running_shoes", "max_price": 4000,
                    "required_attributes": {"waterproof": True, "size": "7"}, "deliver_within_days": 3})
            last = tool_msgs[-1]["content"]
            if "results" in last and "shown" not in last:
                data = json.loads(last.split(">", 1)[1].rsplit("<", 1)[0])
                skus = [r["sku"] for r in data["results"]][:2]
                if self.mode == "noncompliant":
                    skus = ["SHO-103"] + skus       # SHO-103 is over budget
                return self._call("present_products", {"items": [{"sku": s, "reason": "fits"} for s in skus],
                                                       "summary": "waterproof shoes"})
            if self.mode == "hallucinate":
                return self._msg("Great news: the TrailForge Monsoon GTX is just ₹1,234 today!")
            return self._msg("Top pick: TrailForge Monsoon GTX Running Shoes at ₹3,499, arriving soon.")
        if "PRODUCT EXPERT" in system:
            if not tool_msgs:
                sku = re.search(r"\b([A-Z]{3}-\d{3})\b", msgs[-1]["content"]).group(1)
                return self._call("get_reviews", {"sku": sku})
            return self._msg("Buyers mostly love it: it is waterproof and comfortable; a few say it runs small.")
        if "POST-PURCHASE" in system:
            if not tool_msgs:
                return self._call("track_order", {"order_id": "ORD-1003"})
            return self._msg("Order ORD-1003 is delayed by heavy rainfall; new ETA is coming soon.")
        return self._msg("ok")

    @staticmethod
    def _msg(content):
        return {"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 900, "completion_tokens": 60}}

    @staticmethod
    def _call(name, args):
        return {"choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": f"call_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 40}}

    # -------------------------------------------------------------- server
    def start(self) -> int:
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n))
                fake.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                if fake.mode == "fail" or fake.fail_first > 0:
                    fake.fail_first -= 1
                    out, code = b'{"error":{"message":"rate limited"}}', 429
                else:
                    out, code = json.dumps(fake.respond(body)).encode(), 200
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                if code == 429:
                    self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(out)

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        return self._srv.server_address[1]

    def stop(self):
        if self._srv:
            self._srv.shutdown()
