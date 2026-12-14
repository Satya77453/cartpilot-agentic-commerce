"""MCP stdio transport: ``python -m cartpilot.mcp_stdio --persona cust_priya``

Example client configuration (VS Code ``.vscode/mcp.json``)::

    {"servers": {"cartpilot": {"type": "stdio", "command": "python",
                               "args": ["-m", "cartpilot.mcp_stdio", "--persona", "cust_priya"]}}}
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_settings
from .platform import Platform
from .tools.mcp_server import MCPServer


def main() -> None:
    ap = argparse.ArgumentParser(description="CartPilot MCP server (stdio)")
    ap.add_argument("--persona", default="cust_priya", help="customer id the tools act for")
    args = ap.parse_args()
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    platform = Platform(load_settings())
    server = MCPServer(platform)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            out = server.handle(msg, args.persona)
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
