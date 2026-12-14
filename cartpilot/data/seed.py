"""Deterministic synthetic data: catalog, inventory, shoppers, order history and
subscriptions. Everything is fictional and generated from a fixed seed, with
dates anchored to the simulation clock so the demo always looks "current".
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

from ..commerce.logistics import CARRIER, build_timeline
from ..store import IST
from .catalog_spec import ANCHORS, SUBCATEGORIES, WAREHOUSES

RETURN_DAYS = {"electronics": 10, "fashion": 30, "grocery": 7, "baby": 7, "pet": 7, "household": 7}
WARRANTY = {"electronics": 12, "home_kitchen": 24}


def _round99(x: float) -> int:
    return max(99, int(round(x / 100.0)) * 100 - 1)


def _gen_attr(rng: random.Random, spec: tuple):
    kind = spec[0]
    if kind == "bool":
        return rng.random() < spec[1]
    if kind == "choice":
        return rng.choice(spec[1])
    if kind == "int":
        _, lo, hi, step = spec
        return rng.randrange(lo, hi + 1, step)
    if kind == "sizes":
        _, values, kmin, kmax = spec
        k = rng.randint(kmin, kmax)
        start = rng.randint(0, len(values) - k)
        return values[start:start + k]
    raise ValueError(kind)


def describe(sub: str, attrs: dict) -> str:
    meta = SUBCATEGORIES[sub]
    bits = []
    for key, val in attrs.items():
        if isinstance(val, bool):
            if val:
                bits.append(key.replace("_", " ").replace("anc", "active noise cancellation"))
        elif isinstance(val, list):
            bits.append(f"{key.replace('_', ' ')}: {', '.join(map(str, val))}")
        else:
            bits.append(f"{key.replace('_', ' ')} {val}")
    return f"{meta['noun']} - " + "; ".join(bits) + "."


def _tags(sub: str, attrs: dict) -> list[str]:
    meta = SUBCATEGORIES[sub]
    tags = list(dict.fromkeys(meta["synonyms"][:3]))
    tags += [k for k, v in attrs.items() if v is True]
    return tags


def _product(rng: random.Random, sku: str, sub: str, name: str, brand: str, price: int, rating: float,
             attrs: dict, stock: dict, description: str | None = None) -> dict:
    meta = SUBCATEGORIES[sub]
    category = meta["category"]
    return {
        "sku": sku,
        "name": name,
        "brand": brand,
        "category": category,
        "subcategory": sub,
        "subcategory_label": meta["label"],
        "emoji": meta["emoji"],
        "price": int(price),
        "mrp": _round99(price * rng.uniform(1.12, 1.45)),
        "rating": round(float(rating), 1),
        "review_count": rng.randint(40, 4800),
        "attributes": attrs,
        "tags": _tags(sub, attrs),
        "description": description or describe(sub, attrs),
        "warranty_months": WARRANTY.get(category, 0),
        "return_days": RETURN_DAYS.get(category, 15),
        "consumable_days": meta.get("consumable_days"),
        "age_restricted": bool(meta.get("age_restricted", False)),
        "floor_price": int(price * rng.uniform(0.86, 0.93)),   # merchant-only, never exposed to agents
        "stock": stock,
        "seller": "CartPilot Retail (synthetic)",
    }


def build_catalog(seed: int = 42, fillers_per_sub: int = 5) -> list[dict]:
    rng = random.Random(seed)
    products: list[dict] = []
    for a in ANCHORS:
        products.append(_product(rng, a["sku"], a["sub"], a["name"], a["brand"], a["price"], a["rating"],
                                 dict(a["attrs"]), dict(a["stock"]), a.get("description")))
    used_names = {p["name"] for p in products}
    for sub, meta in SUBCATEGORIES.items():
        made = 0
        n = 0
        while made < fillers_per_sub and n < 50:
            n += 1
            brand = rng.choice(meta["brands"])
            model = rng.choice(meta["models"])
            attrs = {k: _gen_attr(rng, spec) for k, spec in meta["attrs"].items()}
            suffix = ""
            if "capacity_l" in attrs and sub != "backpack":
                suffix = f" {attrs['capacity_l']}L"
            elif "weight_g" in attrs:
                suffix = f" {attrs['weight_g']}g"
            elif "bags" in attrs:
                suffix = f" ({attrs['bags']} bags)"
            elif "size" in attrs and "count" in attrs:
                suffix = f" {attrs['size']} ({attrs['count']})"
            name = f"{brand} {model} {meta['noun']}{suffix}"
            if name in used_names:
                continue
            used_names.add(name)
            lo, hi = meta["price"]
            price = _round99(rng.uniform(lo, hi))
            stock = {wh: rng.choice([0, 3, 8, 15, 30]) for wh in rng.sample(list(WAREHOUSES), rng.randint(1, 3))}
            sku = f"{meta['prefix']}-{201 + made}"
            products.append(_product(rng, sku, sub, name, brand, price, rng.uniform(3.4, 4.8), attrs, stock))
            made += 1
    return products


CUSTOMERS = [
    {
        "id": "cust_priya", "name": "Priya Sharma", "role": "shopper", "avatar": "PS",
        "email": "priya.sharma@example.com", "phone": "+91 98450 12345",
        "persona": "Busy product manager in Bengaluru; eco-conscious vegetarian who runs every morning.",
        "addresses": [
            {"id": "addr_home", "label": "Home", "line1": "Flat 1204, Lakeview Residency, 80 Feet Road, Koramangala",
             "city": "Bengaluru", "state": "Karnataka", "pincode": "560034", "used_before": True, "default": True},
            {"id": "addr_office", "label": "Office", "line1": "Tower B, 6th Floor, Outer Ring Road, Bellandur",
             "city": "Bengaluru", "state": "Karnataka", "pincode": "560103", "used_before": False, "default": False},
        ],
        "payment_methods": [
            {"id": "pm_visa", "type": "card", "label": "Visa •••• 4242", "token": "tok_visa_4242", "default": True},
            {"id": "pm_upi", "type": "upi", "label": "UPI priya@okbank", "token": "tok_upi_priya", "default": False},
        ],
        "preferences": {"shoe_size_uk": "7", "apparel_size": "M", "diet": "vegetarian", "eco_preference": True,
                         "favorite_brands": ["Asana Earth", "Leafline"], "avoid_brands": []},
        "guardrails": {"per_order_limit": 15000, "monthly_limit": 40000, "auto_approve_replenishment_max": 1500,
                        "step_up_threshold": 10000, "blocked_categories": []},
        "kyc_verified": True, "loyalty_tier": "gold",
    },
    {
        "id": "cust_arjun", "name": "Arjun Mehta", "role": "shopper", "avatar": "AM",
        "email": "arjun.mehta@example.com", "phone": "+91 99200 67890",
        "persona": "Gadget enthusiast in Mumbai who values fast delivery and deals.",
        "addresses": [
            {"id": "addr_home", "label": "Home", "line1": "B-702, Hiranandani Gardens, Powai",
             "city": "Mumbai", "state": "Maharashtra", "pincode": "400076", "used_before": True, "default": True},
        ],
        "payment_methods": [
            {"id": "pm_mc", "type": "card", "label": "Mastercard •••• 5454", "token": "tok_mc_5454", "default": True},
            {"id": "pm_old", "type": "card", "label": "Visa •••• 0002 (expired)", "token": "tok_decline_0002", "default": False},
        ],
        "preferences": {"shoe_size_uk": "10", "apparel_size": "L", "diet": "none", "eco_preference": False,
                         "favorite_brands": ["Auralis", "Pulsar"], "avoid_brands": ["Sonique"]},
        "guardrails": {"per_order_limit": 50000, "monthly_limit": 100000, "auto_approve_replenishment_max": 1000,
                        "step_up_threshold": 10000, "blocked_categories": []},
        "kyc_verified": False, "loyalty_tier": "silver",
    },
    {
        "id": "cust_meera", "name": "Meera Iyer", "role": "shopper", "avatar": "MI",
        "email": "meera.iyer@example.com", "phone": "+91 94440 24680",
        "persona": "New parent in Chennai; budget-conscious and prefers sensitive-skin products.",
        "addresses": [
            {"id": "addr_home", "label": "Home", "line1": "12, 3rd Cross Street, Besant Nagar",
             "city": "Chennai", "state": "Tamil Nadu", "pincode": "600090", "used_before": True, "default": True},
        ],
        "payment_methods": [
            {"id": "pm_rupay", "type": "card", "label": "RuPay •••• 6070", "token": "tok_rupay_6070", "default": True},
            {"id": "pm_upi", "type": "upi", "label": "UPI meera@okbank", "token": "tok_upi_meera", "default": False},
        ],
        "preferences": {"shoe_size_uk": "6", "apparel_size": "S", "diet": "vegetarian", "eco_preference": True,
                         "favorite_brands": ["SoftNest"], "avoid_brands": []},
        "guardrails": {"per_order_limit": 8000, "monthly_limit": 25000, "auto_approve_replenishment_max": 2000,
                        "step_up_threshold": 5000, "blocked_categories": []},
        "kyc_verified": True, "loyalty_tier": "silver",
    },
    {
        "id": "ops_admin", "name": "Ravi Kumar (Ops Admin)", "role": "admin", "avatar": "RK",
        "email": "ops@example.com", "phone": "", "persona": "Operations reviewer for escalations and audits.",
        "addresses": [], "payment_methods": [], "preferences": {}, "guardrails": {}, "kyc_verified": True,
        "loyalty_tier": "staff",
    },
]


def _line(p: dict, qty: int = 1) -> dict:
    return {"sku": p["sku"], "name": p["name"], "qty": qty, "unit_price": p["price"],
            "subcategory": p["subcategory"], "emoji": p["emoji"]}


def _order(oid: str, cust: dict, items: list[dict], placed: datetime, days: int, payment_label: str,
           addr_id: str = "addr_home") -> dict:
    subtotal = sum(i["unit_price"] * i["qty"] for i in items)
    shipping = 0 if subtotal >= 499 else 49
    addr = next(a for a in cust["addresses"] if a["id"] == addr_id)
    timeline = build_timeline(placed, days)
    eta = (placed + timedelta(days=days)).date().isoformat()
    n = int(oid.split("-")[1])
    return {
        "id": oid, "customer_id": cust["id"], "placed_at": placed.isoformat(), "items": items,
        "totals": {"subtotal": subtotal, "discount": 0, "shipping": shipping, "total": subtotal + shipping},
        "currency": "INR",
        "shipping": {"address_id": addr_id, "city": addr["city"], "pincode": addr["pincode"], "speed": "standard",
                     "carrier": CARRIER, "awb": f"BRL{7340000 + n * 37}"},
        "payment": {"payment_id": f"pay_seed_{n}", "method_label": payment_label, "status": "captured"},
        "timeline": timeline, "promised_eta": eta, "eta": eta,
        "exception": None, "return": None, "source": "seed",
    }


# Which product plays which role in the seeded order history. Benchmark picks are SKUs of the
# fictional anchors; live picks are product names from the real catalog.
BENCH_PICKS = {"P1": ["YOG-104", "BOT-102"], "P2": ["HDP-104"], "P3": ["JKT-101"], "P4": ["BEA-101", "DET-101", "TEA-101"],
               "P5": ["SHO-106"], "A1": ["PWB-101"], "A2": ["SWT-102"], "A3": ["HDP-105"], "A4": ["EAR-101"],
               "M1": ["DIA-101"], "M2": ["BOT-101", "YOG-103"], "M3": ["AFR-101"],
               "A4_reason": "Left earbud not charging", "M1_qty": 2}
LIVE_PICKS = {"P1": ["Tennis Racket", "Lunch Box"], "P2": ["Apple Airpods"], "P3": ["Puma Future Rider Trainers"],
              "P4": ["Nescafe Coffee", "Tissue Paper Box", "Honey Jar"], "P5": ["Nike Air Jordan 1 Red And Black"],
              "A1": ["Apple MagSafe Battery Pack"], "A2": ["Apple Watch Series 4 Gold"],
              "A3": ["Beats Flex Wireless Earphones"], "A4": ["Apple HomePod Mini Cosmic Grey"],
              "M1": ["Milk"], "M2": ["Lunch Box", "Ice Cube Tray"], "M3": ["Microwave Oven"],
              "A4_reason": "Speaker crackles at high volume", "M1_qty": 2}


def resolve_picks(products: list[dict], picks: dict) -> dict:
    """Map role -> list of SKUs (picks may name SKUs or exact product names)."""
    by_sku = {p["sku"]: p for p in products}
    by_name = {p["name"]: p for p in products}
    out = {}
    for role, items in picks.items():
        if not isinstance(items, list):
            out[role] = items
            continue
        out[role] = [(by_sku.get(x) or by_name[x])["sku"] for x in items]
    return out


def build_orders(products: list[dict], now: datetime, picks: dict | None = None) -> list[dict]:
    by = {p["sku"]: p for p in products}
    k = resolve_picks(products, picks or BENCH_PICKS)
    c = {x["id"]: x for x in CUSTOMERS}
    d = lambda days, hour=10: (now - timedelta(days=days)).replace(hour=hour, minute=15, second=0, microsecond=0)
    priya, arjun, meera = c["cust_priya"], c["cust_arjun"], c["cust_meera"]
    L = lambda role, qty=1: [_line(by[s], qty) for s in k[role]]
    orders = [
        _order("ORD-1001", priya, L("P1"), d(12), 3, "Visa •••• 4242"),
        _order("ORD-1002", priya, L("P2"), d(2), 3, "Visa •••• 4242"),
        _order("ORD-1003", priya, L("P3"), d(5), 4, "UPI priya@okbank"),
        _order("ORD-1004", priya, L("P4"), d(25), 1, "Visa •••• 4242"),
        _order("ORD-1005", priya, L("P5"), d(40), 3, "Visa •••• 4242"),
        _order("ORD-2001", arjun, L("A1"), (now - timedelta(hours=1)).replace(microsecond=0), 1, "Mastercard •••• 5454"),
        _order("ORD-2002", arjun, L("A2"), d(3), 3, "Mastercard •••• 5454"),
        _order("ORD-2003", arjun, L("A3"), d(9), 3, "Mastercard •••• 5454"),
        _order("ORD-2004", arjun, L("A4"), d(20), 1, "Mastercard •••• 5454"),
        _order("ORD-3001", meera, L("M1", k.get("M1_qty", 2)), d(15), 1, "RuPay •••• 6070"),
        _order("ORD-3002", meera, L("M2"), d(1), 3, "UPI meera@okbank"),
        _order("ORD-3003", meera, L("M3"), d(6), 3, "RuPay •••• 6070"),
    ]
    o = {x["id"]: x for x in orders}

    # ORD-2001 is still being prepared: hold it before shipping (cancellable).
    o["ORD-2001"]["timeline"] = [e for e in o["ORD-2001"]["timeline"] if e["status"] in ("placed",)] + [
        {"status": "packed", "ts": (now + timedelta(hours=3)).isoformat()},
        {"status": "shipped", "ts": (now + timedelta(hours=6)).isoformat()},
        {"status": "out_for_delivery", "ts": (now + timedelta(days=1)).replace(hour=8).isoformat()},
        {"status": "delivered", "ts": (now + timedelta(days=1)).replace(hour=16).isoformat()},
    ]
    eta = (now + timedelta(days=1)).date().isoformat()
    o["ORD-2001"]["eta"] = o["ORD-2001"]["promised_eta"] = eta

    # ORD-2002 is out for delivery today.
    today_8 = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now < today_8:
        today_8 = now - timedelta(minutes=30)
    o["ORD-2002"]["timeline"] = [e for e in o["ORD-2002"]["timeline"] if e["status"] not in ("out_for_delivery", "delivered")] + [
        {"status": "out_for_delivery", "ts": today_8.isoformat()},
        {"status": "delivered", "ts": (now.replace(hour=23, minute=0, second=0, microsecond=0)).isoformat()},
    ]
    o["ORD-2002"]["eta"] = o["ORD-2002"]["promised_eta"] = now.date().isoformat()

    # ORD-1003 (rain jacket) is delayed by weather; new ETA in 2 days.
    old_eta = o["ORD-1003"]["eta"]
    new_eta_dt = (now + timedelta(days=2)).replace(hour=16, minute=0, second=0, microsecond=0)
    delay_ts = (now - timedelta(days=1)).replace(hour=9, minute=30, second=0, microsecond=0)
    o["ORD-1003"]["timeline"] = [e for e in o["ORD-1003"]["timeline"] if e["status"] in ("placed", "packed", "shipped", "in_transit")] + [
        {"status": "delayed", "ts": delay_ts.isoformat(),
         "note": "Heavy rainfall disrupted the Delhi-Bengaluru linehaul"},
        {"status": "out_for_delivery", "ts": new_eta_dt.replace(hour=8).isoformat()},
        {"status": "delivered", "ts": new_eta_dt.isoformat()},
    ]
    o["ORD-1003"]["eta"] = new_eta_dt.date().isoformat()
    o["ORD-1003"]["promised_eta"] = old_eta
    o["ORD-1003"]["exception"] = {"type": "delay", "reason": "Heavy rainfall disrupted the Delhi-Bengaluru linehaul",
                                   "detected_at": delay_ts.isoformat(), "new_eta": o["ORD-1003"]["eta"]}

    # ORD-2004 was returned and refunded.
    ret_ts = d(8)
    o["ORD-2004"]["timeline"] += [
        {"status": "return_requested", "ts": ret_ts.isoformat(), "note": k["A4_reason"]},
        {"status": "return_picked_up", "ts": (ret_ts + timedelta(days=1)).isoformat()},
        {"status": "refunded", "ts": (ret_ts + timedelta(days=4)).isoformat(), "note": "Refund to Mastercard •••• 5454"},
    ]
    o["ORD-2004"]["return"] = {"rma": "RMA-2004", "status": "refunded", "reason": k["A4_reason"],
                                "refund_amount": o["ORD-2004"]["totals"]["total"], "refund_status": "processed",
                                "refunded_at": (ret_ts + timedelta(days=4)).isoformat()}
    return orders


def build_subscriptions(now: datetime, products: list[dict] | None = None, live: bool = False) -> list[dict]:
    today = now.date()
    if live:
        by_name = {p["name"]: p for p in products or []}
        coffee, tissue, milk = by_name["Nescafe Coffee"], by_name["Tissue Paper Box"], by_name["Milk"]
        rows = [("SUB-P1", "cust_priya", coffee, 1, 30, 4, "pm_visa", 3),
                ("SUB-P2", "cust_priya", tissue, 1, 30, 1, "pm_visa", 2),
                ("SUB-M1", "cust_meera", milk, 2, 7, 2, "pm_rupay", 5)]
        return [{"id": i, "customer_id": cid, "sku": p["sku"], "name": p["name"], "qty": q, "interval_days": every,
                 "next_date": (today + timedelta(days=nxt)).isoformat(), "status": "active",
                 "max_amount": int(p["price"] * q * 1.3) + 99, "payment_method_id": pm, "address_id": "addr_home",
                 "occurrences": occ, "max_occurrences": 24} for i, cid, p, q, every, nxt, pm, occ in rows]
    return [
        {"id": "SUB-P1", "customer_id": "cust_priya", "sku": "BEA-101", "name": "Araku Valley Medium Roast Coffee Beans 500g",
         "qty": 1, "interval_days": 30, "next_date": (today + timedelta(days=4)).isoformat(), "status": "active",
         "max_amount": 900, "payment_method_id": "pm_visa", "address_id": "addr_home", "occurrences": 3, "max_occurrences": 12},
        {"id": "SUB-P2", "customer_id": "cust_priya", "sku": "DET-101", "name": "PureWash Matic Liquid Detergent 2L",
         "qty": 1, "interval_days": 45, "next_date": (today + timedelta(days=1)).isoformat(), "status": "active",
         "max_amount": 600, "payment_method_id": "pm_visa", "address_id": "addr_home", "occurrences": 2, "max_occurrences": 12},
        {"id": "SUB-M1", "customer_id": "cust_meera", "sku": "DIA-101", "name": "SoftNest Pants Diapers M (72)",
         "qty": 2, "interval_days": 20, "next_date": (today + timedelta(days=6)).isoformat(), "status": "active",
         "max_amount": 1900, "payment_method_id": "pm_rupay", "address_id": "addr_home", "occurrences": 5, "max_occurrences": 24},
    ]


LIVE_PREFERENCES = {
    "cust_priya": {"favorite_brands": ["Nike", "Puma"], "avoid_brands": []},
    "cust_arjun": {"favorite_brands": ["Apple", "Samsung"], "avoid_brands": ["Oppo"]},
    "cust_meera": {"favorite_brands": ["Olay"], "avoid_brands": []},
}


def customers_for(pack: str) -> list[dict]:
    out = []
    for c in CUSTOMERS:
        c = json.loads(json.dumps(c))
        if pack == "live" and c["id"] in LIVE_PREFERENCES:
            c["preferences"].update(LIVE_PREFERENCES[c["id"]])
        out.append(c)
    return out


def seed_all(store, clock, seed: int = 42, pack: str = "benchmark", products: list[dict] | None = None) -> dict:
    now = clock.now()
    live = pack in ("live", "showcase", "amazon") and products
    if not live:
        products = build_catalog(seed)
    store.put_many("products", [(p["sku"], p, None) for p in products])
    customers = customers_for("live" if live else "benchmark")
    store.put_many("customers", [(c["id"], c, c["id"]) for c in customers])
    orders = build_orders(products, now, LIVE_PICKS if live else BENCH_PICKS)
    store.put_many("orders", [(o["id"], o, o["customer_id"]) for o in orders])
    subs = build_subscriptions(now, products, live=bool(live))
    store.put_many("subscriptions", [(s["id"], s, s["customer_id"]) for s in subs])
    store.kv_set("seeded_at", now.isoformat())
    store.kv_set("order_seq", 5000)
    return {"pack": "live" if live else "benchmark", "products": len(products), "customers": len(customers),
            "orders": len(orders), "subscriptions": len(subs)}
