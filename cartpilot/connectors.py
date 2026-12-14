"""Connectors: user-facing groups of MCP tools (like ChatGPT apps/connectors).

Every one of the 29 MCP tools belongs to exactly one connector. A shopper can switch a
connector off for their chat; the tool gateway then refuses those tools for that turn and
the LLM never sees their schemas. Runtime-only tools (present_products, ask_user,
request_user_approval) are part of the agent runtime and cannot be switched off.
"""
from __future__ import annotations

CONNECTORS: list[dict] = [
    {"id": "catalog", "name": "Product Catalog", "icon": "🔎", "provider": "CartPilot Store · MCP",
     "description": "Search the machine-readable catalog, read product details and reviews, check stock and delivery, compare items, "
                    "and get ML recommendations for what goes with your cart.",
     "tools": ["search_catalog", "get_product", "get_reviews", "check_availability", "compare_products", "recommend_for_cart"]},
    {"id": "cart", "name": "Cart & Coupons", "icon": "🛒", "provider": "CartPilot Store · MCP",
     "description": "Read and change your cart, apply the best coupon automatically, and keep the cart under your budget.",
     "tools": ["get_cart", "add_to_cart", "update_cart_item", "remove_from_cart", "apply_best_coupon",
               "list_vouchers", "apply_voucher", "set_budget", "budget_swaps", "swap_cart_item"]},
    {"id": "memory", "name": "Shopper Memory", "icon": "🧠", "provider": "CartPilot profile",
     "description": "Preferences you state once (brands, sizes, diet, critical reviews, delivery speed) and every agent keeps using.",
     "tools": ["remember_preference", "forget_preference"]},
    {"id": "negotiation", "name": "Merchant Negotiation", "icon": "🤝", "provider": "Merchant agent · agent-to-agent",
     "description": "Lets your agent ask the merchant's agent for a better price, bounded by a hidden margin floor.",
     "tools": ["negotiate_price"]},
    {"id": "payments", "name": "Checkout & Payments (AP2)", "icon": "💳", "provider": "Merchant + payment processor",
     "description": "Merchant-signed checkouts and AP2-style mandates. Every payment still needs your approval.",
     "tools": ["list_addresses", "list_payment_methods", "create_checkout"]},
    {"id": "orders", "name": "Orders & Returns", "icon": "📦", "provider": "Order management · MCP",
     "description": "Track shipments, cancel, return, reorder and open support tickets.",
     "tools": ["list_orders", "get_order", "track_order", "cancel_order", "request_return",
               "create_support_ticket", "reorder_items"]},
    {"id": "subscriptions", "name": "Subscribe & Save", "icon": "🔁", "provider": "Replenishment service · MCP",
     "description": "Recurring refills under a signed open mandate, plus run-out predictions.",
     "tools": ["list_subscriptions", "create_subscription", "update_subscription", "predict_runout"]},
    {"id": "insights", "name": "Spending Insights", "icon": "📊", "provider": "CartPilot analytics",
     "description": "Spend, refunds and category split over a period.",
     "tools": ["spending_summary"]},
]

BY_ID = {c["id"]: c for c in CONNECTORS}
TOOL_TO_CONNECTOR = {t: c for c in CONNECTORS for t in c["tools"]}


class ConnectorDisabled(Exception):
    """Raised by the tool gateway when an agent needs a tool whose connector the shopper switched off."""

    def __init__(self, connector: dict, tool: str):
        self.connector = connector
        self.tool = tool
        super().__init__(f"{connector['name']} connector is off ({tool})")


def normalise(ids) -> list[str]:
    """Keep only known connector ids, in catalogue order."""
    wanted = {str(i) for i in (ids or []) if isinstance(i, (str, int))}
    return [c["id"] for c in CONNECTORS if c["id"] in wanted]


def disabled_tools(ids) -> frozenset[str]:
    return frozenset(t for cid in normalise(ids) for t in BY_ID[cid]["tools"])


def describe(registry, guardian) -> dict:
    """Connector + agent catalogue for the UI (tool titles, read/write, which agents may call them)."""
    scopes = {a: guardian.tool_scope(a) for a in ("search", "cart", "checkout", "post_purchase")}
    out = []
    for c in CONNECTORS:
        tools = []
        for name in c["tools"]:
            spec = registry.specs.get(name)
            tools.append({"name": name, "title": spec.title if spec else name,
                          "description": spec.description if spec else "",
                          "read_only": bool(spec.read_only) if spec else True,
                          "agents": [a for a, s in scopes.items() if name in s]})
        out.append({k: c[k] for k in ("id", "name", "icon", "provider", "description")} | {"tools": tools})
    agents = [{"id": a, "tools": s} for a, s in scopes.items()]
    return {"connectors": out, "agents": agents}
