"""Model Context Protocol (MCP) server for CartPilot's commerce tools.

Implements the JSON-RPC 2.0 methods an MCP client needs - initialize, ping,
tools/list, tools/call, resources/list, resources/read, prompts/list, prompts/get -
over two transports:

* Streamable HTTP (POST /mcp, JSON responses) - mounted by cartpilot.server
* stdio (newline-delimited JSON) - ``python -m cartpilot.mcp_stdio --persona cust_priya``

Any MCP-capable agent (VS Code, Claude Desktop, MCP Inspector, other agent frameworks)
can therefore discover and use the store - the "agent-ready commerce" reusable IP.
Payments are deliberately NOT exposed as a tool: they require a shopper-signed mandate.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from .registry import ToolContext

log = logging.getLogger("cartpilot.mcp")

SUPPORTED_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
SERVER_INFO = {"name": "cartpilot-commerce", "title": "CartPilot agent-ready commerce", "version": "1.0.0"}
INSTRUCTIONS = (
    "CartPilot exposes a synthetic store. Use search_catalog with structured constraints, manage the cart, and "
    "create_checkout to obtain a merchant-signed checkout plus a governance policy decision. Payment requires the "
    "shopper's approval on CartPilot's Trusted Surface; no tool can charge a payment method."
)


class MCPError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class MCPServer:
    def __init__(self, platform):
        self.p = platform

    # ------------------------------------------------------------ resources
    def _resources(self) -> list[dict]:
        return [
            {"uri": "cartpilot://catalog/products.jsonld", "name": "catalog", "title": "Product catalog (schema.org JSON-LD)",
             "mimeType": "application/ld+json"},
            {"uri": "cartpilot://policy/governance.yaml", "name": "policy", "title": "Governance policy (spending, consent, scopes)",
             "mimeType": "application/yaml"},
            {"uri": "cartpilot://manifest/agent-commerce.json", "name": "manifest", "title": "Agent commerce manifest",
             "mimeType": "application/json"},
        ]

    def _read(self, uri: str) -> dict:
        if uri == "cartpilot://catalog/products.jsonld":
            text, mime = json.dumps(self.p.catalog.jsonld_feed()), "application/ld+json"
        elif uri == "cartpilot://policy/governance.yaml":
            text, mime = Path(self.p.settings.policy_path).read_text(encoding="utf-8"), "application/yaml"
        elif uri == "cartpilot://manifest/agent-commerce.json":
            from ..server import agent_manifest  # late import avoids a cycle
            text, mime = json.dumps(agent_manifest(self.p, "")), "application/json"
        else:
            raise MCPError(-32002, f"Resource not found: {uri}")
        return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}

    # -------------------------------------------------------------- prompts
    PROMPTS = [{"name": "shop_for", "title": "Shop for something",
                "description": "Find verified products that satisfy a shopper's constraints.",
                "arguments": [{"name": "need", "description": "What the shopper needs, with constraints", "required": True}]}]

    def _prompt(self, name: str, args: dict) -> dict:
        if name != "shop_for":
            raise MCPError(-32602, f"Unknown prompt {name}")
        need = (args or {}).get("need", "")
        return {"description": "Shop with CartPilot tools", "messages": [{"role": "user", "content": {
            "type": "text", "text": f"Use search_catalog with structured constraints to find products for: {need}. "
                                    "Recommend at most three, citing price, rating and delivery date from tool results."}}]}

    # ------------------------------------------------------------- dispatch
    def handle(self, msg: dict, customer_id: str | None) -> dict | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if "method" not in msg:        # a response from the client: nothing to do
            return None
        if mid is None:                # notification (e.g. notifications/initialized)
            return None
        try:
            if method == "initialize":
                wanted = params.get("protocolVersion")
                version = wanted if wanted in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
                result = {"protocolVersion": version, "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS,
                          "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False,
                                                                                         "subscribe": False},
                                           "prompts": {"listChanged": False}}}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.p.registry.mcp_tools()}
            elif method == "tools/call":
                result = self._call(params, customer_id)
            elif method == "resources/list":
                result = {"resources": self._resources()}
            elif method == "resources/read":
                result = self._read(params.get("uri", ""))
            elif method == "prompts/list":
                result = {"prompts": self.PROMPTS}
            elif method == "prompts/get":
                result = self._prompt(params.get("name", ""), params.get("arguments") or {})
            else:
                raise MCPError(-32601, f"Method not found: {method}")
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except MCPError as e:
            return self._error(mid, e.code, e.message)
        except Exception as e:  # never leak internals
            log.exception("MCP internal error")
            return self._error(mid, -32603, f"Internal error: {e.__class__.__name__}")

    def _call(self, params: dict, customer_id: str | None) -> dict:
        name = params.get("name", "")
        spec = self.p.registry.specs.get(name)
        if not spec or not spec.mcp:
            raise MCPError(-32602, f"Unknown tool: {name}")
        if not customer_id:
            return {"content": [{"type": "text", "text": "Authentication required: send 'Authorization: Bearer <token>' "
                                                         "obtained from POST /api/login."}], "isError": True}
        args = params.get("arguments") or {}
        ok, why = self.p.guardian.authorize_tool_external(name, args)
        if not ok:
            return {"content": [{"type": "text", "text": why}], "isError": True}
        result = self.p.registry.call(name, args, ToolContext(customer_id=customer_id, session={}))
        self.p.audit.record(f"mcp:{customer_id}", "mcp.tool_call", {"tool": name, "ok": "error" not in result})
        self.p.store.kv_incr("metric.mcp_calls")
        return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}],
                "structuredContent": json.loads(json.dumps(result, default=str)), "isError": "error" in result}

    @staticmethod
    def _error(mid, code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}
