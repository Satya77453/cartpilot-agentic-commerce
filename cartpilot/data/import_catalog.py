"""Import real products into the live catalog: up to 100 per category, with photos, ₹ prices and ratings.

    python -m cartpilot.data.import_catalog            # one-time, 1-3 minutes, needs internet
    python -m cartpilot.data.import_catalog --force    # download again

Two public datasets, read through the Hugging Face dataset-viewer API (no account or key needed):

1. "Amazon Sales Dataset" (1,465 Amazon.in listings, January 2023) - names, ₹ prices, ratings, rating counts,
   "About this item" bullets and eight real customer reviews per product.
2. "Amazon Products Sales Dataset 2023" (552,000 Amazon.in listings in 112 store categories) - names, ₹ prices,
   ratings, rating counts and product photos. Used to fill every category up to 100 products.

Within each category the importer keeps the best-rated, most-reviewed listings, with at most a few per brand so the
shelves look like a real store. The result is written to ``data/real_catalog.json`` and loaded the next time the
server starts (the demo database is re-seeded automatically when the catalog changes). Educational/demo use only;
photos load from Amazon's image CDN in the shopper's browser.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .import_amazon_in import (DATASETS as REVIEW_DATASETS, _get_json, brand_of, extract_attrs, fetch_rows, image_url,
                               money, normalize_rows, short_name, to_int)
from .live_catalog import LIVE_SPECS, make_product, rng_for, spread_stock
from .live_catalog import MAX_PER_SUBCATEGORY as _SMALL_DEMO
import os

# Real Amazon.in listings per category (CATALOG_TARGET, default 1000). The 552k-listing dataset is read deeper to match.
MAX_PER_SUBCATEGORY = max(_SMALL_DEMO, min(5000, int(os.getenv("CATALOG_TARGET", "1000") or 1000)))
DEPTH = max(1, MAX_PER_SUBCATEGORY // _SMALL_DEMO)

FILL_DATASETS = ["ajay-sankey/amazon-products", "lokeshparab/amazon-products-dataset"]
API = "https://datasets-server.huggingface.co"
VERSION = 4
PER_BRAND = 12 * DEPTH    # shelf diversity: at most this many products of one brand per category (relaxed if short)

# Accessories that mention a device name ("case for iPhone 15") must not land in the device's category.
ACCESSORY = (r"\b(case|cover|tempered|screen guard|protector|skin|sticker|strap|straps|band for|replacement|charger|"
             r"charging cable|cable|adapter|holder|stand|mount|stylus|pouch|sleeve|earpads?|ear tips|dock|refill|"
             r"compatible with|compatible for|for (?:iphone|samsung|redmi|oneplus|apple watch|galaxy))\b")

# title -> subcategory, used when a store category feeds several of ours (first match wins).
CLASSIFY: list[tuple[str, str, str | None]] = [
    # (subcategory, must match, must not match)
    ("smartwatch", r"smart\s?watch|smartwatch|fitness (?:band|tracker)", ACCESSORY),
    ("earbuds", r"earbuds|\btws\b|true wireless|in-ear|in ear|earphones?|neckband|airdopes|buds\b", r"\bcase|cover|tips\b"),
    ("headphones", r"headphones?|headset|over[\s-]ear|on[\s-]ear", r"earbuds|\btws\b|stand|case|cushion|pads"),
    ("smartphones", r"\b\d{1,2}\s*gb\s*(?:ram)?\s*[,|/]?\s*\d{2,3}\s*gb\b|\biphone\s*\d|smartphone|\b5g\b.*\bgb\b",
     ACCESSORY + r"|\btab\b|tablet|\bpad\b|laptop|watch|router|dongle|hotspot|pen ?drive|memory card|ssd"),
    ("tablets", r"\btablet\b|\bipad\b|galaxy tab|\btab\s?[a-z]?\d|\bpad\s?\d", ACCESSORY + r"|graphics tablet|drawing"),
    ("laptop", r"\blaptop\b|notebook pc|macbook|chromebook|thin and light", ACCESSORY + r"|bag|backpack|table|cooling pad|keyboard|mouse"),
    ("power_bank", r"power\s?bank", r"\bcase\b|pouch"),
    ("memory_storage", r"pen\s?drive|flash drive|memory card|micro\s?sd|sd card|hard (?:disk|drive)|\bssd\b|\bhdd\b", None),
    ("chargers", r"charger|charging cable|usb cable|type[\s-]?c cable|lightning cable|hdmi cable|adapter", r"power\s?bank"),
    ("phone_cases", r"back cover|phone case|mobile cover|tempered glass|screen protector|mobile holder|phone stand|car mount", None),
    ("televisions", r"\b(?:led|smart|android|google|qled|oled|uhd|4k)\b.*\btv\b|\btelevision\b", r"remote|mount|stand|stick|box"),
    ("tv_accessories", r"fire tv stick|streaming|remote control|tv remote|wall mount|projector|set[\s-]top box", None),
    ("smart_speakers", r"speaker|soundbar|sound bar|home theat(?:er|re)|party box|echo dot", r"cable|stand|mount|cover"),
    ("cameras", r"\bcamera\b|dslr|mirrorless|action cam|instax|webcam|dash ?cam|cctv", r"bag|strap|lens cap|tripod|battery|charger|cover"),
    ("camera_accessories", r"tripod|gimbal|ring light|selfie stick|camera bag|lens|memory card", None),
    ("computer_accessories", r"\bmouse\b|keyboard|webcam|router|usb hub|monitor|printer|laptop stand|cooling pad|gaming pad", None),
    ("air_fryer", r"air\s?fryer", None),
    ("mixer_grinders", r"mixer|grinder|juicer", r"hand blender"),
    ("kettles", r"kettle", None),
    ("kitchen_appliances", r"microwave|oven|\botg\b|induction|toaster|sandwich|coffee maker|rice cooker|hand blender|"
                           r"food processor|chopper|egg boiler|cooktop|chimney|roti maker|waffle", None),
    ("home_appliances", r"\biron\b|vacuum|\bfan\b|heater|geyser|purifier|humidifier|sewing machine|garment steamer|"
                        r"cooler|inverter battery", None),
    ("large_appliances", r"\bac\b|air conditioner|refrigerator|fridge|washing machine|dishwasher", r"cover|stand|stabili[sz]er"),
    ("grooming", r"trimmer|shaver|hair dryer|straightener|curler|epilator|grooming kit|clipper", None),
    ("fragrances", r"perfume|eau de|\bedp\b|\bedt\b|deodorant|\bdeo\b|body spray|fragrance|attar|cologne", None),
    ("makeup", r"lipstick|kajal|eyeliner|mascara|foundation|compact|concealer|nail (?:polish|paint)|lip (?:gloss|balm|liner)|"
               r"eyeshadow|blush|highlighter|primer|makeup", None),
    ("skin_care", r"face ?wash|serum|moisturi[sz]er|sunscreen|cream|lotion|shampoo|conditioner|hair oil|body wash|soap|"
                  r"cleanser|toner|face mask|scrub|gel", None),
    ("protein_powder", r"protein|whey|mass gainer|creatine|multivitamin|vitamin|omega|bcaa|pre[\s-]workout", None),
    ("beverages", r"\btea\b|coffee|juice|drink|beverage|horlicks|bournvita|squash|sharbat|kombucha", None),
    ("snacks", r"chips|namkeen|biscuit|cookie|chocolate|dry fruit|almond|cashew|makhana|muesli|cereal|oats|peanut butter|"
               r"snack|bhujia|wafer|nuts|raisins|dates", None),
    ("groceries", r"atta|\bdal\b|rice|ghee|\boil\b|masala|spice|salt|sugar|jaggery|honey|flour|pickle|sauce|ketchup|"
                  r"noodles|pasta|vinegar|paneer|butter", None),
    ("fitness", r"yoga|dumbbell|kettlebell|resistance band|skipping|push[\s-]?up|gym|treadmill|exercise|ab roller|"
                r"weight plate|hand grip|fitness", None),
    ("sports_equipment", r"cricket|bat\b|football|basketball|volleyball|badminton|shuttle|racquet|racket|tennis|cycle|"
                         r"bicycle|helmet|skates|stumps|carrom|table tennis|hockey|golf|swimming|goggles", None),
    ("pet_supplies", r"\bdog|\bcat\b|\bcats\b|\bpet\b|\bpets\b|puppy|kitten|leash|collar|litter|kibble|pedigree|whiskas|drools", None),
    ("toys", r"\btoy|lego|puzzle|board game|doll|\brc\b|remote control car|building blocks|teddy|action figure|play ?set|"
             r"kids|baby", None),
    ("watches", r"\bwatch\b|chronograph|analog", r"smart\s?watch|smartwatch|strap|band"),
    ("sneakers", r"shoe|sneaker|sandal|slipper|flip[\s-]?flop|loafer|boots?\b|floaters|crocs|clogs|ballerina|heels", None),
    ("ethnic_wear", r"kurta|kurti|saree|sari\b|lehenga|salwar|dupatta|sherwani|anarkali|churidar|dhoti", None),
    ("dresses", r"\bdress|\btop\b|\btops\b|skirt|jumpsuit|gown|shrug|tunic|women'?s (?:t-?shirt|jeans|trousers)", None),
    ("shirts", r"shirt|t-?shirt|polo|\btee\b|jeans|trouser|track ?pants?|hoodie|sweatshirt|jacket|shorts|joggers", None),
    ("sunglasses", r"sunglass|aviator|wayfarer|goggles|eyewear", None),
    ("handbags", r"bag|backpack|handbag|purse|clutch|wallet|tote|suitcase|trolley|luggage|duffel|duffle|sling", None),
    ("jewellery", r"earring|necklace|pendant|bracelet|bangle|ring\b|anklet|jewel|chain|mangalsutra|nose pin|jhumka", None),
    ("bedding", r"bedsheet|bed sheet|pillow|blanket|comforter|quilt|dohar|mattress|towel|cushion|duvet|bedspread", None),
    ("furniture", r"sofa|chair|table|bed\b|shelf|rack|wardrobe|cabinet|bean bag|stool|desk|recliner|ottoman|cot\b", None),
    ("home_decor", r"lamp|light|frame|vase|wall (?:art|clock|decor|sticker)|clock|curtain|showpiece|idol|plant|candle|"
                   r"rug|carpet|mirror|decor|fairy|diya|painting", None),
    ("kitchen_tools", r"cookware|pan\b|kadai|tawa|pressure cooker|knife|bottle|lunch box|tiffin|container|dinner set|"
                      r"mug|cup|plate|bowl|spatula|grater|chopping|casserole|flask|glass|jar|spoon|kitchen", None),
    ("stationery", r"\bpen\b|pens\b|notebook|diary|calculator|marker|highlighter|sticky notes|stapler|stationery", None),
]
_CLS = {sub: (re.compile(inc, re.I), re.compile(exc, re.I) if exc else None) for sub, inc, exc in CLASSIFY}

# Store categories of the 552k dataset -> which of our subcategories they may feed, and how many rows to read.
# Each entry lists spelling variants because the column uses "&" while the original CSV files used "and".
SOURCES: list[tuple[list[str], list[str], int]] = [
    (["All Electronics"], ["smartphones", "smartwatch", "earbuds", "headphones", "tablets", "laptop", "power_bank",
                           "memory_storage", "chargers", "phone_cases", "smart_speakers", "computer_accessories",
                           "cameras", "tv_accessories"], 3000),
    (["Headphones"], ["earbuds", "headphones"], 900),
    (["Speakers"], ["smart_speakers"], 300),
    (["Televisions"], ["televisions"], 300),
    (["Home Entertainment Systems", "Home Audio & Theater", "Home Audio and Theater"], ["smart_speakers", "tv_accessories",
                                                                                         "televisions"], 400),
    (["Cameras"], ["cameras", "camera_accessories"], 500),
    (["Camera Accessories"], ["camera_accessories"], 300),
    (["Security Cameras"], ["cameras"], 200),
    (["Gaming Accessories"], ["computer_accessories", "headphones"], 300),
    (["Watches"], ["watches", "smartwatch"], 600),
    (["Air Conditioners"], ["large_appliances"], 150),
    (["Refrigerators"], ["large_appliances"], 150),
    (["Washing Machines"], ["large_appliances"], 150),
    (["Kitchen & Home Appliances", "Kitchen and Home Appliances"], ["air_fryer", "mixer_grinders", "kettles",
                                                                    "kitchen_appliances", "home_appliances"], 2500),
    (["All Appliances"], ["large_appliances", "air_fryer", "mixer_grinders", "kettles", "kitchen_appliances",
                          "home_appliances"], 1500),
    (["Heating & Cooling Appliances", "Heating and Cooling Appliances"], ["home_appliances"], 300),
    (["Personal Care Appliances"], ["grooming"], 300),
    (["Make-up"], ["makeup"], 400),
    (["Beauty & Grooming", "Beauty and Grooming"], ["makeup", "skin_care", "fragrances", "grooming"], 1200),
    (["Luxury Beauty"], ["fragrances", "skin_care", "makeup"], 400),
    (["Health & Personal Care", "Health and Personal Care"], ["skin_care", "grooming"], 300),
    (["Diet & Nutrition", "Diet and Nutrition"], ["protein_powder"], 400),
    (["Shirts"], ["shirts"], 200),
    (["T-shirts & Polos", "T-shirts and Polos"], ["shirts"], 200),
    (["Jeans"], ["shirts"], 100),
    (["Western Wear"], ["dresses"], 400),
    (["Ethnic Wear"], ["ethnic_wear"], 400),
    (["Casual Shoes"], ["sneakers"], 150),
    (["Sports Shoes"], ["sneakers"], 150),
    (["Formal Shoes"], ["sneakers"], 80),
    (["Fashion Sandals"], ["sneakers"], 80),
    (["Shoes"], ["sneakers"], 150),
    (["Sunglasses"], ["sunglasses"], 300),
    (["Bags & Luggage", "Bags and Luggage"], ["handbags"], 150),
    (["Backpacks"], ["handbags"], 100),
    (["Handbags & Clutches", "Handbags and Clutches"], ["handbags"], 100),
    (["Suitcases & Trolley Bags", "Suitcases and Trolley Bags"], ["handbags"], 80),
    (["Wallets"], ["handbags"], 60),
    (["Fashion & Silver Jewellery", "Fashion and Silver Jewellery"], ["jewellery"], 250),
    (["Gold & Diamond Jewellery", "Gold and Diamond Jewellery"], ["jewellery"], 100),
    (["Kitchen & Dining", "Kitchen and Dining"], ["kitchen_tools"], 400),
    (["Kitchen Storage & Containers", "Kitchen Storage and Containers"], ["kitchen_tools"], 200),
    (["Home Décor", "Home Decor", "Home D\u00e9cor"], ["home_decor"], 300),
    (["Indoor Lighting"], ["home_decor"], 200),
    (["Home Furnishing"], ["bedding", "home_decor"], 400),
    (["Bedroom Linen"], ["bedding"], 300),
    (["Furniture"], ["furniture"], 400),
    (["Snack Foods"], ["snacks"], 400),
    (["Coffee, Tea & Beverages", "Coffee Tea & Beverages", "Coffee Tea and Beverages"], ["beverages"], 400),
    (["All Grocery & Gourmet Foods", "All Grocery and Gourmet Foods"], ["groceries", "snacks", "beverages"], 1500),
    (["Yoga"], ["fitness"], 200),
    (["Strength Training"], ["fitness"], 200),
    (["Fitness Accessories"], ["fitness"], 200),
    (["Cardio Equipment"], ["fitness"], 100),
    (["Cricket"], ["sports_equipment"], 120),
    (["Badminton"], ["sports_equipment"], 100),
    (["Football"], ["sports_equipment"], 80),
    (["Cycling"], ["sports_equipment"], 100),
    (["Running"], ["sports_equipment", "sneakers"], 80),
    (["Dog supplies", "Dog Supplies"], ["pet_supplies"], 300),
    (["All Pet Supplies"], ["pet_supplies"], 300),
    (["Toys & Games", "Toys and Games"], ["toys"], 300),
    (["STEM Toys Store"], ["toys"], 150),
    (["Toys Gifting Store"], ["toys"], 150),
    (["Stationery", "Office Products"], ["stationery"], 150),
]


# ----------------------------------------------------------------------------- download helpers
def _filter_url(ds: str, name: str, offset: int, length: int = 100) -> str:
    where = '"sub_category"=\'' + name.replace("'", "''") + "'"
    return (f"{API}/filter?dataset={urllib.parse.quote(ds, safe='')}&config=default&split=train"
            f"&where={urllib.parse.quote(where, safe='')}&offset={offset}&length={length}")


def _search_url(ds: str, query: str, offset: int) -> str:
    return (f"{API}/search?dataset={urllib.parse.quote(ds, safe='')}&config=default&split=train"
            f"&query={urllib.parse.quote(query)}&offset={offset}&length=100")


def read_source(ds: str, names: list[str], max_rows: int, log=print) -> tuple[str | None, list[dict]]:
    """Rows of one store category: the first spelling variant that exists wins. Falls back to full-text search."""
    for name in names:
        try:
            first = _get_json(_filter_url(ds, name, 0))
        except Exception as e:                      # noqa: BLE001 - try the next spelling / the search fallback
            log(f"    filter '{name}' failed: {str(e)[:80]}")
            continue
        total = int(first.get("num_rows_total") or 0)
        rows = [r.get("row", {}) for r in first.get("rows", [])]
        if not total or not rows:
            continue
        for off in range(100, min(total, max_rows), 100):
            try:
                data = _get_json(_filter_url(ds, name, off))
            except Exception:                       # noqa: BLE001 - keep what we have
                break
            batch = [r.get("row", {}) for r in data.get("rows", [])]
            if not batch:
                break
            rows += batch
        return name, rows
    # Fallback: full-text search on the category words, keeping rows whose sub_category matches a variant.
    wanted = {n.lower() for n in names}
    rows: list[dict] = []
    for off in range(0, min(max_rows, 600 * DEPTH), 100):
        try:
            data = _get_json(_search_url(ds, names[0], off))
        except Exception:                           # noqa: BLE001
            break
        batch = [r.get("row", {}) for r in data.get("rows", [])]
        if not batch:
            break
        rows += [r for r in batch if str(r.get("sub_category", "")).lower() in wanted]
    return (names[0] if rows else None), rows


# ----------------------------------------------------------------------------- normalisation
def classify(title: str, allowed: list[str]) -> str | None:
    if len(allowed) == 1:
        inc, exc = _CLS.get(allowed[0], (None, None))
        return None if (exc and exc.search(title)) else allowed[0]
    for sub, (inc, exc) in _CLS.items():
        if sub in allowed and inc.search(title) and not (exc and exc.search(title)):
            return sub
    return None


def asin_of(link: str) -> str | None:
    m = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", link or "")
    return m.group(1) if m else None


def quality(rating: float, count: int) -> float:
    """Bayesian-style score: high ratings only count when many shoppers gave them."""
    return (rating * count + 3.9 * 40) / (count + 40) + 0.08 * math.log10(count + 1)


def candidate(row: dict, sub: str) -> dict | None:
    title = re.sub(r"\s+", " ", str(row.get("name") or "")).strip()
    price, mrp = money(row.get("discount_price")), money(row.get("actual_price"))
    price = price or mrp
    img = str(row.get("image") or "")
    if not title or not price or price < 20 or not img.startswith("http"):
        return None
    try:
        rating = float(str(row.get("ratings") or "").strip())
    except ValueError:
        return None
    if not 1 <= rating <= 5:
        return None
    count = to_int(row.get("no_of_ratings"))
    if count > 5_000_000:                           # mis-parsed text in the count column
        count = 0
    return {"title": title, "price": int(round(price)), "mrp": int(round(max(mrp or price, price))), "rating": rating,
            "count": count, "image": img, "link": str(row.get("link") or ""), "asin": asin_of(str(row.get("link") or "")),
            "sub": sub, "store_category": f"{row.get('main_category', '')} › {row.get('sub_category', '')}".strip(" ›"),
            "score": quality(rating, count)}


def pick(cands: list[dict], n: int, taken_titles: set[str]) -> list[dict]:
    """Best `n` candidates with brand diversity, skipping duplicates and near-identical variants."""
    out, per_brand = [], {}
    for relax in (False, True):
        for c in sorted(cands, key=lambda c: -c["score"]):
            if len(out) >= n:
                return out
            key = re.sub(r"[^a-z0-9]+", " ", short_name(c["title"]).lower()).strip()
            if key in taken_titles:
                continue
            brand = brand_of(c["title"]).lower()
            if not relax and per_brand.get(brand, 0) >= PER_BRAND:
                continue
            taken_titles.add(key)
            per_brand[brand] = per_brand.get(brand, 0) + 1
            out.append(c)
    return out


def to_product(c: dict, sku: str) -> dict:
    sub, spec = c["sub"], LIVE_SPECS[c["sub"]]
    rng = rng_for("fill:" + (c["asin"] or c["title"]))
    stock = spread_stock(rng, rng.randint(0, 6) if rng.random() < 0.04 else rng.choice([25, 40, 80, 120, 200, 350]))
    attrs = extract_attrs(sub, c["title"], "", "")
    if sub == "sneakers":
        attrs["sizes"] = ["5", "6", "7", "8", "9", "10", "11"][rng.randint(0, 2):][: rng.randint(4, 6)]
    elif sub in ("shirts", "dresses", "ethnic_wear"):
        attrs["sizes"] = ["XS", "S", "M", "L", "XL", "XXL"][rng.randint(0, 1):][: rng.randint(3, 5)]
    p = make_product(sku=sku, sub=sub, spec=spec, name=short_name(c["title"]), brand=brand_of(c["title"]),
                     price=c["price"], mrp=c["mrp"], rating=c["rating"], review_count=c["count"], attrs=attrs, stock=stock,
                     description=c["title"], images=image_url(c["image"]), source="amazon.in", real_reviews=[],
                     highlights=[], full_title=c["title"],
                     source_url=(f"https://www.amazon.in/dp/{c['asin']}" if c["asin"] else c["link"] or None))
    p["store_category"] = c["store_category"]
    return p


def sku_for(prefix: str, n: int, pool) -> str:
    """AAA-999 SKUs: 501-999 on the category prefix, then extra prefixes for big categories."""
    if n < 499:
        return f"{prefix}-{501 + n:03d}"
    block, num = divmod(n - 499, 900)
    return f"{pool.get(prefix + '#amz', block)}-{100 + num}"


def build(review_rows: list[dict], fill_rows: dict[str, list[tuple[list[str], list[dict]]]] | None,
          log=print) -> dict:
    """review_rows: rows of the reviews dataset; fill_rows: {dataset: [(allowed subcategories, rows)]}."""
    base = normalize_rows(review_rows)["products"] if review_rows else []
    by_sub: dict[str, list[dict]] = {}
    for p in sorted(base, key=lambda p: -quality(p["rating"], p["review_count"])):
        by_sub.setdefault(p["subcategory"], []).append(p)
    cands: dict[str, list[dict]] = {}
    seen_asins = {asin_of(p.get("source_url") or "") for p in base} - {None}
    for ds, sources in (fill_rows or {}).items():
        for allowed, rows in sources:
            for row in rows:
                sub = classify(str(row.get("name") or ""), allowed)
                if not sub:
                    continue
                c = candidate(row, sub)
                if c and c["asin"] not in seen_asins:
                    if c["asin"]:
                        seen_asins.add(c["asin"])
                    cands.setdefault(sub, []).append(c)
    products: list[dict] = []
    counts: dict[str, int] = {}
    from .showcase import PrefixPool
    pool = PrefixPool({v["prefix"] for v in LIVE_SPECS.values()} | {"DJX"})
    for sub, spec in LIVE_SPECS.items():
        mine = by_sub.get(sub, [])[:MAX_PER_SUBCATEGORY]
        titles = {re.sub(r"[^a-z0-9]+", " ", p["name"].lower()).strip() for p in mine}
        extra = pick(cands.get(sub, []), MAX_PER_SUBCATEGORY - len(mine), titles)
        n = 0
        for p in mine:                                  # renumber so both sources share one SKU range
            p["sku"] = sku_for(spec["prefix"], n, pool)
            n += 1
        for c in extra:
            mine.append(to_product(c, sku_for(spec["prefix"], n, pool)))
            n += 1
        counts[sub] = len(mine)
        products += mine
    return {"version": VERSION, "products": products, "counts": counts}


# ----------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    from ..config import load_settings
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--force", action="store_true", help="download again even if the catalog exists")
    ap.add_argument("--out", default=None, help="output file (default: data/real_catalog.json)")
    ap.add_argument("--quick", action="store_true", help="reviews dataset only (about 20 seconds)")
    args = ap.parse_args(argv)
    out = Path(args.out or load_settings().amazon_catalog_path)
    if out.exists() and not args.force:
        try:
            if json.loads(out.read_text(encoding="utf-8")).get("version") == VERSION:
                print(f"Real catalog already imported: {out} (use --force to refresh)")
                return 0
        except (OSError, ValueError):
            pass
    review_rows, used = [], None
    for ds in REVIEW_DATASETS:
        try:
            print(f"[1/2] Amazon.in listings with customer reviews: {ds}")
            review_rows = fetch_rows(ds, log=lambda m: print("   ", m.strip()))
            used = ds
            break
        except Exception as e:                      # noqa: BLE001 - try the next mirror
            print(f"    could not use {ds}: {e}")
    fill: dict[str, list] = {}
    if not args.quick:
        for ds in FILL_DATASETS:
            print(f"[2/2] Filling every category up to {MAX_PER_SUBCATEGORY} products from {ds} "
                  f"({len(SOURCES)} store categories, about {2 * DEPTH}-{4 * DEPTH} minutes)...")
            results: list = []

            def job(src):
                names, allowed, max_rows = src
                name, rows = read_source(ds, names, max_rows * DEPTH, log=lambda m: None)
                return names[0], name, allowed, rows
            with ThreadPoolExecutor(max_workers=4) as pool:
                for i, (label, name, allowed, rows) in enumerate(pool.map(job, SOURCES), 1):
                    print(f"    {i:>2}/{len(SOURCES)} {label:<34} {len(rows):>5} rows" + ("" if name else "  (not found)"))
                    if rows:
                        results.append((allowed, rows))
            if sum(len(r) for _, r in results) >= 50:
                fill[ds] = results
                break
            print(f"    {ds} returned too little data, trying the next source")
    doc = build(review_rows, fill)
    if not doc["products"]:
        print("Import skipped (no internet access, or Hugging Face is unreachable). "
              "The store keeps using the bundled real catalog (177 products).")
        return 1
    doc.update({"sources": [s for s in (used and f"huggingface.co/datasets/{used} (Amazon.in, Jan 2023, with reviews)",
                                        *[f"huggingface.co/datasets/{d} (Amazon.in, 2023)" for d in fill]) if s],
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "note": "Educational/demo use. Prices, ratings and photos as listed on Amazon.in in 2023."})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    full = sum(1 for n in doc["counts"].values() if n >= MAX_PER_SUBCATEGORY)
    print(f"\nImported {len(doc['products'])} real products into {sum(1 for n in doc['counts'].values() if n)} "
          f"categories ({full} with {MAX_PER_SUBCATEGORY}) -> {out}")
    for sub, n in sorted(doc["counts"].items(), key=lambda kv: -kv[1]):
        print(f"    {LIVE_SPECS[sub]['label']:<28} {n}")
    print("Restart the server to load them (the demo database is re-seeded automatically).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
