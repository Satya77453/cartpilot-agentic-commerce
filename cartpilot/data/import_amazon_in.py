"""Import real Amazon.in listings (with photos and customer reviews) into the live catalog.

    python -m cartpilot.data.import_amazon_in            # one-time, ~20 s, needs internet
    python -m cartpilot.data.import_amazon_in --force    # re-download

Source: the public "Amazon Sales Dataset" (1,465 Amazon.in products scraped in January 2023:
names, ₹ prices, ratings, rating counts, "About this item" bullets, eight customer reviews each,
product photo and product link), read through the Hugging Face dataset-viewer API. It is used for
education and demonstration only; product photos are loaded by the browser from Amazon's image CDN.

The result is written to ``data/amazon_in_catalog.json`` and merged into the live catalog the next
time the server starts (the demo database is re-seeded automatically when the catalog changes).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ..commerce.catalog import accessory_like
from .live_catalog import LIVE_SPECS, make_product, rng_for, spread_stock

DEVICE_SUBS = {"smartphones", "tablets", "smartwatch", "earbuds", "headphones", "laptop", "televisions", "cameras",
               "smart_speakers"}

DATASETS = ["thisishv/amazon", "tuandatebayo/amazon_sale", "jason1966/ahmedsayed564_amazon-sales-dataset"]
ROWS_API = "https://datasets-server.huggingface.co/rows?dataset={ds}&config=default&split=train&offset={off}&length=100"
UA = "CartPilot-capstone/1.0 (educational demo)"

# Category path (e.g. "Electronics|WearableTechnology|SmartWatches") -> curated live subcategory.
# First match wins; paths that match nothing are skipped, so the store never shows dozens of one-item categories.
LEAF_RULES: list[tuple[str, str | None]] = [
    (r"BasicMobiles$", None),                                    # feature phones are not smartphones
    (r"\|Smartphones$", "smartphones"),
    (r"SmartWatches$|FitnessTrackers?$|WearableTechnology", "smartwatch"),
    (r"\|Tablets$", "tablets"),
    (r"\|(Traditional|Gaming|2in1)?Laptops$", "laptop"),
    (r"Televisions\|", "televisions"),
    (r"\|(On-Ear|Over-Ear)$", "headphones"),
    (r"Earpads|EarPads", "electronic_accessories"),
    (r"\|In-Ear$|Earbuds|Earphones", "earbuds"),
    (r"PowerBanks$", "power_bank"),
    (r"AirFryers$", "air_fryer"),
    (r"MixerGrinders$|JuicerMixerGrinders$|Juicers$|WetGrinders$", "mixer_grinders"),
    (r"ElectricKettles$", "kettles"),
    (r"Mobiles&Accessories\|MobileAccessories\|(Chargers|Cables)", "chargers"),
    (r"Mobiles&Accessories\|MobileAccessories", "phone_cases"),
    (r"Cables|Chargers|Adapters$|OTGAdapters", "chargers"),
    (r"Batteries|BatteryChargers|SurgeProtectors|CleaningKits|PowerAccessories", "electronic_accessories"),
    (r"MemoryCards|MicroSD|SecureDigitalCards|PenDrives|HardDisks|HardDrives|SolidState|USBFlashDrives|ExternalDevices",
     "memory_storage"),
    (r"Speakers|Soundbar|HomeTheaterSystems|AVReceivers|Amplifiers", "smart_speakers"),
    (r"Tripod|SelfieSticks|SelfieLights|Flashes|Film$|BackgroundSupports|RingLight|Lighting&Studio", "camera_accessories"),
    (r"VideoCameras|DigitalCameras|DSLR|Mirrorless|ActionCameras|DomeCameras|SecurityCameras|BulletCameras|Camcorders",
     "cameras"),
    (r"StreamingClients|RemoteControls|SatelliteReceivers|TVWall|Mounts|Projectors|3DGlasses", "tv_accessories"),
    (r"^Computers&Accessories", "computer_accessories"),
    (r"^OfficeProducts", "stationery"),
    (r"^Home&Kitchen\|Kitchen&HomeAppliances\|SmallKitchenAppliances", "kitchen_appliances"),
    (r"^Home&Kitchen\|Kitchen&Dining", "kitchen_tools"),
    (r"^Home&Kitchen\|Home(Décor|Decor)|Lighting", "home_decor"),
    (r"^Home&Kitchen\|Furniture", "furniture"),
    (r"^Home&Kitchen\|(Bedroom|Bath|Bedding|HomeTextiles)", "bedding"),
    (r"^Home&Kitchen", "home_appliances"),
    (r"^Electronics\|HomeTheater", "tv_accessories"),
    (r"^Electronics\|Mobiles", "phone_cases"),
    (r"^Electronics\|Cameras", "camera_accessories"),
    (r"^Electronics\|Headphones", "earbuds"),
    (r"^Electronics", "electronic_accessories"),
    (r"^Toys", "toys"),
    (r"^Health&PersonalCare", "grooming"),
]
_LEAF_RX = [(re.compile(rx), sub) for rx, sub in LEAF_RULES]


def map_path(path: str) -> str | None:
    for rx, sub in _LEAF_RX:
        if rx.search(path):
            return sub
    return None


COLOR_RX = re.compile(r"\(([A-Za-z][A-Za-z ]{2,24})\)\s*$")


# ----------------------------------------------------------------------------- download
def _get_json(url: str, timeout: float = 25.0) -> dict:
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"download failed: {last}")


def fetch_rows(dataset: str, log=print) -> list[dict]:
    rows: list[dict] = []
    off, total = 0, None
    while total is None or off < total:
        data = _get_json(ROWS_API.format(ds=urllib.parse.quote(dataset, safe=""), off=off))
        total = int(data.get("num_rows_total") or 0)
        batch = [r.get("row", {}) for r in data.get("rows", [])]
        if not batch:
            break
        rows += batch
        off += len(batch)
        log(f"  {dataset}: {off}/{total} rows")
    return rows


# ----------------------------------------------------------------------------- parsing
def money(s) -> float | None:
    m = re.sub(r"[^\d.]", "", str(s or ""))
    try:
        return float(m) if m else None
    except ValueError:
        return None


def to_int(s) -> int:
    m = re.sub(r"[^\d]", "", str(s or ""))
    return int(m) if m else 0


def camel_words(s: str) -> str:
    s = s.replace("&", " & ")
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def short_name(title: str) -> str:
    t = re.split(r"\s*,\s*|\s*\|\s*|\s+with\s+|\s+-\s+|\s+–\s+", title, maxsplit=1)[0].strip()
    t = COLOR_RX.sub("", t).strip() or t
    if t.count("(") > t.count(")"):                      # "Split AC (5 In 1 Convertible" -> "Split AC"
        t = t[:t.rfind("(")].strip() or t
    if len(t) < 14 and len(t.split()) < 2:
        t = title
    if len(t) > 80:
        t = t[:80].rsplit(" ", 1)[0]
    return t.strip(" ,-|")


def split_joined(s: str) -> list[str]:
    """The dataset joins the 8 reviews with bare commas; commas inside a review are followed by a space."""
    parts = [p.strip() for p in re.split(r",(?=[^\s\d])", s or "")]
    return [p for p in parts if p]


def clean_text(s: str) -> str:
    s = re.sub(r"https?://\S+", "", s or "")
    return re.sub(r"\s+", " ", s).strip(" ,")


def parse_reviews(row: dict) -> list[dict]:
    names = [n.strip() for n in str(row.get("user_name") or "").split(",")]
    ids = [i for i in str(row.get("review_id") or "").split(",") if i.strip()]
    titles = split_joined(str(row.get("review_title") or ""))
    texts = split_joined(str(row.get("review_content") or ""))
    n = max(1, len(ids) or len(names))
    while len(texts) > n:                                    # merge the shortest fragment into its neighbour
        i = min(range(1, len(texts)), key=lambda k: len(texts[k]))
        texts[i - 1] = texts[i - 1] + ", " + texts.pop(i)
    out = []
    for i, text in enumerate(texts):
        text = clean_text(text)
        if len(text) < 3:
            continue
        out.append({"stars": None, "title": clean_text(titles[i]) if i < len(titles) else "",
                    "text": text[:700], "author": (names[i] if i < len(names) else "Amazon Customer") or "Amazon Customer",
                    "date": None})
    return out


def image_url(link: str) -> list[str]:
    link = (link or "").strip()
    m = re.search(r"/images/I/([A-Za-z0-9+%-]+)\.", link)
    if not m:
        return [link] if link.startswith("http") else []
    return [f"https://m.media-amazon.com/images/I/{m.group(1)}._SL500_.jpg", link]


def extract_attrs(sub: str, title: str, about: str, leaf: str) -> dict:
    t = f"{title} {about}".lower()
    a: dict = {}
    if m := COLOR_RX.search(title):
        a["color"] = m.group(1).strip().lower()
    if sub == "smartwatch":
        a["display"] = "AMOLED" if "amoled" in t else ("LCD" if re.search(r"\b(lcd|tft|ips)\b", t) else None)
        a["calling"] = bool(re.search(r"\b(bluetooth|bt)\s*calling|\bcalling\b", t))
        a["spo2"] = "spo2" in t
        a["gps"] = bool(re.search(r"\bgps\b", t))
        if m := re.search(r"(\d{1,2})\s*days?\s*(?:of\s*)?(?:battery|backup|standby)|battery[^.|]{0,40}?(\d{1,2})\s*days", t):
            a["battery_days"] = int(m.group(1) or m.group(2))
        if m := re.search(r"(\d\.\d{1,2})\s*(?:\"|”|''|inch|-inch|in\b)", t):
            a["screen_inches"] = float(m.group(1))
    elif sub in ("headphones", "earbuds"):
        a["anc"] = bool(re.search(r"\banc\b|active noise cancel", t))
        a["wireless"] = bool(re.search(r"bluetooth|wireless|\btws\b", t))
        a["mic"] = bool(re.search(r"\bmic\b|microphone", t))
        if m := re.search(r"(\d{1,3})\s*(?:\+\s*)?(?:hrs?|hours?)\b", t):
            a["battery_hours"] = int(m.group(1))
        if sub == "headphones":
            if leaf in ("Over-Ear", "On-Ear"):
                a["type"] = leaf.lower()
            elif re.search(r"over[\s-]?(the[\s-])?ear", t):
                a["type"] = "over-ear"
            elif re.search(r"on[\s-]ear", t):
                a["type"] = "on-ear"
    elif sub == "power_bank":
        if m := re.search(r"(\d{4,5})\s*mah", t):
            a["capacity_mah"] = int(m.group(1))
        a["fast_charging"] = bool(re.search(r"fast charg|quick charg|\bpd\b|power delivery", t))
        if m := re.search(r"(\d{2,3})\s*w\b", t):
            a["wattage"] = int(m.group(1))
    elif sub == "televisions":
        if m := re.search(r"\((\d{2})\s*inch", t) or re.search(r"(\d{2})\s*(?:inch|\")", t):
            a["screen_inches"] = int(m.group(1))
        a["resolution"] = ("4K" if re.search(r"4k|ultra hd|uhd", t) else "Full HD" if "full hd" in t
                           else "HD Ready" if "hd ready" in t else None)
        a["smart"] = "smart" in t or "android" in t
    elif sub == "smartphones":
        if m := re.search(r"(\d{1,2})\s*gb\s*ram", t):
            a["ram_gb"] = int(m.group(1))
        if m := re.search(r"(\d{2,4})\s*gb\s*(?:storage|rom|internal)", t):
            a["storage_gb"] = int(m.group(1))
        a["5g"] = bool(re.search(r"\b5g\b", t))
    elif sub in ("air_fryer", "kettles"):
        if m := re.search(r"(\d(?:\.\d)?)\s*(?:l|litre|liter|ltr)s?\b", t):
            a["capacity_l"] = float(m.group(1))
    elif sub in ("chargers",):
        if m := re.search(r"(\d{2,3})\s*w\b", t):
            a["wattage"] = int(m.group(1))
        a["fast_charging"] = bool(re.search(r"fast charg|quick charg", t))
        if "type-c" in t or "type c" in t or "usb-c" in t:
            a["connector"] = "USB-C"
        elif "lightning" in t or "iphone" in t:
            a["connector"] = "Lightning"
        elif "micro usb" in t:
            a["connector"] = "Micro USB"
    elif sub == "computer_accessories":
        a["wireless"] = bool(re.search(r"wireless|bluetooth|2\.4", t))
    elif sub in ("laptop", "tablets"):
        if m := re.search(r"(\d{1,2})\s*gb\s*(?:ram|ddr|lpddr|unified)", t):
            a["ram_gb"] = int(m.group(1))
        if m := re.search(r"(\d{3,4})\s*gb\s*(?:ssd|storage|rom|emmc|nvme)|(\d)\s*tb\s*(?:ssd|hdd)", t):
            a["storage_gb"] = int(m.group(1)) if m.group(1) else int(m.group(2)) * 1024
        if m := re.search(r"(\d{2}(?:\.\d)?)\s*(?:inch|\"|-inch|cm\b)", t):
            v = float(m.group(1))
            a["screen_inches"] = round(v / 2.54, 1) if v > 20 else v
        if m := re.search(r"\b(core\s*i[3579]|ryzen\s*[3579]|m[123]\b|celeron|snapdragon|mediatek|helio|dimensity)", t):
            a["processor"] = re.sub(r"\s+", " ", m.group(1)).title().replace("I", "i", 1) if "core" in m.group(1) else m.group(1).title()
    elif sub == "large_appliances":
        a["type"] = ("Air Conditioner" if re.search(r"\bac\b|air conditioner", t) else "Refrigerator"
                     if re.search(r"refrigerator|fridge", t) else "Washing Machine" if "washing machine" in t else
                     "Dishwasher" if "dishwasher" in t else None)
        if m := re.search(r"(\d(?:\.\d)?)\s*ton", t):
            a["tonnage"] = float(m.group(1))
        if m := re.search(r"(\d)\s*star", t):
            a["energy_star"] = int(m.group(1))
        if m := re.search(r"(\d{2,3})\s*(?:l|litres?|ltr)\b", t):
            a["capacity_l"] = int(m.group(1))
        if m := re.search(r"(\d{1,2}(?:\.\d)?)\s*kg\b", t):
            a["capacity_kg"] = float(m.group(1))
        a["inverter"] = "inverter" in t
    elif sub == "cameras":
        a["type"] = ("DSLR" if "dslr" in t else "Mirrorless" if "mirrorless" in t else "Action" if re.search(r"action cam|gopro", t)
                     else "Instant" if re.search(r"instax|instant", t) else "Security" if re.search(r"cctv|security|surveillance|wi-?fi camera|dome", t)
                     else "Dashcam" if re.search(r"dash\s*cam", t) else None)
        if m := re.search(r"(\d{1,3}(?:\.\d)?)\s*mp\b", t):
            a["megapixels"] = float(m.group(1))
    elif sub in ("kitchen_appliances", "mixer_grinders", "home_appliances"):
        if m := re.search(r"(\d{3,4})\s*(?:w|watts?)\b", t):
            a["wattage"] = int(m.group(1))
        if m := re.search(r"(\d{1,2}(?:\.\d)?)\s*(?:l|litres?|liters?|ltr)\b", t):
            a["capacity_l"] = float(m.group(1))
    elif sub in ("watches", "sneakers", "shirts", "dresses", "ethnic_wear", "handbags", "sunglasses"):
        a["for"] = ("women" if re.search(r"\b(women|woman|womens|ladies|girls?)\b", t) else
                    "men" if re.search(r"\b(men|mens|man|boys?)\b", t) else None)
    return {k: v for k, v in a.items() if v is not None}


def normalize_rows(rows: list[dict], start: int = 501) -> dict:
    """Rows of the Amazon Sales Dataset -> live-catalog products (only curated subcategories)."""
    products: list[dict] = []
    counters: dict[str, int] = {}
    seen: set[str] = set()
    for row in rows:
        pid = str(row.get("product_id") or "").strip()
        title = str(row.get("product_name") or "").strip()
        price, mrp = money(row.get("discounted_price")), money(row.get("actual_price"))
        if not pid or pid in seen or not title or not price:
            continue
        try:
            rating = float(str(row.get("rating") or "").strip())
        except ValueError:
            continue
        seen.add(pid)
        path = str(row.get("category") or "")
        sub = map_path(path)
        if sub in DEVICE_SUBS and accessory_like(title):
            # "Earphone Carrying Case", "Cleaning Kit for Earbuds": accessories, not earbuds
            sub = "phone_cases" if sub in ("smartphones", "tablets", "smartwatch") else "electronic_accessories"
        if not sub or sub not in LIVE_SPECS:
            continue
        spec = LIVE_SPECS[sub]
        n = counters.get(sub, start)
        if n > 999:
            continue
        counters[sub] = n + 1
        leaf = [x for x in path.split("|") if x][-1]
        about = str(row.get("about_product") or "")
        bullets = [clean_text(b) for b in about.split("|") if clean_text(b)]
        rng = rng_for("amz:" + pid)
        stock = spread_stock(rng, 0 if rng.random() < 0.05 else rng.choice([4, 9, 15, 30, 60]))
        products.append(make_product(
            sku=f"{spec['prefix']}-{n:03d}", sub=sub, spec=spec, name=short_name(title),
            brand=brand_of(title), price=int(round(price)), mrp=int(round(mrp or price)), rating=rating,
            review_count=to_int(row.get("rating_count")), attrs=extract_attrs(sub, title, about, leaf), stock=stock,
            description=" ".join(bullets[:4])[:900] or title, images=image_url(str(row.get("img_link") or "")),
            source="amazon.in", real_reviews=parse_reviews(row), highlights=bullets[:5], full_title=title,
            source_url=str(row.get("product_link") or "") or None))
    used = {p["subcategory"] for p in products}
    return {"subcategories": {k: v for k, v in LIVE_SPECS.items() if k in used}, "products": products}


def brand_of(title: str) -> str:
    words = title.split()
    if not words:
        return "Generic"
    if words[0].lower() in {"amazon", "amazonbasics"} and len(words) > 2 and words[1].lower() == "brand":
        return " ".join(words[2:4]).strip(" -,")
    return words[0].strip(",:-|()") or "Generic"


# ----------------------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    """Kept for compatibility: the full importer (Amazon.in reviews + up to 100 products per category) lives in
    ``import_catalog``."""
    from .import_catalog import main as full_main
    return full_main(argv)


if __name__ == "__main__":
    sys.exit(main())
