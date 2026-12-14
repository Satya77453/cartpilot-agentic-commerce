"""Synthetic customer reviews, generated deterministically per SKU so every run shows the same data.

The star split is solved to match the product's average rating, so the numbers are consistent.
Review text is tool data: agents treat it as untrusted (it is spotlighted like product descriptions).
"""
from __future__ import annotations

import hashlib
import math
import random
from datetime import date, timedelta

# Typical review themes per kind of product (what Indian shoppers praise and complain about most).
# The kind is picked from the product name first (a "large appliance" can be a washing machine or a fridge),
# then its subcategory, then its department.
T = lambda pros, cons: {"pros": pros, "cons": cons}  # noqa: E731
THEMES = {
    # ---- mobiles & wearables
    "smartphones": T(["camera quality in daylight", "battery easily lasts a day", "smooth display", "fast charging",
                      "clean software", "value for money"],
                     ["heats up while gaming", "low-light photos are average", "pre-installed apps", "no charger in the box"]),
    "tablets": T(["big, bright screen for videos", "battery life", "loud stereo speakers", "light to hold", "great for online classes"],
                 ["slow to charge", "average cameras", "lags with many apps open", "cover sold separately"]),
    "smartwatch": T(["bright, readable display", "battery lasts about a week", "clear Bluetooth calling", "accurate step count",
                     "comfortable strap"],
                    ["heart-rate readings vary", "companion app is basic", "notifications arrive late", "strap attracts dust"]),
    "phone_cases": T(["snug fit", "good grip", "camera bump is protected", "buttons easy to press"],
                     ["turns yellow over time", "slightly bulky", "attracts fingerprints"]),
    "power_bank": T(["charges my phone 2-3 times", "fast charging", "compact for travel", "solid build"],
                    ["slow to recharge itself", "gets warm while charging", "heavier than expected"]),
    "chargers": T(["charges quickly", "compact plug", "sturdy cable", "works with all my devices"],
                  ["gets warm", "cable is short", "no cable in the box"]),
    # ---- audio & electronics
    "headphones": T(["sound quality", "effective noise cancellation", "comfortable for long hours", "battery life",
                     "easy Bluetooth pairing"],
                    ["ear cups get warm", "mic quality on calls", "companion app is basic", "tight on larger heads"]),
    "earbuds": T(["sound quality", "punchy bass", "easy Bluetooth pairing", "battery with the case", "snug fit"],
                 ["mic quality on calls", "touch controls too sensitive", "case scratches easily", "fall out during runs"]),
    "smart_speakers": T(["voice assistant responds quickly", "room-filling sound", "easy setup", "controls smart lights"],
                        ["bass is thin", "needs strong Wi-Fi", "mishears commands sometimes"]),
    "televisions": T(["picture quality", "vivid colours", "smooth smart TV apps", "good sound for the size", "free installation"],
                     ["remote feels cheap", "installation visit was delayed", "speakers lack bass", "apps load slowly at times"]),
    "tv_accessories": T(["easy to install", "sturdy", "works with my TV out of the box"],
                        ["screws not included", "instructions unclear", "shorter than expected"]),
    "laptop": T(["fast, snappy performance", "battery life", "comfortable keyboard", "sharp display", "lightweight"],
                ["fan noise under load", "pre-installed software", "average webcam", "bulky charger"]),
    "computer_accessories": T(["comfortable to use", "responsive", "plug and play", "solid build"],
                              ["cable is short", "clicks are loud", "no customisation software"]),
    "memory_storage": T(["fast transfer speeds", "compact", "reliable", "value for money"],
                        ["usable capacity a bit lower", "gets warm during big copies", "cap is easy to lose"]),
    "cameras": T(["image quality", "quick autofocus", "steady video", "easy to use"],
                 ["battery drains fast", "menus are confusing", "heavy for travel"]),
    "camera_accessories": T(["sturdy", "fits my camera", "easy to carry"], ["wobbles at full height", "clips feel weak"]),
    "electronic_accessories": T(["works as described", "solid build", "value for money", "compact"],
                                ["cable is short", "finish scratches easily", "instructions unclear"]),
    # ---- appliances
    "washing_machine": T(["wash quality", "quiet operation", "spin leaves clothes nearly dry", "easy-to-use controls",
                          "installation done on time"],
                         ["long wash cycles", "vibrates on high spin", "door seal collects lint", "installation visit was delayed"]),
    "refrigerator": T(["cools quickly and evenly", "spacious shelves", "silent operation", "low power consumption",
                       "frost-free works well"],
                      ["freezer space is small", "door alarm is loud", "installation visit was delayed", "handles feel flimsy"]),
    "air_conditioner": T(["cools the room fast", "quiet indoor unit", "low electricity bill", "easy remote"],
                         ["installation charges extra", "outdoor unit is noisy", "copper pipe billed separately"]),
    "microwave": T(["heats evenly", "useful auto-cook menus", "easy to clean", "compact on the counter"],
                   ["beeps are loud", "door is stiff", "grill mode is slow"]),
    "water_purifier": T(["water tastes clean", "quick installation", "service visits on time", "compact"],
                        ["water wastage", "filter replacement cost", "slow flow"]),
    "vacuum": T(["strong suction", "lightweight", "easy to empty", "handy attachments"],
                ["short battery runtime", "noisy", "dust bin is small"]),
    "iron": T(["heats up quickly", "glides smoothly", "steam works well"], ["cord is short", "leaks water sometimes"]),
    "fan": T(["strong airflow", "quiet at night", "remote is handy", "low power use"], ["wobbles at top speed", "remote range is short"]),
    "geyser": T(["heats water quickly", "safe auto cut-off", "compact"], ["installation charges extra", "takes space in the bathroom"]),
    "home_appliances": T(["works as described", "solid build", "easy to use", "energy efficient", "value for money"],
                         ["a bit noisy", "cord is short", "manual is unclear"]),
    "kitchen_appliances": T(["easy to use", "solid build", "easy to clean", "saves time", "value for money"],
                            ["bigger than expected", "slight smell on first use", "manual is unclear"]),
    "air_fryer": T(["crispy food with little oil", "easy-to-clean basket", "quick preheat", "presets work well", "family-size basket"],
                   ["basket coating may wear", "takes counter space", "plastic smell on first use"]),
    "mixer_grinders": T(["powerful motor", "grinds fine masalas", "sturdy jars", "easy to clean"],
                        ["loud", "lid leaks at high speed", "motor heats up on long runs"]),
    "kettles": T(["boils water fast", "auto shut-off works", "pours without dripping", "easy to clean"],
                 ["plastic smell at first", "lid is hard to open", "outer body gets hot"]),
    # ---- fashion
    "shirts": T(["soft fabric", "true to size", "colour stays after washing", "neat stitching", "looks smart"],
                ["shrinks a little after washing", "creases easily", "sleeves slightly long"]),
    "dresses": T(["lovely fabric", "flattering fit", "looks like the photos", "comfortable all day"],
                 ["runs small", "colour slightly different", "needs ironing"]),
    "ethnic_wear": T(["rich colour", "comfortable fabric", "neat embroidery", "perfect for festivals"],
                     ["colour bleeds in the first wash", "dupatta is thin", "runs small"]),
    "sneakers": T(["very comfortable", "good cushioning", "lightweight", "true to size", "good grip"],
                  ["needs a few days to break in", "sole wears fast", "runs half a size small"]),
    "watches": T(["looks premium", "comfortable strap", "keeps accurate time", "great for gifting"],
                 ["strap is stiff at first", "glass scratches easily", "dial smaller than expected"]),
    "sunglasses": T(["proper UV protection", "lightweight", "stylish frame", "fits well"],
                    ["lenses scratch easily", "case is flimsy", "frame feels tight"]),
    "handbags": T(["spacious", "neat stitching", "looks premium", "useful compartments"],
                  ["strap is thin", "colour differs slightly", "smell at first"]),
    "jewellery": T(["looks elegant", "lightweight", "great for gifting", "no skin irritation"],
                   ["plating fades over time", "clasp is weak", "smaller than expected"]),
    # ---- beauty
    "makeup": T(["rich pigmentation", "long-lasting", "blends easily", "shade matches the photo"],
                ["dries out quickly", "shade darker than shown", "small quantity"]),
    "skin_care": T(["gentle on skin", "non-greasy", "absorbs quickly", "visible results in a few weeks"],
                   ["fragrance is strong", "small bottle for the price", "pump stops working"]),
    "fragrances": T(["long-lasting", "pleasant scent", "good projection", "elegant bottle"],
                    ["fades after a few hours", "strong alcohol note at first", "pricey"]),
    "grooming": T(["sharp blades", "long battery backup", "even trim", "easy to clean"],
                  ["noisy", "attachments feel loose", "slow to charge"]),
    # ---- home & kitchen
    "kitchen_tools": T(["sturdy", "easy to clean", "comfortable grip", "value for money"],
                       ["rusts if left wet", "smaller than expected", "coating scratches"]),
    "home_decor": T(["looks elegant", "good finish", "matches the photos", "makes the room feel warm"],
                    ["smaller than expected", "packaging could be better", "colour slightly different"]),
    "furniture": T(["sturdy", "easy assembly", "good finish", "comfortable"],
                   ["assembly takes time", "a screw was missing", "wobbles slightly"]),
    "bedding": T(["soft fabric", "fits the mattress well", "colours stay bright", "breathable"],
                 ["pilling after a few washes", "thinner than expected", "shrinks a little"]),
    "stationery": T(["writes smoothly", "good paper quality", "value for money"], ["ink smudges", "pages are thin"]),
    # ---- grocery
    "groceries": T(["great taste", "fresh stock", "good packaging", "value for money", "consistent quality"],
                   ["price went up", "pack arrived dented", "short expiry on some packs"]),
    "snacks": T(["tasty", "crunchy and fresh", "good for tea-time", "value for money"],
                ["too salty", "small pack", "price went up"]),
    "beverages": T(["great taste", "refreshing", "good packaging", "value for money"],
                   ["too sweet", "price went up", "bottle arrived dented"]),
    "protein_powder": T(["mixes easily", "good taste", "no bloating", "authenticity check works"],
                        ["too sweet", "lumps in cold water", "pricey per serving"]),
    # ---- sports, pets, toys
    "sports_equipment": T(["durable", "good grip", "value for money", "great for beginners"],
                          ["grip wears out", "heavier than expected", "no carry bag"]),
    "fitness": T(["sturdy", "comfortable grip", "good for home workouts", "value for money"],
                 ["rubber smell at first", "edges curl", "slippery when sweaty"]),
    "pet_supplies": T(["my pet loves it", "good quality", "value for money", "easy to clean"],
                      ["strong smell", "smaller than expected", "bag is hard to reseal"]),
    "toys": T(["kids love it", "safe materials", "keeps them busy for hours", "good for learning"],
              ["small parts", "batteries not included", "colours fade"]),
    # ---- department fallbacks
    "mobiles": None, "electronics": None, "appliances": None, "fashion": None, "beauty": None,
    "home_kitchen": T(["easy to clean", "solid build", "value for money", "does exactly what it says", "compact"],
                      ["manual is unclear", "bigger than expected", "handle gets warm", "slight smell on first use"]),
    "grocery": T(["great taste", "fresh stock", "good packaging", "value for money", "consistent quality"],
                 ["price went up", "pack arrived dented", "flavour a bit strong", "short expiry on some packs"]),
    "household": T(["cleans well", "pleasant fragrance", "lasts long", "gentle on clothes and hands"],
                   ["fragrance too strong", "cap leaks", "pricier than local brands"]),
    "personal_care": T(["gentle on skin", "non-greasy", "light fragrance", "a little goes a long way"],
                       ["small bottle for the price", "slight white cast", "pump stops working"]),
    "baby": T(["no rashes", "very absorbent", "good fit", "soft material"], ["size runs small", "pricey per piece", "tabs loosen at night"]),
    "pet": T(["my dog loves it", "good for digestion", "shinier coat", "value for money"],
             ["kibble too big for small dogs", "strong smell", "bag hard to reseal"]),
    "sports": T(["great grip", "comfortable thickness", "durable", "easy to carry"], ["rubber smell at first", "slippery when sweaty", "edges curl"]),
    "generic": T(["works as described", "good build quality", "value for money", "quick delivery"],
                 ["packaging could be better", "instructions unclear", "slightly smaller than expected"]),
}
THEMES["mobiles"] = THEMES["smartphones"]
THEMES["electronics"] = THEMES["electronic_accessories"]
THEMES["appliances"] = THEMES["home_appliances"]
THEMES["fashion"] = THEMES["shirts"]
THEMES["beauty"] = THEMES["skin_care"]

# Product-name hints that pick a narrower kind than the subcategory (checked in order).
KIND_BY_NAME = [
    (r"washing machine|washer|front load|top load", "washing_machine"),
    (r"refrigerator|fridge|double door|single door", "refrigerator"),
    (r"\bac\b|air conditioner|split ac|window ac|inverter ac", "air_conditioner"),
    (r"microwave|\botg\b|oven", "microwave"),
    (r"water purifier|\bro\b|\buv\b purifier", "water_purifier"),
    (r"vacuum|robot cleaner", "vacuum"),
    (r"\biron\b|steam iron|garment steamer", "iron"),
    (r"ceiling fan|table fan|pedestal fan|tower fan|\bfan\b", "fan"),
    (r"geyser|water heater", "geyser"),
    (r"air fryer", "air_fryer"),
    (r"mixer|grinder|juicer", "mixer_grinders"),
    (r"kettle", "kettles"),
    (r"trimmer|shaver|razor", "grooming"),
    (r"earbuds|airdopes|\btws\b|earphones", "earbuds"),
    (r"headphone|headset", "headphones"),
    (r"smart ?watch|fitness band", "smartwatch"),
    (r"power ?bank", "power_bank"),
    (r"protein|whey", "protein_powder"),
]


def theme_kind(product: dict) -> str:
    import re
    name = (product.get("name") or "").lower()
    sub, cat = product.get("subcategory") or "", product.get("category") or ""
    for rx, kind in KIND_BY_NAME:
        if re.search(rx, name):
            return kind
    if sub in THEMES:
        return sub
    return cat if cat in THEMES else "generic"


ATTRIBUTE_PROS = [
    (lambda a: (a.get("battery_hours") or 0) >= 30, lambda a: f"long battery life, {a['battery_hours']} h claimed"),
    (lambda a: a.get("anc") is True, lambda a: "effective noise cancellation"),
    (lambda a: a.get("waterproof") is True, lambda a: "properly waterproof"),
    (lambda a: a.get("eco_friendly") is True, lambda a: "eco-friendly materials"),
    (lambda a: a.get("bpa_free") is True, lambda a: "BPA-free, no plastic taste"),
    (lambda a: a.get("hypoallergenic") is True, lambda a: "suits sensitive skin"),
    (lambda a: a.get("vegan") is True, lambda a: "genuinely vegan"),
    (lambda a: a.get("gps") is True, lambda a: "accurate GPS"),
    (lambda a: a.get("non_slip") is True, lambda a: "doesn't slip"),
    (lambda a: (a.get("capacity_l") or 0) >= 4, lambda a: f"roomy {a['capacity_l']} L capacity"),
]

NAMES = ["Aarav", "Ananya", "Rohan", "Isha", "Vikram", "Sneha", "Karthik", "Pooja", "Rahul", "Divya", "Arjun", "Meghna",
         "Siddharth", "Nisha", "Aditya", "Kavya", "Manoj", "Lakshmi", "Farhan", "Neha"]


def _distribution(avg: float) -> dict[str, int]:
    """Star split (percent) whose mean equals the average rating: shares ∝ exp(beta * stars)."""
    def mean(beta: float) -> float:
        w = [math.exp(beta * k) for k in range(1, 6)]
        return sum(k * x for k, x in zip(range(1, 6), w)) / sum(w)
    lo, hi = -5.0, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if mean(mid) < avg else (lo, mid)
    w = [math.exp(lo * k) for k in range(1, 6)]
    pct = [round(100 * x / sum(w)) for x in w]
    pct[4] += 100 - sum(pct)
    return {str(k): pct[k - 1] for k in range(5, 0, -1)}


THEME_LEXICON = [
    ("sound quality", r"\b(sound|audio|bass|music)\b"), ("battery life", r"\bbattery|backup|charge lasts"),
    ("build quality", r"\b(build|sturdy|durable|quality|solid|premium)\b"), ("value for money", r"\b(value|worth|price|money|cheap|affordable)\b"),
    ("comfort and fit", r"\b(comfortable|comfort|fit|fits|size)\b"), ("display", r"\b(display|screen|brightness|picture)\b"),
    ("charging speed", r"\b(fast charg|charging speed|charges? (?:fast|quickly))"), ("delivery and packaging", r"\b(deliver|packag|shipping|arrived)\w*"),
    ("ease of use", r"\b(easy|simple|user friendly|setup)\b"), ("looks and design", r"\b(look|looks|design|stylish|beautiful|color|colour)\b"),
    ("taste and freshness", r"\b(taste|tasty|fresh|flavou?r)\b"), ("connectivity", r"\b(bluetooth|connect|pairing|wifi|signal)\w*"),
    ("installation and service", r"\b(install|installation|technician|demo visit|service)\w*"),
    ("cooling", r"\b(cool|cooling|chill)\w*"), ("noise level", r"\b(noise|noisy|silent|quiet|vibrat)\w*"),
    ("wash quality", r"\b(wash quality|washes|stains?|spin)\b"),
]
AUDIO_KINDS = {"headphones", "earbuds", "smart_speakers", "televisions", "smartphones", "tablets", "laptop", "smartwatch",
               "electronic_accessories", "electronics", "mobiles", "cameras"}
ONLY_FOR = {"sound quality": AUDIO_KINDS, "connectivity": AUDIO_KINDS | {"computer_accessories", "chargers", "power_bank"},
            "cooling": {"refrigerator", "air_conditioner", "fan", "laptop"},
            "wash quality": {"washing_machine"}, "taste and freshness": {"groceries", "snacks", "beverages", "grocery", "protein_powder"}}
NEGATIVE = r"\b(not|no|stopped|poor|bad|worst|disappoint|issue|problem|broke|defect|waste|slow|lag|fake|return|unhappy|never)\w*"


def real_reviews_for(product: dict) -> dict:
    """Summarise the product's real customer reviews (Amazon.in / DummyJSON) without inventing any."""
    import re
    revs = product.get("real_reviews") or []
    n = max(1, len(revs))
    liked, disliked = [], []
    kind = theme_kind(product)
    for theme, rx in THEME_LEXICON:
        if theme in ONLY_FOR and kind not in ONLY_FOR[theme]:
            continue
        hits = [r for r in revs if re.search(rx, ((r.get("title") or "") + " " + r["text"]).lower())]
        if not hits:
            continue
        neg = [r for r in hits if (r.get("stars") or 5) <= 2 or re.search(NEGATIVE, r["text"].lower())]
        pos = len(hits) - len(neg)
        if pos:
            liked.append({"theme": theme, "mentioned_by_pct": round(100 * pos / n)})
        if neg:
            disliked.append({"theme": theme, "mentioned_by_pct": round(100 * len(neg) / n)})
    liked.sort(key=lambda x: -x["mentioned_by_pct"])
    disliked.sort(key=lambda x: -x["mentioned_by_pct"])
    stars = [r["stars"] for r in revs if r.get("stars")]
    if len(stars) >= 20:   # a handful of written reviews can't stand in for the full rating split
        split = {str(k): round(100 * sum(1 for s in stars if s == k) / len(stars)) for k in range(5, 0, -1)}
    else:
        split = _distribution(float(product["rating"]))
    source = {"amazon.in": "Amazon.in customer reviews", "dummyjson": "DummyJSON product reviews"}.get(
        product.get("source"), "customer reviews")
    highlights = [{"stars": r.get("stars"), "title": r.get("title") or "", "text": r["text"][:600],
                   "author": r.get("author") or "Customer", "date": r.get("date"), "verified_purchase": True}
                  for r in revs[:6]]
    return {"sku": product["sku"], "name": product["name"], "average_rating": float(product["rating"]),
            "review_count": product["review_count"], "written_reviews": len(revs), "star_split_pct": split,
            "star_split_basis": "written reviews" if len(stars) >= 20 else "estimated from the average rating",
            "liked": liked[:4], "disliked": disliked[:3], "highlights": highlights,
            "note": f"Real {source} ({len(revs)} written reviews; themes counted from their text)."}


def reviews_for(product: dict, today: date, samples: int = 4) -> dict:
    if product.get("real_reviews"):
        return real_reviews_for(product)
    rng = random.Random(int(hashlib.sha256(product["sku"].encode()).hexdigest()[:8], 16))
    avg = float(product["rating"])
    attrs = product.get("attributes", {})
    themes = THEMES[theme_kind(product)]
    attr_pros = [label(attrs) for cond, label in ATTRIBUTE_PROS if cond(attrs)]
    pro_pool = attr_pros + [p for p in rng.sample(themes["pros"], len(themes["pros"]))]
    pros = []
    for i, theme in enumerate(pro_pool[:3]):
        share = (0.62 - 0.12 * i) * (avg - 2.5) / 2.5 + rng.uniform(-0.04, 0.04)
        pros.append({"theme": theme, "mentioned_by_pct": max(8, round(100 * share))})
    cons = []
    praised = {w for x in pros for w in x["theme"].split() if len(w) > 4}
    con_pool = [x for x in rng.sample(themes["cons"], len(themes["cons"])) if not praised & set(x.split())]
    con_pool += [x for x in themes["cons"] if x not in con_pool]
    for theme in con_pool[:2]:
        share = (5.2 - avg) * rng.uniform(0.05, 0.11)
        cons.append({"theme": theme, "mentioned_by_pct": max(2, round(100 * share))})
    dist = _distribution(avg)
    highlights = []
    stars_pool = [int(k) for k, v in dist.items() for _ in range(max(1, v // 5))]
    for i in range(samples):
        stars = 5 if i == 0 else (2 if i == samples - 1 and avg < 4.7 else rng.choice(stars_pool))
        if stars >= 4:
            a = pros[i % len(pros)]
            b = pros[(i + 1) % len(pros)]
            title = f"{a['theme'][:1].upper()}{a['theme'][1:]}"
            text = f"{title} is the highlight for me, and {b['theme']} too. " + rng.choice(
                ["Would buy again.", "Worth the price.", "Exactly as described.", "Using it daily for a month now."])
        elif stars == 3:
            a, c = rng.choice(pros), rng.choice(cons)
            title = "Decent, with one catch"
            text = f"Good {a['theme']}, but {c['theme']}. Okay for the price."
        else:
            c = rng.choice(cons)
            title = f"{c['theme'][:1].upper()}{c['theme'][1:]}"
            text = f"Disappointed: {c['theme']}. Customer support was helpful though."
        highlights.append({"stars": stars, "title": title, "text": text, "author": f"{rng.choice(NAMES)} {chr(65 + rng.randrange(26))}.",
                           "date": (today - timedelta(days=rng.randint(3, 120))).isoformat(), "verified_purchase": True})
    return {"sku": product["sku"], "name": product["name"], "average_rating": avg, "review_count": product["review_count"],
            "star_split_pct": dist, "liked": pros, "disliked": cons, "highlights": highlights,
            "note": "Written reviews aren't part of this product's imported data, so these themes are modelled from its "
                    "rating and typical feedback for this kind of product."}
