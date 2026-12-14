"""Explainable content recommendations. No cross-shopper purchase history or model calls."""
from collections import Counter


def recommend(platform, cid, viewed, saved, mode="personal"):
    c = platform.commerce.customer(cid)
    prefs, rules = c.get("preferences", {}), c.get("guardrails", {})
    address = platform.commerce.address(c, None)
    pin = address["pincode"]
    products = platform.catalog.products
    cart = {i["sku"] for i in platform.commerce.cart_view(cid)["items"]}
    blocked = set(rules.get("blocked_categories", []))
    avoid = {x.lower() for x in prefs.get("avoid_brands", [])}
    fav = {x.lower() for x in prefs.get("favorite_brands", [])}
    def clean(keys):
        return list(dict.fromkeys(k for k in keys[:20] if isinstance(k,str) and k in products)) if isinstance(keys,list) else []
    viewed, saved = clean(viewed), clean(saved)
    omit = cart | set(viewed) | set(saved)
    interest, signals = Counter(), {}
    for items, weight, origin in [(viewed,4,"viewed"), (saved,6,"saved"), (sorted(cart),5,"added to cart")]:
        for rank, sku in enumerate(items):
            sub = products[sku]["subcategory"]
            interest[sub] += weight/(rank+1)
            if sub not in signals or weight/(rank+1) > signals[sub][0]:
                signals[sub] = (weight/(rank+1), origin)
    ranked = []
    for p in products.values():
        sub, brand = p["subcategory"],p["brand"].lower()
        if (p["sku"] in omit or brand in avoid or p["category"] in blocked or p.get("age_restricted")
                or not any(p["stock"].values()) or p["price"] > (rules.get("per_order_limit") or float("inf"))):
            continue
        if mode=="budget" and p["price"]>999:
            continue
        if mode=="rated" and p["rating"]<4.5:
            continue
        score = p["rating"] + min(interest[sub], 8) + (1.4 if brand in fav else 0)
        score += min(1,p["review_count"]/5000)*.25 + (1-p["price"]/max(1,p["mrp"]))*0.45
        reason = (f"Similar to {p['subcategory_label'].lower()} you {signals[sub][1]}" if sub in signals else
                  "A favourite brand" if brand in fav else f"{p['rating']} ★ · {p['review_count']:,} ratings")
        ranked.append((score,reason,p))
    ranked.sort(key=lambda r:(-r[0],r[2]["price"],r[2]["sku"]))
    result, brands, kinds = [], Counter(), Counter()
    for _,reason,p in ranked:
        if brands[p["brand"]]>=2 or kinds[p["subcategory"]] >= (3 if interest else 1):
            continue
        brands[p["brand"]]+=1
        kinds[p["subcategory"]]+=1
        view = platform.catalog.public(p,pin)
        view.pop("_injection_flags",None)
        result.append(dict(view,why=reason))
        if len(result)>=12:
            break
    return {"items":result, "personalised":bool(interest)}
