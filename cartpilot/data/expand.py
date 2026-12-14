"""Grow every category to a target size (default 1,000) with realistic variants of the products it already has:
colours and storage for devices, pack sizes for groceries and personal care, fits for fashion. Variants keep the
source's photo, brand and specs, get their own price, rating, stock and SKU, and are deterministic (same every run)."""
from __future__ import annotations

import copy

from .live_catalog import rng_for, spread_stock

COLOURS = [("Midnight Black", "black", 1.0), ("Ocean Blue", "blue", 1.0), ("Silver", "silver", 1.02), ("Graphite", "grey", 1.0),
           ("Forest Green", "green", 1.01), ("Rose Gold", "pink", 1.04), ("Pearl White", "white", 1.0), ("Coral Red", "red", 1.02)]
STORAGE = [("", 1.0), ("128 GB", 1.0), ("256 GB", 1.14), ("512 GB", 1.32), ("1 TB", 1.55)]
EDITIONS = [("", 1.0), ("2025 Edition", 1.08), ("Pro", 1.22), ("Lite", 0.84), ("Plus", 1.12), ("Max", 1.35), ("Classic", 0.95)]
PACKS = [("", 1.0), ("500 g", 0.55), ("1 kg", 1.0), ("2 kg", 1.9), ("Pack of 2", 1.95), ("Pack of 3", 2.85), ("Pack of 6", 5.4),
         ("Family Pack", 2.4), ("Organic", 1.35), ("Farm Fresh", 1.1), ("Premium", 1.25), ("Value Pack", 1.7)]
SELLERS = ["", "by FreshFarm", "by Kisan Direct", "by GreenLeaf", "by Nature's Basket", "by Organic Tattva", "by Daily Harvest",
           "by Village Roots"]
FITS = [("", 1.0), ("Slim Fit", 1.0), ("Regular Fit", 0.97), ("Relaxed Fit", 1.02), ("Premium Cotton", 1.15), ("Pack of 2", 1.8),
        ("Limited Edition", 1.25)]
MARKET = [("Cloudtail", 1.0), ("Appario Retail", 1.01), ("RetailEZ", 0.98), ("TrueCom", 0.99), ("DigiMart", 1.02),
          ("UrbanBazaar", 0.97), ("ShopKart", 1.0), ("PrimeDeals", 0.96), ("MetroMall", 1.03), ("BharatStore", 0.95),
          ("CityLane", 1.0), ("NorthStar Retail", 0.99), ("Southern Traders", 0.98), ("QuickCart", 1.01), ("ValueHub", 0.95),
          ("Galaxy Retail", 1.02), ("Everyday Mart", 0.97), ("Mega Outlet", 0.94)]
DEVICE_STORAGE = {"smartphones", "tablets", "laptop", "memory_storage"}
CONSUMABLE_CATS = {"grocery", "personal_care", "beauty", "household", "baby", "pet"}


def _variants(sub: str, cat: str) -> list[tuple[str, float, str | None]]:
    """(name suffix, price factor, colour) combinations for one category."""
    if cat in CONSUMABLE_CATS:
        return [(" ".join(x for x in (p, s) if x), f, None) for s in SELLERS for p, f in PACKS if p or s]
    if sub in DEVICE_STORAGE:
        return [(f"({', '.join(x for x in (st, c) if x)})", f * cf, col) for st, f in STORAGE for c, col, cf in COLOURS]
    if cat == "fashion" and any(w in sub for w in ("shirt", "dress", "top", "jean", "kurta", "cloth", "wear", "jacket", "tshirt")):
        return [(f"{fit} – {c}" if fit else f"– {c}", f * cf, col) for fit, f in FITS for c, col, cf in COLOURS]
    return [(f"{ed} ({c})" if ed else f"({c})", f * cf, col) for ed, f in EDITIONS for c, col, cf in COLOURS]


# Everyday Indian produce (₹ per typical pack), so "vegetables" and "fruits" have real variety.
PRODUCE = {
    "vegetable": [("Tomato", "1 kg", 40), ("Onion", "1 kg", 45), ("Carrot", "500 g", 35), ("Cauliflower", "1 pc", 40),
                  ("Cabbage", "1 pc", 30), ("Spinach (Palak)", "250 g", 25), ("Brinjal (Baingan)", "500 g", 30),
                  ("Lady Finger (Bhindi)", "500 g", 40), ("Capsicum Green", "500 g", 45), ("French Beans", "500 g", 50),
                  ("Green Peas", "500 g", 60), ("Garlic", "250 g", 60), ("Ginger", "250 g", 45), ("Beetroot", "500 g", 30),
                  ("Bottle Gourd (Lauki)", "1 pc", 35), ("Bitter Gourd (Karela)", "500 g", 40), ("Radish (Mooli)", "500 g", 25),
                  ("Sweet Corn", "2 pcs", 40), ("Button Mushroom", "200 g", 55), ("Broccoli", "1 pc", 90),
                  ("Coriander Leaves", "100 g", 15), ("Drumstick", "250 g", 40), ("Pumpkin", "1 kg", 35), ("Sweet Potato", "500 g", 40)],
    "fruit": [("Banana Robusta", "1 dozen", 60), ("Alphonso Mango", "1 kg", 450), ("Orange Nagpur", "1 kg", 90),
              ("Green Grapes", "500 g", 70), ("Pomegranate", "1 kg", 180), ("Papaya", "1 pc", 60), ("Pineapple", "1 pc", 80),
              ("Watermelon", "1 pc", 70), ("Guava", "500 g", 50), ("Pear", "500 g", 120), ("Muskmelon", "1 pc", 60),
              ("Sweet Lime (Mosambi)", "1 kg", 80), ("Black Grapes", "500 g", 90), ("Dragon Fruit", "1 pc", 90)],
}


def add_produce(products: list[dict], pool) -> int:
    """Seed common vegetables and fruits into the groceries aisle (once; skipped if already present)."""
    groc = [p for p in products if p["subcategory"] == "groceries"]
    if not groc:
        return 0
    have = {p["name"].lower() for p in groc}
    tmpl = groc[0]
    prefix = tmpl["sku"].split("-")[0]
    added, num = 0, 100
    for group, items in PRODUCE.items():
        for name, pack, price in items:
            full = f"{name} {pack}"
            if full.lower() in have:
                continue
            sku = f"{pool.get(prefix + '#produce', 0)}-{num}"
            num += 1
            rng = rng_for(sku)
            v = copy.deepcopy(tmpl)
            v.update(sku=sku, name=full, full_title=f"Fresh {full}", brand="FreshFarm", price=price,
                     mrp=int(price * rng.uniform(1.1, 1.35)), floor_price=int(price * 0.92), rating=round(rng.uniform(3.9, 4.7), 1),
                     review_count=rng.randint(120, 9000), stock=spread_stock(rng, rng.randint(80, 900)), images=[], image=None,
                     description=f"Fresh {name.lower()}, {pack}. Sourced daily from local farms, washed and sorted.",
                     highlights=[f"Pack · {pack}", "Farm fresh, sorted daily", "Same-day delivery in metro cities"],
                     source="produce", real_reviews=[], image_query=name.split(" (")[0].lower() + (" vegetable" if group == "vegetable" else " fruit"),
                     tags=[group, name.split(" (")[0].lower(), "fresh"], attributes={"organic": rng.random() < .3})
            products.append(v)
            added += 1
    return added


def expand_to(products: list[dict], base: dict, target: int, pool) -> int:
    by_sub: dict[str, list[dict]] = {}
    for p in products:
        by_sub.setdefault(p["subcategory"], []).append(p)
    added = add_produce(products, pool)
    by_sub = {}
    for p in products:
        by_sub.setdefault(p["subcategory"], []).append(p)
    for sub, items in sorted(by_sub.items()):
        spec = base.get(sub) or {}
        if len(items) >= target or not spec:
            continue
        sources = sorted((p for p in items if p.get("source") != "variant"), key=lambda p: (-p.get("review_count", 0), p["sku"]))
        variants = _variants(sub, spec.get("category") or items[0].get("category", ""))
        if len(sources) * len(variants) < target:    # small categories: the same models from more marketplace sellers
            variants = variants + [(f"{sfx} · {m}".strip(" ·"), f * mf, col) for m, mf in MARKET for sfx, f, col in variants]
        prefix = items[0]["sku"].split("-")[0]
        block, num = 0, 100
        names = {p["name"] for p in items}
        for suffix, factor, colour in variants:
            for src in sources:
                if len(items) >= target:
                    break
                if src.get("source") == "produce" and any(u in suffix for u in (" g", "kg")):
                    continue                     # "Tomato 1 kg 2 kg" makes no sense
                name = f"{src['name']} {suffix}".strip()
                if name in names:
                    continue
                if num > 999:
                    block, num = block + 1, 100
                sku = f"{pool.get(prefix + '#x', block)}-{num}"
                num += 1
                rng = rng_for(sku)
                v = copy.deepcopy(src)
                price = max(19, int(round(src["price"] * factor * rng.uniform(0.94, 1.06) / 10) * 10 - 1))
                ratio = src["price"] / max(src["mrp"], 1)
                v.update(sku=sku, name=name, full_title=name, price=price, mrp=max(price, int(price / max(ratio, 0.4))),
                         floor_price=int(price * rng.uniform(0.88, 0.95)),
                         rating=round(min(5.0, max(3.2, src["rating"] + rng.uniform(-0.3, 0.2))), 1),
                         review_count=max(5, int(src.get("review_count", 50) * rng.uniform(0.05, 0.9))),
                         stock=spread_stock(rng, rng.randint(40, 600) if rng.random() > .04 else rng.randint(0, 6)),
                         source="variant", variant_of=src["sku"], real_reviews=[])
                if colour and isinstance(v.get("attributes"), dict):
                    v["attributes"]["color"] = colour
                names.add(name)
                items.append(v)
                products.append(v)
                added += 1
    return added
