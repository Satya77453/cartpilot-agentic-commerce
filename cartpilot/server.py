"""HTTP server: REST API, Server-Sent Events chat stream, MCP endpoint, agent-ready
discovery documents and the web UI.

Built on the Python standard library (ThreadingHTTPServer) on purpose: the runtime has
only five small third-party dependencies, which keeps the supply-chain surface small and
cold starts fast on Azure App Service F1/B1.

Run:  python -m cartpilot.server        (PORT defaults to 8000)
"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
from collections import defaultdict, deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .commerce.pricing import cod_eligibility
from .commerce.service import CommerceError
from .commerce.reviews import reviews_for
from .config import load_settings
from .platform import Platform
from .studio import BUDGETS, SKILLS, STYLES, TIERS
from .tools.mcp_server import MCPServer
from .trust.identity import AuthError
from .trust.privacy import redact

WEB = Path(__file__).resolve().parent / "web"


def _web_build() -> str:
    """Fingerprint of the storefront files. Pages compare it on every sync and reload themselves after an update."""
    import hashlib
    h = hashlib.sha1()
    for f in sorted(WEB.glob("*")):
        if f.is_file():
            st = f.stat()
            h.update(f"{f.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:10]


WEB_BUILD = _web_build()
for _ext, _type in {".js": "text/javascript", ".css": "text/css", ".html": "text/html",
                    ".json": "application/json", ".svg": "image/svg+xml"}.items():
    mimetypes.add_type(_type, _ext)   # don't trust the Windows registry for these
MAX_BODY = 64 * 1024
log = logging.getLogger("cartpilot.http")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "level": record.levelname, "logger": record.name,
                "msg": redact(record.getMessage())}
        for k in ("path", "status", "ms", "method"):
            if hasattr(record, k):
                data[k] = getattr(record, k)
        if record.exc_info:
            data["exc"] = redact(self.formatException(record.exc_info))[-2000:]
        return json.dumps(data, ensure_ascii=False)


def agent_manifest(platform, base: str) -> dict:
    """Agent-ready discovery document (inspired by ACP/UCP/AP2 conventions)."""
    return {
        "schema_version": "1.0", "name": "CartPilot (synthetic store)",
        "description": "Agent-ready commerce reference implementation: machine-readable catalog, MCP tools, "
                       "merchant-signed checkouts and AP2-style verifiable mandates.",
        "currency": "INR",
        "endpoints": {"mcp": f"{base}/mcp", "catalog_jsonld": f"{base}/feeds/products.jsonld",
                      "acp_checkout": f"{base}/acp/checkout_sessions",
                      "acp_delegate_payment": f"{base}/acp/agentic_commerce/delegate_payment",
                      "openapi": f"{base}/api/openapi.json", "jwks": f"{base}/.well-known/jwks.json"},
        "protocols": {"mcp": "2025-06-18", "acp": "Agentic Checkout Spec 2025-09-12 (checkout_sessions + delegated payment)",
                      "ap2": "AP2-style verifiable mandates"},
        "capabilities": ["product_discovery", "semantic_search", "availability", "inventory_holds", "cart", "budget_ledger",
                         "price_negotiation", "checkout", "acp_checkout", "shopper_memory",
                         "verifiable_mandates", "order_tracking", "returns", "subscriptions"],
        "authentication": {"type": "bearer", "obtain": f"{base}/api/login"},
        "payments": {"model": "AP2-inspired mandates", "signature": "EdDSA (Ed25519) JWS",
                     "human_present": "closed checkout + payment mandate signed on the Trusted Surface",
                     "human_not_present": "agent-signed closed mandates constrained by a shopper-signed open mandate"},
        "policies": {"governance": "cartpilot://policy/governance.yaml",
                     "consent": "Every interactive purchase requires explicit shopper approval",
                     "data": "Synthetic data only"},
    }


def openapi_doc() -> dict:
    paths = {}
    for method, path, summary in ROUTE_DOCS:
        paths.setdefault(path, {})[method.lower()] = {"summary": summary, "responses": {"200": {"description": "OK"}}}
    return {"openapi": "3.0.3", "info": {"title": "CartPilot API", "version": "1.0.0"}, "paths": paths,
            "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}}}


ROUTE_DOCS = [
    ("GET", "/api/personas", "List demo personas"), ("POST", "/api/login", "Sign in as a persona"),
    ("GET", "/api/me", "Current profile"), ("POST", "/api/chat", "Chat with the agents (JSON or SSE stream)"),
    ("GET", "/api/cart", "Current cart"), ("POST", "/api/cart/items", "Add item"), ("DELETE", "/api/cart/items/{sku}", "Remove item"),
    ("GET", "/api/products", "Search catalog (q, subcategory, max_price)"), ("GET", "/api/products/{sku}", "Product detail"),
    ("POST", "/api/approvals/{checkout_id}/approve", "Trusted Surface: approve and sign mandates"),
    ("POST", "/api/approvals/{checkout_id}/reject", "Reject a checkout"),
    ("POST", "/api/approvals/{checkout_id}/switch-payment", "Re-issue checkout with another payment method (incl. pm_cod)"),
    ("POST", "/api/approvals/{checkout_id}/voucher", "Apply or remove a voucher; the merchant re-signs the checkout"),
    ("POST", "/api/approvals/{checkout_id}/negotiate", "Agent-to-agent price negotiation on the open checkout"),
    ("GET", "/api/cart/vouchers", "Vouchers for the cart with savings and eligibility"),
    ("POST", "/api/cart/voucher", "Apply a voucher code to the cart"), ("DELETE", "/api/cart/voucher", "Remove the voucher"),
    ("POST", "/api/subscriptions/{id}/authorize", "Sign an open mandate for a subscription"),
    ("GET", "/api/orders", "Orders"), ("GET", "/api/orders/{id}", "Order detail"), ("GET", "/api/subscriptions", "Subscriptions"),
    ("GET", "/api/notifications", "Proactive notifications"), ("GET", "/api/guardrails", "My guardrails"),
    ("PUT", "/api/guardrails", "Update my guardrails"), ("GET", "/api/metrics", "Business & safety KPIs"),
    ("GET", "/api/admin/escalations", "Human review queue"), ("POST", "/api/admin/escalations/{id}", "Resolve escalation"),
    ("GET", "/api/admin/audit", "Audit ledger"), ("GET", "/api/admin/audit/verify", "Verify hash chain"),
    ("POST", "/api/admin/clock", "Advance simulation clock"), ("POST", "/api/admin/worker/tick", "Run background agents now"),
    ("POST", "/mcp", "Model Context Protocol endpoint"), ("GET", "/.well-known/agent-commerce.json", "Agent manifest"),
    ("GET", "/.well-known/jwks.json", "Public keys for mandate verification"), ("GET", "/feeds/products.jsonld", "JSON-LD catalog"),
]


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            return True


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def make_handler(platform: Platform, mcp: MCPServer):
    chat_limiter = RateLimiter(30)
    market_limiter = RateLimiter(6)
    signup_limiter = RateLimiter(8)
    settings = platform.settings

    class Handler(BaseHTTPRequestHandler):
        server_version = "CartPilot/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # route through structured logging
            pass

        # ---------------------------------------------------------- helpers
        def _headers(self, status: int, ctype: str, length: int | None = None, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-CartPilot-Build", WEB_BUILD)
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            # Product photos come from two public image CDNs (DummyJSON, Amazon); nothing else is allowed.
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data: https://cdn.dummyjson.com https://m.media-amazon.com "
                             "https://images-na.ssl-images-amazon.com; style-src 'self' 'unsafe-inline'; "
                             "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.send_header("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
            origin = self.headers.get("Origin")
            if origin and origin in settings.allowed_origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _json(self, data, status: int = 200, extra: dict | None = None):
            body = json.dumps(data, ensure_ascii=False, default=str).encode()
            self._headers(status, "application/json; charset=utf-8", len(body), extra)
            self.wfile.write(body)

        def _body(self, limit: int = MAX_BODY) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise HttpError(413, "Request body too large")
            if n == 0:
                return {}
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError as exc:
                raise HttpError(400, "Body must be JSON") from exc
            return data if isinstance(data, (dict, list)) else {}

        def _auth(self, required: bool = True, role: str | None = None) -> dict | None:
            h = self.headers.get("Authorization", "")
            tok = h[7:].strip() if h.lower().startswith("bearer ") else ""
            if not tok:
                if required:
                    raise HttpError(401, "Sign in first (POST /api/login)")
                return None
            try:
                claims = platform.identity.verify_token(tok)
            except AuthError as exc:
                raise HttpError(401, str(exc)) from exc
            if role and claims["role"] != role:
                raise HttpError(403, f"Requires role '{role}'")
            return claims

        def _static(self, rel: str):
            path = (WEB / rel).resolve()
            if not str(path).startswith(str(WEB)) or not path.is_file():
                raise HttpError(404, "Not found")
            data = path.read_bytes()
            if path.suffix == ".html":  # stamp asset URLs so a browser can never mix old and new files
                data = data.replace(b"<head>", b'<head>\n  <meta name="cp-build" content="' + WEB_BUILD.encode() + b'">', 1)
                data = re.sub(rb'(/static/[\w.-]+\.(?:js|css))"', rb'\1?v=' + WEB_BUILD.encode() + rb'"', data)
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if path.suffix == ".js":  # Windows registry can map .js to text/plain, which nosniff would block
                ctype = "application/javascript"
            elif path.suffix == ".css":
                ctype = "text/css"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            self._headers(200, ctype, len(data), {"Cache-Control": "no-cache"})
            self.wfile.write(data)

        def _media(self, name: str):
            from .data.media import EXTS, media_dir
            root = media_dir()
            path = (root / name).resolve()
            if path.parent != root or path.suffix.lower() not in EXTS or not path.is_file():
                raise HttpError(404, "Not found")
            data = path.read_bytes()
            self._headers(200, mimetypes.guess_type(str(path))[0] or "image/jpeg", len(data), {"Cache-Control": "max-age=86400"})
            self.wfile.write(data)

        def _base(self) -> str:
            host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or f"localhost:{settings.port}"
            proto = self.headers.get("X-Forwarded-Proto") or ("https" if "azurewebsites" in host else "http")
            return f"{proto}://{host}"

        # ---------------------------------------------------------- dispatch
        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._dispatch("PUT")

        def do_DELETE(self):
            self._dispatch("DELETE")

        def do_OPTIONS(self):
            self._headers(204, "text/plain", 0, {"Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
                                                 "Access-Control-Allow-Headers": "Authorization, Content-Type"})

        def _dispatch(self, method: str):
            t0 = time.time()
            url = urlparse(self.path)
            path, query = url.path.rstrip("/") or "/", parse_qs(url.query)
            status = 200
            try:
                self._route(method, path, query)
            except HttpError as e:
                status = e.status
                self._json({"error": e.message}, e.status)
            except CommerceError as e:
                status = 400
                self._json({"error": e.message, "code": e.code}, 400)
            except (BrokenPipeError, ConnectionResetError):
                status = 499
            except Exception:
                status = 500
                log.error("Unhandled error on %s %s", method, path, exc_info=True)
                try:
                    self._json({"error": "Internal server error"}, 500)
                except Exception:
                    pass
            finally:
                if not path.startswith("/static") and not (path.endswith("/sync") and status == 200):
                    log.info("%s %s", method, path, extra={"path": path, "status": status, "method": method,
                                                          "ms": int((time.time() - t0) * 1000)})

        def _route(self, method: str, path: str, q: dict):
            P = platform
            # ---------------- pages & static
            if method == "GET" and path in ("/", "/index.html"):
                return self._static("index.html")
            if method == "GET" and path in ("/admin", "/admin.html"):
                return self._static("admin.html")
            if method == "GET" and path in ("/classic", "/classic.html"):
                return self._static("classic.html")
            if method == "GET" and path.startswith("/media/"):
                return self._media(path[len("/media/"):])
            if method == "GET" and path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if method == "GET" and path == "/healthz":
                return self._json({"status": "ok", "llm": settings.model_label, "time": P.clock.now().isoformat()})
            # ---------------- agent-ready discovery
            if method == "GET" and path == "/.well-known/agent-commerce.json":
                return self._json(agent_manifest(P, self._base()))
            if method == "GET" and path == "/.well-known/jwks.json":
                return self._json(P.mandates.jwks([c["id"] for c in P.store.list("customers")]))
            if method == "GET" and path == "/feeds/products.jsonld":
                return self._json(P.catalog.jsonld_feed(self._base()))
            if method == "GET" and path == "/api/openapi.json":
                return self._json(openapi_doc())
            # ---------------- MCP
            if path == "/mcp":
                return self._mcp(method)
            # ---------------- auth
            if method == "GET" and path == "/api/personas":
                return self._json({"personas": P.personas(), "model": settings.model_label,
                                   "llm_available": P.llm.available, "demo_mode": settings.demo_mode})
            if method == "POST" and path == "/api/login":
                return self._json(P.login(self._body().get("persona", "")))
            if method == "POST" and path == "/api/signup":
                if not signup_limiter.allow(self.client_address[0]):
                    raise HttpError(429, "Too many sign-ups from this computer - please wait a minute.")
                user = P.studio.create_user(self._body(), created_by="self")
                return self._json(P.login(user["id"]))
            claims = self._auth(required=True)
            cid = claims["sub"]
            if path.startswith("/api/admin"):
                if claims["role"] != "admin":
                    raise HttpError(403, "Admin role required")
                return self._admin(method, path, q, claims)
            if method == "GET" and path == "/api/me":
                return self._json(P.profile(cid))
            if method == "GET" and path == "/api/sync":
                return self._json(P.sync_state(cid))
            if method == "POST" and path == "/api/market":
                from .amazon import search
                data = self._body()
                if not market_limiter.allow(cid):
                    raise HttpError(429, "Please wait a minute before refreshing offers.")
                return self._json(search(data.get("sub"), data.get("cap")))
            if method == "POST" and path == "/api/live/plan":
                from .live_plan import propose
                b = self._body()
                sess = P.store.get("sessions", str(b.get("session_id") or "")) if b.get("session_id") else None
                if sess and sess.get("customer_id") != cid:
                    sess = None
                return self._json(propose(P, cid, str(b.get("message") or "")[:500], sess))
            if method == "POST" and path == "/api/chat":
                return self._chat(cid)
            if method == "GET" and path == "/api/cart":
                return self._json(P.commerce.cart_view(cid))
            if method == "POST" and path == "/api/cart/items":
                b = self._body()
                return self._json(P.commerce.add_to_cart(cid, b.get("sku", ""), b.get("qty", 1)))
            if m := re.fullmatch(r"/api/cart/items/([A-Za-z0-9-]+)", path):
                if method == "DELETE":
                    return self._json(P.commerce.remove_from_cart(cid, m.group(1)))
                if method == "PUT":
                    return self._json(P.commerce.update_cart_item(cid, m.group(1), self._body().get("qty", 1)))
            if method == "POST" and path == "/api/cart/budget":
                return self._json(P.commerce.set_budget(cid, self._body().get("amount")))
            if method == "GET" and path == "/api/cart/budget/swaps":
                return self._json(P.commerce.budget_swaps(cid))
            if method == "POST" and path == "/api/cart/swap":
                b = self._body()
                return self._json(P.commerce.swap_item(cid, b.get("from_sku", ""), b.get("to_sku", "")))
            if path == "/api/memory":
                if method == "GET":
                    return self._json({"memory": P.memory.items(cid)})
                if method == "POST":
                    return self._json(P.memory.remember(cid, str(self._body().get("statement") or ""), source="account page"))
            if m := re.fullmatch(r"/api/memory/(mem_[0-9a-f]{8})", path):
                if method == "DELETE":
                    return self._json(P.memory.forget(cid, m.group(1)))
            if path.startswith("/acp/"):
                return self._acp(method, path, cid)
            if method == "GET" and path == "/api/cart/vouchers":
                return self._json({"vouchers": P.commerce.vouchers(cid)})
            if path == "/api/cart/voucher":
                if method == "DELETE":
                    return self._json(P.commerce.remove_coupon(cid))
                if method == "POST":
                    return self._json(P.commerce.apply_coupon(cid, str(self._body().get("code") or "")))
            if method == "GET" and path == "/api/products":
                qtext = (q.get("q") or [""])[0][:200]
                c = {"subcategory": (q.get("subcategory") or [None])[0],
                     "max_price": float(q["max_price"][0]) if q.get("max_price") else None}
                try:
                    limit = max(1, min(120, int((q.get("limit") or ["12"])[0])))
                except ValueError:
                    limit = 12
                sort = (q.get("sort") or ["relevance"])[0]
                if sort in ("discount", "popular"):
                    res = P.catalog.search(qtext, c, P.commerce.customer(cid), limit=5000, sort="relevance")
                    key = (lambda r: r["price"] / max(r["mrp"], 1)) if sort == "discount" else (lambda r: -r["reviews"])
                    ranked = sorted((r for r in res["results"] if r.get("in_stock") and r["rating"] >= 3.8), key=key)
                    res["results"] = P.diverse(ranked, limit, per_sub=4, max_accessories=max(2, limit // 8))
                else:
                    res = P.catalog.search(qtext, c, P.commerce.customer(cid), limit=limit,
                                           sort=sort if sort in ("relevance", "price_asc", "rating") else "relevance",
                                           include_out_of_stock=(q.get("all") or ["0"])[0] == "1")
                for r in res.get("results", []):
                    r.pop("_injection_flags", None)
                return self._json(res)
            if path.startswith("/api/recs/"):
                R = P.recs
                if method == "GET" and path == "/api/recs/cart":
                    extra = [x for x in (q.get("skus") or [""])[0].upper().split(",") if x]
                    return self._json(R.for_cart(cid, extra))
                if method == "GET" and path == "/api/recs/next":
                    return self._json(R.next_buy(cid))
                if method == "GET" and path == "/api/recs/dna":
                    return self._json(R.dna(cid))
                if m := re.fullmatch(r"/api/recs/product/([A-Za-z0-9-]+)", path):
                    return self._json(R.for_product(m.group(1).upper(), cid))
                raise HttpError(404, "Not found")
            if method == "POST" and path == "/api/recommendations":
                from .commerce.discovery import recommend
                data = self._body()
                return self._json(recommend(P,cid,data.get("viewed",[]),data.get("saved",[]),data.get("mode")))
            if method == "GET" and path == "/api/storefront":
                return self._json(P.storefront(cid))
            if method == "GET" and path == "/api/suggestions":
                return self._json({"suggestions": P.suggestions(cid)})
            if method == "POST" and path == "/api/suggestions":
                b = self._body()
                return self._json({"suggestions": P.suggestions(cid, b.get("page"), b.get("session_id"))})
            if method == "GET" and path == "/api/connectors":
                return self._json(P.connector_catalog())
            if method == "GET" and path == "/api/agents":
                return self._json({"agents": P.studio.agents_for(cid)})
            if method == "POST" and path == "/api/compare":
                return self._json(P.compare(cid, [str(x) for x in (self._body().get("skus") or [])][:4]))
            if m := re.fullmatch(r"/api/products/([A-Za-z0-9-]+)/reviews", path):
                prod = P.catalog.get(m.group(1))
                if not prod:
                    raise HttpError(404, "Unknown product")
                data = reviews_for(prod, P.clock.today())
                prefs = ((P.store.get("customers", cid) or {}).get("preferences") or {}) if cid else {}
                if prefs.get("critical_reviews_first") and isinstance(data, dict):
                    data["highlights"] = sorted(data.get("highlights") or [], key=lambda r: r.get("stars") or 5)
                    data["critical_first"] = True
                    low = [r for r in data["highlights"] if (r.get("stars") or 5) <= 3]
                    data["memory_note"] = (f"Critical reviews first ({len(low)} rated 3★ or lower) - you asked me to remember that." if low
                                           else "You asked for critical reviews first: none of this product's written reviews are below 4★. "
                                                "Its main complaints are listed under 'Some mention'.")
                return self._json(data)
            if m := re.fullmatch(r"/api/products/([A-Za-z0-9-]+)", path):
                prod = P.catalog.get(m.group(1))
                if not prod:
                    raise HttpError(404, "Unknown product")
                view = P.catalog.public(prod, full=True)
                view.pop("_injection_flags", None)
                view["vouchers"] = P.commerce.product_vouchers(cid, prod["sku"])
                view["cod"] = dict(zip(("available", "reason"), cod_eligibility(prod)))
                return self._json(view)
            if method == "GET" and (m := re.fullmatch(r"/api/approvals/([a-z0-9_]+)", path)):
                return self._json(P.approval_block(cid, {"type": "checkout", "checkout_id": m.group(1)}))
            if method == "GET" and path == "/api/addresses":
                return self._json({"addresses": P.commerce.address_book(cid)})
            if method == "POST" and path == "/api/addresses":
                return self._json({"addresses": P.commerce.add_address(cid, self._body())})
            if m := re.fullmatch(r"/api/addresses/([A-Za-z0-9_-]+)(/default)?", path):
                if method == "POST" and m.group(2):
                    return self._json({"addresses": P.commerce.set_default_address(cid, m.group(1))})
                if method == "PUT":
                    return self._json({"addresses": P.commerce.update_address(cid, m.group(1), self._body())})
                if method == "DELETE":
                    return self._json({"addresses": P.commerce.delete_address(cid, m.group(1))})
            if m := re.fullmatch(r"/api/approvals/([a-z0-9_]+)/(voucher|negotiate)", path):
                b = self._body()
                if m.group(2) == "voucher":
                    return self._json(P.checkout_voucher(cid, m.group(1), b.get("code"), b.get("session_id")))
                return self._json(P.negotiate_checkout(cid, m.group(1), b.get("session_id")))
            if m := re.fullmatch(r"/api/approvals/([a-z0-9_]+)/(approve|reject|switch-payment|switch-address)", path):
                b = self._body()
                if m.group(2) == "switch-address":
                    return self._json(P.switch_address(cid, m.group(1), b.get("address_id", ""), b.get("session_id")))
                if m.group(2) == "approve":
                    return self._json(P.approve_checkout(cid, m.group(1), b.get("otp"), b.get("session_id")))
                if m.group(2) == "reject":
                    return self._json(P.reject_checkout(cid, m.group(1), b.get("session_id")))
                return self._json(P.switch_payment(cid, m.group(1), b.get("payment_method_id", ""), b.get("session_id")))
            if m := re.fullmatch(r"/api/subscriptions/([A-Za-z0-9-]+)/authorize", path):
                return self._json(P.authorize_subscription(cid, m.group(1), self._body().get("session_id")))
            if method == "GET" and path == "/api/orders":
                return self._json({"orders": P.with_thumbs(P.commerce.list_orders(cid, limit=20))})
            if m := re.fullmatch(r"/api/orders/([A-Za-z0-9-]+)", path):
                return self._json(P.with_thumbs([P.commerce.get_order(cid, m.group(1))])[0])
            if method == "GET" and path == "/api/subscriptions":
                return self._json({"subscriptions": P.commerce.list_subscriptions(cid)})
            if method == "GET" and path == "/api/notifications":
                return self._json({"notifications": P.commerce.notifications(cid)})
            if path == "/api/guardrails":
                if method == "PUT":
                    return self._json({"guardrails": P.update_guardrails(cid, self._body())})
                return self._json({"guardrails": P.commerce.customer(cid).get("guardrails", {})})
            if method == "GET" and path == "/api/metrics":
                return self._json(P.metrics())
            raise HttpError(404, "Not found")

        def _chat(self, cid: str):
            if not chat_limiter.allow(cid):
                raise HttpError(429, "Too many messages - please wait a moment (cost guardrail).")
            b = self._body()
            msg, sid = str(b.get("message", "")), b.get("session_id")
            off = b.get("disabled_connectors") if isinstance(b.get("disabled_connectors"), list) else None
            context = b.get("context") if isinstance(b.get("context"), dict) else None
            agent_id = str(b.get("agent_id") or "")[:20] or None
            if not msg.strip():
                raise HttpError(400, "Empty message")
            if not b.get("stream"):
                return self._json(platform.chat(cid, sid, msg, disabled_connectors=off, context=context,
                                                agent_id=agent_id))
            self._headers(200, "text/event-stream; charset=utf-8", None,
                          {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "close"})
            self.close_connection = True
            lock = threading.Lock()

            def send(event: str, data: dict):
                payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n".encode()
                with lock:
                    self.wfile.write(payload)
                    self.wfile.flush()

            try:
                result = platform.chat(cid, sid, msg, emit=lambda ev: send("trace", ev["event"]), disabled_connectors=off,
                                       context=context, agent_id=agent_id)
                send("result", result)
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception:
                log.error("chat failed", exc_info=True)
                send("error", {"error": "The agents hit an error. Please try again."})

        def _mcp(self, method: str):
            origin = self.headers.get("Origin")
            if origin and origin not in settings.allowed_origins and not origin.endswith(self.headers.get("Host", "#")):
                raise HttpError(403, "Origin not allowed")
            if method != "POST":
                self._headers(405, "text/plain", 0, {"Allow": "POST"})
                return
            claims = self._auth(required=False)
            msg = self._body()
            cid = claims["sub"] if claims and claims["role"] == "shopper" else None
            if isinstance(msg, list):
                out = [r for r in (mcp.handle(m, cid) for m in msg) if r is not None]
                return self._json(out) if out else self._headers(202, "text/plain", 0)
            out = mcp.handle(msg, cid)
            if out is None:
                return self._headers(202, "text/plain", 0)
            extra = {"Mcp-Session-Id": "cartpilot"} if msg.get("method") == "initialize" else None
            return self._json(out, extra=extra)

        def _acp(self, method: str, path: str, cid: str):
            """Agentic Commerce Protocol endpoints (external agents). Errors use the spec's error shape."""
            from .acp import ACPError, ACPMerchant
            acp = ACPMerchant(P)
            agent = (self.headers.get("User-Agent") or "external-agent")[:60]
            hdr = {k: self.headers.get(k) for k in ("Idempotency-Key", "Request-Id") if self.headers.get(k)}
            hdr["API-Version"] = "2025-09-12"
            try:
                body = self._body() if method == "POST" else {}
                key = self.headers.get("Idempotency-Key")
                if method == "POST" and path == "/acp/checkout_sessions":
                    status, res = acp.idempotent(key, {"p": path, **body}, lambda: acp.create(cid, body, self._base(), agent))
                elif method == "POST" and path == "/acp/agentic_commerce/delegate_payment":
                    status, res = acp.idempotent(key, {"p": path, **body}, lambda: acp.delegate_payment(cid, body))
                elif m := re.fullmatch(r"/acp/checkout_sessions/(cs_[0-9a-f]{16})(/complete|/cancel)?", path):
                    sid, action = m.group(1), m.group(2)
                    if method == "GET" and not action:
                        status, res = acp.get(cid, sid)
                    elif method == "POST" and not action:
                        status, res = acp.idempotent(key, {"p": path, **body}, lambda: acp.update(cid, sid, body, agent))
                    elif method == "POST" and action == "/complete":
                        status, res = acp.idempotent(key, {"p": path, **body}, lambda: acp.complete(cid, sid, body, agent))
                    elif method == "POST" and action == "/cancel":
                        status, res = acp.cancel(cid, sid, agent)
                    else:
                        raise ACPError(405, "invalid", "Method not allowed.")
                else:
                    raise ACPError(404, "not_found", "Unknown ACP endpoint.")
            except ACPError as e:
                status, res = e.status, e.body()
            return self._json(res, status, hdr)

        def _admin(self, method: str, path: str, q: dict, claims: dict):
            P = platform
            if method == "GET" and path == "/api/admin/escalations":
                rows = sorted(P.store.list("escalations"), key=lambda e: e["created_at"], reverse=True)
                return self._json({"escalations": rows})
            if m := re.fullmatch(r"/api/admin/escalations/([A-Z0-9-]+)", path):
                b = self._body()
                return self._json(P.commerce.resolve_escalation(m.group(1), b.get("decision", "reject"), claims["sub"],
                                                                b.get("note", "")))
            if method == "GET" and path == "/api/admin/audit":
                return self._json({"entries": P.audit.recent(int((q.get("limit") or ["100"])[0]))})
            if method == "GET" and path == "/api/admin/audit/verify":
                return self._json(P.audit.verify())
            if method == "GET" and path == "/api/admin/policy":
                return self._json(P.guardian.policy)
            if method == "POST" and path == "/api/admin/clock":
                return self._json(P.advance_clock(float(self._body().get("days", 1))))
            if method == "POST" and path == "/api/admin/worker/tick":
                return self._json(P.worker_tick())
            if method == "GET" and path == "/api/admin/metrics":
                return self._json(P.metrics())
            if method == "GET" and path == "/api/admin/overview":
                return self._json(P.admin_overview())
            if method == "GET" and path == "/api/admin/sync":
                return self._json(P.admin_sync())
            actor = claims["sub"]
            st = P.studio
            # ---- users
            if path == "/api/admin/users":
                if method == "GET":
                    return self._json({"users": st.users(), "styles": {k: v["label"] for k, v in STYLES.items()},
                                       "budgets": list(BUDGETS), "tiers": TIERS})
                if method == "POST":
                    new = st.create_user(self._body(), actor)
                    return self._json(next(u for u in st.users() if u["id"] == new["id"]))
            if m := re.fullmatch(r"/api/admin/users/([a-z0-9_]+)", path):
                if method == "PUT":
                    return self._json(st.update_user(m.group(1), self._body(), actor))
                if method == "DELETE":
                    return self._json(st.delete_user(m.group(1), actor))
            # ---- agents
            if path == "/api/admin/agents":
                if method == "GET":
                    tools = {sk: [{"name": t, "title": P.registry.specs[t].title, "writes": not P.registry.specs[t].read_only}
                                  for t in P.guardian.tool_scope(sk) if t in P.registry.specs] for sk in SKILLS}
                    return self._json({"agents": st.agents(), "skills": SKILLS, "tools": tools,
                                       "departments": P.departments(), "usage": st.agent_usage()})
                if method == "POST":
                    return self._json(st.save_agent(self._body(), actor))
            if m := re.fullmatch(r"/api/admin/agents/([a-z0-9_]+)", path):
                if method == "PUT":
                    return self._json(st.save_agent(self._body(), actor, m.group(1)))
                if method == "DELETE":
                    return self._json(st.delete_agent(m.group(1), actor))
            # ---- policies
            if path == "/api/admin/policies":
                if method == "GET":
                    return self._json({**st.policies(), "departments": P.departments()})
                if method == "POST":
                    return self._json(st.save_rule(self._body(), actor))
            if method == "PUT" and path == "/api/admin/policies/settings":
                return self._json({"settings": st.save_settings(self._body(), actor)})
            if method == "POST" and path == "/api/admin/policies/simulate":
                return self._json(st.simulate(self._body()))
            if m := re.fullmatch(r"/api/admin/policies/([a-z0-9_]+)", path):
                if method == "PUT":
                    return self._json(st.save_rule(self._body(), actor, m.group(1)))
                if method == "DELETE":
                    return self._json(st.delete_rule(m.group(1), actor))
            if path.startswith("/api/admin/inventory"):
                from .inventory import Inventory, InventoryError
                inv = Inventory(P)
                try:
                    if method == "GET" and path == "/api/admin/inventory":
                        g = lambda k: (q.get(k) or [""])[0]  # noqa: E731
                        return self._json(inv.list(g("q"), g("sub"), g("status")))
                    if method == "GET" and path == "/api/admin/inventory/plan":
                        return self._json({"plan": inv.plan((q.get("sub") or [""])[0])})
                    b = self._body() if method in ("POST", "PUT") else {}
                    if method == "POST" and path == "/api/admin/inventory/plan":
                        return self._json(inv.apply_plan(b.get("items") or [], actor))
                    if method == "POST" and path == "/api/admin/inventory/bulk":
                        return self._json(inv.bulk(b.get("sub", ""), b.get("warehouse", "BLR"), int(b.get("units", 0)), actor))
                    if m := re.fullmatch(r"/api/admin/inventory/([A-Za-z0-9-]+)/stock", path):
                        return self._json(inv.adjust(m.group(1).upper(), b.get("warehouse", "BLR"), int(b.get("units", 0)),
                                                     actor, b.get("mode", "add")))
                    if m := re.fullmatch(r"/api/admin/inventory/([A-Za-z0-9-]+)/price", path):
                        return self._json(inv.price(m.group(1).upper(), b.get("price"), b.get("mrp"), actor))
                except (InventoryError, TypeError, ValueError) as e:
                    raise HttpError(400, str(e))
            if path.startswith("/api/admin/holds"):
                H = P.commerce.holds
                if method == "GET" and path == "/api/admin/holds":
                    return self._json({"holds": H.active(), "ttl_minutes": 10})
                if method == "POST" and path == "/api/admin/holds/race":
                    b = self._body()
                    prod = P.catalog.get(str(b.get("sku") or "")) or max(
                        (p for p in P.catalog.products.values() if p.get("image") and sum(p["stock"].values()) > 0),
                        key=lambda p: p["review_count"])
                    return self._json(H.race(prod, int(b.get("buyers") or 8)))
                if m := re.fullmatch(r"/api/admin/holds/([A-Za-z0-9_]+)/release", path):
                    ok = H.release(m.group(1), "released_by_admin")
                    P.audit.record(actor, "hold.admin_release", {"ref": m.group(1)})
                    return self._json({"ok": ok})
            if path.startswith("/api/admin/listing"):
                from .listing import ListingStudio
                L = ListingStudio(P)
                if method == "POST" and path == "/api/admin/listing/draft":
                    b = self._body(limit=4 * 1024 * 1024)
                    return self._json(L.draft(str(b.get("image") or ""), b.get("mime") or "image/jpeg",
                                              str(b.get("filename") or "")[:120], str(b.get("hint") or "")[:200]))
                if method == "POST" and path == "/api/admin/listing/publish":
                    return self._json(L.publish(self._body(), actor))
            if method == "GET" and path == "/api/admin/semantic":
                Sx = P.catalog.semantic
                text = (q.get("q") or [""])[0][:200]
                out = {"stats": Sx.stats, "ready": Sx.ready}
                if text:
                    from .commerce.semantic import understand
                    res = P.catalog.search(text, {}, None, limit=6)
                    words = [w for w in __import__("cartpilot.commerce.catalog", fromlist=["tokenize"]).tokenize(text)][:4]
                    out.update({"query": text, "understood": understand(text), "semantic": res.get("semantic"),
                                "results": res["results"], "neighbours": {w: Sx.neighbours(w, 6) for w in words}})
                return self._json(out)
            if path.startswith("/api/admin/acp"):
                from .acp import ACPError, ACPMerchant
                A = ACPMerchant(P)
                if method == "GET" and path == "/api/admin/acp":
                    return self._json(A.overview())
                if method == "POST" and path == "/api/admin/acp/demo":
                    b = self._body()
                    try:
                        return self._json(A.demo(str(b.get("customer") or "cust_priya"), str(b.get("sku") or ""),
                                                 max(1, int(b.get("qty") or 1)), bool(b.get("express")), self._base()))
                    except ACPError as e:
                        raise HttpError(e.status, e.message)
            if path.startswith("/api/admin/ml"):
                R = P.recs
                if method == "GET" and path == "/api/admin/ml":
                    return self._json(R.lab())
                if method == "POST" and path == "/api/admin/ml/retrain":
                    R.ready = False
                    R.train()
                    P.audit.record(actor, "ml.retrain", {"seconds": R.stats["seconds"], "real_orders": R.stats["real_orders"]})
                    return self._json(R.lab())
                if method == "POST" and path == "/api/admin/ml/try":
                    skus = [str(x).upper() for x in (self._body().get("skus") or [])][:6]
                    return self._json(R.for_skus(skus))
            if method == "GET" and path == "/api/admin/catalog":
                return self._json({"departments": P.departments(), "info": P.catalog_info})
            raise HttpError(404, "Not found")

    return Handler


def start_worker(platform: Platform, interval: int) -> threading.Thread:
    def loop():
        while True:
            time.sleep(max(10, interval))
            try:
                platform.worker_tick()
            except Exception:
                log.error("worker tick failed", exc_info=True)
    t = threading.Thread(target=loop, name="cartpilot-worker", daemon=True)
    t.start()
    return t


def build_server(settings=None, platform: Platform | None = None) -> tuple[ThreadingHTTPServer, Platform]:
    settings = settings or load_settings()
    platform = platform or Platform(settings)
    httpd = ThreadingHTTPServer((settings.host, settings.port), make_handler(platform, MCPServer(platform)))
    httpd.daemon_threads = True
    # Train the recommendation models in the background so the first page view does not wait for them.
    threading.Thread(target=lambda: _warm_recs(platform), name="cartpilot-ml", daemon=True).start()
    return httpd, platform


def _warm_recs(platform: Platform) -> None:
    try:
        st = platform.recs.ensure().stats
        log.info("ML recommenders trained in %ss on %s sessions (%s real orders)", st["seconds"], st["sessions"], st["real_orders"])
    except Exception:
        log.error("ML recommender training failed - the store keeps working without it", exc_info=True)


def _log_config_diagnostics(settings) -> None:
    """Explain at startup which .env was read and, if the LLM is off, why. Never logs secret values."""
    from .config import DOTENV_INFO
    if DOTENV_INFO.get("found"):
        log.info(".env loaded from %s", DOTENV_INFO["path"])
    else:
        log.warning("No .env found at %s - using environment variables and defaults", DOTENV_INFO.get("path"))
    if DOTENV_INFO.get("duplicates"):
        log.warning(".env sets these keys more than once (the last one wins): %s", ", ".join(DOTENV_INFO["duplicates"]))
    if DOTENV_INFO.get("env_overrides"):
        log.warning("These variables are already set in your shell/system and override .env: %s",
                    ", ".join(DOTENV_INFO["env_overrides"]))
    if settings.llm_provider == "offline":
        log.warning("LLM is OFF: %s", settings.llm_note)
    elif settings.llm_provider == "azure":
        log.info("LLM: Azure OpenAI deployment=%s endpoint=%s key=%s", settings.azure_deployment,
                 settings.azure_endpoint, "entra" if settings.azure_use_entra else f"set ({len(settings.azure_api_key)} chars)")


def main() -> None:
    settings = load_settings()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if settings.log_json else logging.Formatter("%(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        try:  # optional SDK (azure-monitor-opentelemetry) sends logs/traces to Application Insights
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(logger_name="cartpilot")
            log.info("Application Insights telemetry enabled")
        except ImportError:
            log.info("Application Insights SDK not installed; console logs flow to Log Analytics via diagnostic settings")
    try:
        httpd, platform = build_server(settings)
    except Exception:
        traceback.print_exc()
        raise
    start_worker(platform, settings.worker_interval_s)
    _log_config_diagnostics(settings)
    log.info("CartPilot listening on http://%s:%s (%s)", settings.host, settings.port, settings.model_label)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
