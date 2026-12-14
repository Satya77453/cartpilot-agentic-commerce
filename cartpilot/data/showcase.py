"""Reproducible fictional inventory for the storefront. Never used to score the benchmark."""
import os

from .catalog_spec import BENCHMARK_SUBCATEGORIES
from .live_catalog import LIVE_SPECS, build_live, derive_specs, make_product, rng_for, spread_stock

# Display name, entry price, step per equipment tier, family of brands.
RANGES = {
    "headphones": ("Wireless Headphones", 1399, 1100, 0),
    "earbuds": ("Wireless Earbuds", 799, 570, 0),
    "smartwatch": ("Smartwatch", 1199, 850, 0),
    "smartphones": ("5G Smartphone", 8999, 4300, 0),
    "laptop": ("Laptop", 27999, 9500, 0),
    "tablets": ("Tablet", 7999, 2900, 0),
    "televisions": ("Smart TV", 9999, 6500, 0),
    "smart_speakers": ("Bluetooth Speaker", 799, 690, 0),
    "cameras": ("Mirrorless Camera", 24999, 8500, 0),
    "air_fryer": ("Air Fryer", 2299, 600, 1),
    "large_appliances": ("Front Load Washing Machine", 18999, 3400, 1),
    "kettles": ("Electric Kettle", 649, 210, 1),
    "running_shoes": ("Running Shoes", 1299, 590, 2),
    "sneakers": ("Sneakers", 999, 420, 2),
    "backpack": ("Backpack", 799, 430, 2),
    "yoga_mat": ("Yoga Mat", 499, 180, 2),
    "water_bottle": ("Steel Water Bottle", 399, 110, 1),
    "protein_powder": ("Protein Powder", 949, 390, 3),
    "green_tea": ("Green Tea", 129, 60, 3),
    "sunscreen": ("Sunscreen", 249, 90, 3),
    "diapers": ("Diapers", 329, 100, 3),
    "rain_jacket": ("Rain Jacket", 1199, 500, 2),
    "power_bank": ("Power Bank", 799, 330, 0),
    "chargers": ("USB-C Charger", 399, 190, 0),
    "computer_accessories": ("Wireless Mouse", 499, 430, 0),
    "keyboards": ("Mechanical Keyboard", 1199, 760, 0),
    "memory_storage": ("Portable SSD", 2699, 1450, 0),
    "fragrances": ("Eau de Parfum", 699, 550, 3),
    "shirts": ("Cotton T-Shirt", 349, 160, 2),
    "handbags": ("Handbag", 1099, 620, 2),
    "sunglasses": ("Sunglasses", 699, 370, 2),
    "kettlebells": ("Kettlebell", 799, 350, 2),
}
BRANDS = [
    "Auralis Orbyte Voltune Arcwire Lumio Norva Klair".split(),
    "Kivora Homera Sennel Nestora Avenlo Everden Calora".split(),
    "Strivo Paceform Rivena Northloop Fernway Veloce Outlane".split(),
    "Bloomwell Arovia Sunmere Kindly Verdora Livelle Herblyn".split(),
]
SERIES = ["Air", "Drift", "Edge", "Flow", "Core", "Pulse", "Aura", "Peak"]
# More makers per family so large catalogues stay varied (brand x series x tier = thousands of distinct models).
EXTRA_BRANDS = [
    "Zentro Nimbus Quanta Pixora Sonix Vyra Helix Tesvo Kyro Omnix Lyric Fluxa Radix Corvo".split(),
    "Hearthly Casaro Domus Plenti Cookwell Aurum Kitchora Brava Velvetta Ovanta Lumea Sapor Ferro Nuvella".split(),
    "Trailo Kinetix Aerofit Momentum Stridex Urbano Zephyr Ridgeway Motive Altus Summitra Kadence Vantor Swiftly".split(),
    "Purely Organika Mistral Dewdrop Botaniq Saffra Kaya Ojas Tulsi Amara Prakriti Rasa Vedha Shuddhi".split(),
]
SERIES_X = SERIES + ["Neo", "Prime", "Ultra", "Lite", "Max", "Nova", "Zen", "Vibe"]
COLOURS = ["black", "blue", "white", "green", "red", "pink", "grey", "silver", "navy", "teal", "beige", "purple"]


def target_per_category() -> int:
    """Products per category (CATALOG_TARGET in .env, default 1000; 100 keeps the old small demo)."""
    try:
        return max(100, min(5000, int(os.getenv("CATALOG_TARGET", "1000"))))
    except ValueError:
        return 1000


def specs_for(sub, t, b):
    # Equipment tier and brand index affect features independently.
    i = (t+b) % 3
    colors = ["black", "blue", "white", "green", "red", "pink", "grey"]
    d = {"color": colors[b]}
    if sub in ("headphones","earbuds","smart_speakers"):
        d.update(wireless=True, battery_hours=16+t*6+b*2, waterproof=b%2==0, mic=True)
        if sub != "smart_speakers":
            d.update(anc=t>=2 or b in (1,4), type="over-ear" if sub=="headphones" else "in-ear", low_latency=b%2==1)
        else:
            d.update(wattage=10+5*t)
    elif sub == "smartwatch":
        d.update(display="AMOLED" if t>=2 or b%2 else "LCD", gps=t>=3 or b==1, battery_days=t+b+4, calling=b!=3, waterproof=True)
    elif sub in ("smartphones","tablets","laptop"):
        d.update(ram_gb=([8,8,16,16,16,24,32,32] if sub=="laptop" else [4,6,8,8,8,12,12,16])[t],
                 storage_gb=([256,512,512,512,1024,1024,1024,2048] if sub=="laptop" else [64,128,128,256,256,256,512,512])[t],
                 display="AMOLED" if t>3 else "LCD", battery_hours=7+t+b)
        if sub=="laptop":
            d.update(gaming=t>=4, processor=["Ryzen 5","Core i5","Ryzen 7","Core i7"][t//2])
        else:
            d.update(capacity_mah=(4800 if sub=="smartphones" else 7000)+t*100)
    elif sub=="televisions":
        d.update(screen_inches=[32,40,43,50,55,55,65,75][t],resolution="4K" if t>1 else "Full HD",smart=True)
    elif sub=="cameras":
        d.update(megapixels=[20,24,26,32,36,40,42,48][t],video="4K" if t<6 else "6K")
    elif sub in ("air_fryer","kettles"):
        d.update(capacity_l=(3+t*.5 if sub=="air_fryer" else round(1+t*.2,1)),wattage=1100+t*100,auto_shutoff=True)
    elif sub=="large_appliances":
        d.update(capacity_kg=6+t*.5,inverter=t>=2,spin_rpm=900+t*100)
    elif sub in ("running_shoes","sneakers","rain_jacket","shirts"):
        d.update(sizes=["S","M","L","XL"] if sub in ("shirts","rain_jacket") else [str(x) for x in range(5+b%2,11+i)],
                 waterproof=sub=="rain_jacket" or (sub=="running_shoes" and b%2==0), breathable=True)
    elif sub=="backpack":
        d.update(capacity_l=18+t*3, waterproof=b%2==0, laptop_sleeve=True)
    elif sub=="yoga_mat":
        d.update(thickness_mm=4+t,non_slip=True,eco_friendly=b%2==0,material=["TPE","cork","natural rubber"][i])
    elif sub=="water_bottle":
        d.update(capacity_l=[.5,.75,1][i],material="steel",bpa_free=True,insulated=t>2)
    elif sub=="protein_powder":
        d=dict(vegan=b%2==0,type="plant" if b%2==0 else "whey",weight_kg=[.5,1,1.5,2][t//2],flavour=["chocolate","vanilla","mango"][i])
    elif sub=="green_tea":
        d=dict(bags=[25,50,100,150][t//2],organic=b%2==0,flavour=["lemon","mint","tulsi"][i])
    elif sub=="sunscreen":
        d=dict(spf=30 if t<2 else 50,fragrance_free=b%2==0,sensitive_skin=b!=3,volume_ml=40+t*10)
    elif sub=="diapers":
        d=dict(size=["S","M","L","XL"][b%4],pieces=20+t*6,hypoallergenic=b!=2,style="pants")
    elif sub=="power_bank":
        d.update(capacity_mah=[10000,20000,30000,40000][t//2],wattage=18+5*t,fast_charging=True)
    elif sub=="chargers":
        d.update(wattage=[20,25,30,33,45,65,80,100][t],fast_charging=True)
    elif sub in ("computer_accessories","keyboards"):
        d.update(wireless=True,battery_hours=40+15*t,backlit=t>2)
    elif sub=="memory_storage":
        d.update(storage_gb=[256,512,1024,2048][t//2],read_mbps=500+150*t)
    elif sub=="fragrances":
        d=dict(volume_ml=30+t*10,notes=["citrus","amber","floral"][i])
    elif sub=="handbags":
        d.update(material=["canvas","vegan leather","nylon"][i],pockets=t+1)
    elif sub=="sunglasses":
        d.update(polarized=t>=2,uv_protection="UV400",frame_mm=50+t)
    elif sub=="kettlebells":
        d.update(weight_kg=4+t*2,material="cast iron")
    return d


class PrefixPool:
    """Extra 3-letter SKU prefixes for big categories, never shared between categories."""
    LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def __init__(self, taken):
        self.taken = set(taken)
        self.given: dict[tuple[str, int], str] = {}

    def get(self, prefix: str, block: int) -> str:
        key = (prefix, block)
        prefix = prefix.split("#")[0]
        if key not in self.given:
            cands = [prefix[:2] + c for c in self.LETTERS] + [prefix[0] + a + c for a in self.LETTERS for c in self.LETTERS] + \
                    [a + b + c for a in self.LETTERS for b in self.LETTERS for c in self.LETTERS]
            alt = next(c for c in cands if c not in self.taken)
            self.taken.add(alt)
            self.given[key] = alt
        return self.given[key]


POOL: PrefixPool | None = None


def _sku(prefix: str, n: int) -> str:
    """SKUs keep the AAA-999 shape the agents understand: 801-999 on the category prefix, then extra prefixes."""
    if n < 199:
        return f"{prefix}-{801 + n}"
    block, num = divmod(n - 199, 900)
    return f"{POOL.get(prefix, block)}-{100 + num}"


def build_showcase(path=None):
    _, products, info = build_live(path)
    base = {**BENCHMARK_SUBCATEGORIES, **LIVE_SPECS}
    base["sunscreen"]={**base["sunscreen"], "prefix":"SPF"}
    for sub,cat,label,prefix,words in (
        ("keyboards","electronics","Keyboards","KBD",["keyboard","keyboards","mechanical keyboard"]),
        ("kettlebells","sports","Kettlebells","KBL",["kettlebell","kettlebells"])):
        base[sub]=dict(category=cat,label=label,prefix=prefix,emoji="◆",synonyms=words)
    base["computer_accessories"]={**base["computer_accessories"],"synonyms":[w for w in base["computer_accessories"]["synonyms"] if w!="keyboard"]}
    base["running_shoes"]={**base["running_shoes"],"synonyms":["running shoes","running shoe","jogging shoes","running trainers"]}
    seen = {p["sku"] for p in products}
    global POOL
    POOL = PrefixPool({x.split("-")[0] for x in seen} | {v.get("prefix") for v in base.values() if v.get("prefix")})
    counts = {}
    for p in products:
        counts[p["subcategory"]] = counts.get(p["subcategory"],0)+1
    added = 0
    for sub,(noun,start,step,family) in RANGES.items():
        spec = base[sub]
        target = target_per_category()
        brands = BRANDS[family] + EXTRA_BRANDS[family]
        for n in range(target * 2 if target > 100 else 56):   # 100 = the original small demo
            if counts.get(sub,0)>=target:
                break
            if n < 56:
                t,b = divmod(n,7)
                brand, series = BRANDS[family][b], SERIES[(t+b)%8]
            else:
                t, rest = n % 8, n // 8
                bi, si = rest % len(brands), (rest // len(brands)) % len(SERIES_X)
                b, brand, series = bi % 7, brands[bi], SERIES_X[(si + bi) % len(SERIES_X)]
            sku = _sku(spec["prefix"], n)
            if sku in seen:
                continue
            seen.add(sku)
            counts[sub]=counts.get(sub,0)+1
            rng=rng_for(sku)
            attrs=specs_for(sub,t,b)
            if n >= 56 and "color" in attrs:
                attrs["color"] = COLOURS[(n // 8) % len(COLOURS)]
            price=start+step*t+int(step*b/70)*10
            name=f"{brand} {series} {t+1} {noun}"
            bullets=[f"{k.replace('_',' ').title()} · {', '.join(v) if isinstance(v,list) else v}" for k,v in attrs.items() if v is not False]
            products.append(make_product(sku=sku,sub=sub,spec=spec,name=name,brand=brand,price=price,
                mrp=round(price/rng.uniform(.57,.92)),rating=rng.uniform(3.7,4.95),review_count=rng.randint(35,4900),
                attrs=attrs,stock=spread_stock(rng,rng.randint(40,600) if rng.random() > .04 else rng.randint(0,6)),description=" · ".join(bullets),
                images=[], source="showcase",real_reviews=[],highlights=bullets,
                consumable_days=30 if sub in ("diapers","green_tea","protein_powder","sunscreen") else None))
            added+=1
    from .expand import expand_to
    extra = expand_to(products, base, target_per_category(), POOL) if target_per_category() > 100 else 0
    return derive_specs(base,products),products,{**info,"simulated":added+extra}
