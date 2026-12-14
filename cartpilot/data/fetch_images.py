"""Give every product its own real photo, saved locally under data/images/.

    python -m cartpilot.data.fetch_images            # products without a photo (the generated range)
    python -m cartpilot.data.fetch_images --all      # also download CDN photos locally (DummyJSON / Amazon)
    python -m cartpilot.data.fetch_images --sub smartwatch --limit 30

Sources (no API key needed): Openverse (openly licensed photos) and Wikimedia Commons. Each product gets a
DIFFERENT photo from its own category, so ten phones no longer share one picture. Licence and creator of every
photo are written to data/images/credits.json. Restart the app afterwards (it reads data/images/ at start-up).
Needs internet; uses only the Python standard library.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request

from .catalog_spec import SUBCATEGORIES
from .media import media_dir

UA = "CartPilot/1.0 (product image fetcher; contact: owner of this demo)"
# Better search phrases than the shelf label, per subcategory (photos of the product itself).
QUERY = {
    "smartphones": ["smartphone", "android phone", "iphone"], "smartwatch": ["smartwatch", "smart watch wrist"],
    "headphones": ["headphones", "over-ear headphones"], "earbuds": ["wireless earbuds", "earphones"],
    "laptop": ["laptop computer", "notebook computer"], "tablets": ["tablet computer", "ipad"],
    "televisions": ["television set", "flat screen tv"], "smart_speakers": ["bluetooth speaker", "portable speaker"],
    "cameras": ["mirrorless camera", "digital camera"], "air_fryer": ["air fryer"], "kettles": ["electric kettle"],
    "large_appliances": ["washing machine", "front loader washing machine"], "running_shoes": ["running shoes", "sneaker running"],
    "sneakers": ["sneakers", "trainers shoes"], "backpack": ["backpack"], "yoga_mat": ["yoga mat"],
    "water_bottle": ["water bottle stainless", "reusable water bottle"], "protein_powder": ["protein powder"],
    "green_tea": ["green tea", "tea bags"], "sunscreen": ["sunscreen bottle", "sunscreen"], "diapers": ["diapers", "nappies"],
    "rain_jacket": ["rain jacket", "raincoat"], "power_bank": ["power bank"], "chargers": ["usb charger", "phone charger"],
    "computer_accessories": ["computer mouse", "wireless mouse"], "keyboards": ["mechanical keyboard", "computer keyboard"],
    "memory_storage": ["portable ssd", "external hard drive"], "fragrances": ["perfume bottle", "eau de parfum"],
    "shirts": ["t-shirt", "cotton t-shirt"], "handbags": ["handbag", "leather handbag"], "sunglasses": ["sunglasses"],
    "kettlebells": ["kettlebell"],
}


def _get(url: str, binary=False, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(4_000_000)
        return data if binary else json.loads(data.decode("utf-8", "replace"))


def openverse(q: str, want: int) -> list[dict]:
    out, page = [], 1
    while len(out) < want and page <= 4:
        u = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
            {"q": q, "page_size": 20, "page": page, "category": "photograph", "mature": "false"})
        try:
            data = _get(u)
        except Exception as e:                     # noqa: BLE001 - try the next source
            print(f"   openverse '{q}': {e}")
            break
        for r in data.get("results") or []:
            thumb = r.get("thumbnail") or r.get("url")
            if thumb:
                out.append({"url": thumb, "title": r.get("title"), "creator": r.get("creator"),
                            "license": f"{r.get('license', '')} {r.get('license_version', '')}".strip(),
                            "source": r.get("foreign_landing_url") or r.get("url")})
        if not data.get("results"):
            break
        page += 1
        time.sleep(0.4)
    return out


def commons(q: str, want: int) -> list[dict]:
    u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": min(50, want * 2),
        "gsrsearch": f"{q} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 600})
    try:
        pages = (_get(u).get("query") or {}).get("pages") or {}
    except Exception as e:                         # noqa: BLE001
        print(f"   commons '{q}': {e}")
        return []
    out = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        if ii.get("thumburl"):
            out.append({"url": ii["thumburl"], "title": p.get("title"), "creator": (meta.get("Artist") or {}).get("value", "")[:120],
                        "license": (meta.get("LicenseShortName") or {}).get("value", ""), "source": ii.get("descriptionurl")})
    return out


def candidates(sub: str, want: int) -> list[dict]:
    seen, pool = set(), []
    for q in QUERY.get(sub) or [SUBCATEGORIES.get(sub, {}).get("label", sub.replace("_", " "))]:
        for c in openverse(q, want) + (commons(q, want) if len(pool) < want else []):
            key = c["url"].split("?")[0]
            if key not in seen:
                seen.add(key)
                pool.append(c)
        if len(pool) >= want:
            break
    return pool


def candidates_for_query(q: str, want: int) -> list[dict]:
    return (openverse(q, want) or commons(q, want))[:want * 2]


def _ext(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def save(sku: str, url: str, out_dir) -> bool:
    try:
        data = _get(url, binary=True)
    except Exception:                              # noqa: BLE001
        return False
    ext = _ext(data)
    if not ext or len(data) < 4000:
        return False
    for old in out_dir.glob(sku + ".*"):
        old.unlink()
    (out_dir / (sku + ext)).write_bytes(data)
    return True


def load_products(db: str) -> list[dict]:
    con = sqlite3.connect(db)
    rows = con.execute("SELECT data FROM docs WHERE collection='products'").fetchall()
    return [json.loads(r[0]) for r in rows]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    guess = next((d for d in (os.getenv("DB_PATH"), "data/cartpilot.db", "data/showcase.db") if d and os.path.exists(d)), "data/cartpilot.db")
    ap.add_argument("--db", default=guess, help=f"app database (default {guess})")
    ap.add_argument("--all", action="store_true", help="also save CDN photos of real products locally")
    ap.add_argument("--sub", help="only this subcategory, e.g. smartwatch")
    ap.add_argument("--limit", type=int, default=0, help="at most N products per subcategory")
    ap.add_argument("--force", action="store_true", help="replace photos already downloaded")
    a = ap.parse_args(argv)
    if not os.path.exists(a.db):
        print(f"Database {a.db} not found. Start the app once (run_windows.bat), stop it, then run this again.")
        return 1
    out_dir = media_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    credits_path = out_dir / "credits.json"
    credits = json.loads(credits_path.read_text("utf-8")) if credits_path.exists() else {}
    have = {f.stem.upper() for f in out_dir.iterdir() if f.suffix.lower() in (".jpg", ".png", ".webp")}
    products = load_products(a.db)
    by_sub: dict[str, list[dict]] = {}
    for p in products:
        if a.sub and p["subcategory"] != a.sub:
            continue
        if p["sku"] in have and not a.force:
            continue
        by_sub.setdefault(p["subcategory"], []).append(p)
    used = {c.get("url") for c in credits.values()}
    total = 0
    for sub, items in sorted(by_sub.items()):
        items.sort(key=lambda p: p["sku"])
        if a.limit:
            items = items[:a.limit]
        real = [p for p in items if p.get("image") and str(p["image"]).startswith("http")]
        gen = [p for p in items if p not in real]
        if a.all:
            for p in real:
                if save(p["sku"], p["image"], out_dir):
                    credits[p["sku"]] = {"url": p["image"], "source": p.get("source_url") or p["image"], "license": "retailer image"}
                    total += 1
        if not gen:
            continue
        named = [p for p in gen if p.get("image_query")]       # e.g. fresh produce: search by the item itself
        for p in named:
            for c in candidates_for_query(p["image_query"], 3):
                if c["url"] not in used and save(p["sku"], c["url"], out_dir):
                    used.add(c["url"]); credits[p["sku"]] = c; total += 1
                    break
        gen = [p for p in gen if not p.get("image_query")]
        if not gen:
            continue
        print(f"{sub}: finding {len(gen)} different photos…")
        pool = [c for c in candidates(sub, len(gen) + 10) if c["url"] not in used]
        if not pool:
            print("   no photos found (offline?) - skipped")
            continue
        # Stable, spread-out assignment: the same product keeps the same photo across runs.
        for i, p in enumerate(gen):
            start = int(hashlib.sha1(p["sku"].encode()).hexdigest(), 16) % len(pool) if len(gen) > len(pool) else i
            for k in range(len(pool)):
                c = pool[(start + k) % len(pool)]
                if c["url"] in used and len(gen) <= len(pool):
                    continue
                if save(p["sku"], c["url"], out_dir):
                    used.add(c["url"])
                    credits[p["sku"]] = c
                    total += 1
                    break
            time.sleep(0.15)
        credits_path.write_text(json.dumps(credits, indent=1, ensure_ascii=False), "utf-8")
    credits_path.write_text(json.dumps(credits, indent=1, ensure_ascii=False), "utf-8")
    print(f"Saved {total} photo(s) to {out_dir}. Restart CartPilot to see them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
