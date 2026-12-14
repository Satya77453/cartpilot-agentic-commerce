"""One comparison rule shared by the storefront and conversational agent."""
import math
import re
from ..trust.policy import inr


def choose(items, query=""):
    prices = [p["price"] for p in items]
    reviews = max(p["reviews"] for p in items) or 1

    def score(p):
        value = 1 - (p["price"] - min(prices)) / max(1, max(prices) - min(prices))
        speed = 1 - min(p["delivery_days"] if p["in_stock"] else 9, 9) / 9
        return (0.45*(p["rating"]-3)/2 + 0.25*value
                + 0.15*math.log10(p["reviews"]+1)/math.log10(reviews+1)
                + 0.15*speed - int(not p["in_stock"]))

    label, rank = "overall value", score
    if re.search(r"cheap|lowest price|save money|budget", query):
        label, rank = "lowest price", lambda p: -p["price"]
    elif re.search(r"fastest|soonest|quickest", query):
        label, rank = "earliest delivery", lambda p: -p["delivery_days"]
    elif re.search(r"qualit|durab|reliab|long.?last|build|sturdy|premium|well made", query):
        # Quality = how satisfied many buyers are: rating shrunk towards 4.0 when there are few ratings.
        label = "build quality"
        rank = lambda p: (p["rating"] * p["reviews"] + 4.0 * 50) / (p["reviews"] + 50)
    elif re.search(r"rated|ratings?", query):
        label, rank = "customer ratings", lambda p: p["rating"]
    missing = "Quality here = rating weighted by how many buyers rated it. " if label == "build quality" else ""
    for rx, key, name in [("battery", "battery_hours", "battery life"), ("gaming|latency", "low_latency", "low latency"),
                          ("gym|workout|waterproof", "waterproof", "water resistance"), ("anc|noise cancell", "anc", "noise cancellation")]:
        if re.search(rx, query):
            if all(isinstance(p["attributes"].get(key), (int,float)) for p in items) and any(p["attributes"][key] for p in items):
                label, rank = name, lambda p: p["attributes"][key]
            else:
                missing = f"I can't verify {name} across these models. "
            break
    ordered = sorted(items, key=lambda p: (rank(p), score(p)), reverse=True)
    win = ordered[0]
    facts = [f"{win['rating']}★ from {win['reviews']:,} ratings."]
    if len(ordered) > 1:
        alt = ordered[1]
        diff = win["price"] - alt["price"]
        cost = f"{inr(abs(diff))} " + ("more" if diff > 0 else "less") if diff else "the same"
        facts.append(f"It costs {cost} compared with {alt['name']} ({alt['sku']}, {alt['rating']}★).")
        a,b = win["attributes"],alt["attributes"]
        if a.get("battery_hours") and b.get("battery_hours"):
            facts.append(f"Battery life is {a['battery_hours']} vs {b['battery_hours']} hours.")
        for k in ("low_latency","waterproof","anc","mic","wireless"):
            if k in a and k in b and a[k] != b[k]:
                feature = {"anc":"active noise cancellation", "waterproof":"water resistance",
                           "mic":"a microphone", "wireless":"wireless connectivity"}.get(k,k.replace("_"," "))
                facts.append(f"Only {(win if a[k] else alt)['sku']} lists {feature}.")
        if label == "overall value":
            facts.append("I weighted ratings 45%, price 25%, rating count 15% and delivery 15%.")
    else:
        facts.append("It's the only eligible option.")
    return win, missing + " ".join(facts), label


# ------------------------------------------------------------------ human-style shortlisting
GOAL_RX = [
    ("budget", r"budget[- ]?friendly|\bcheap(?:est)?\b|affordable|economical|inexpensive|low[- ]cost|pocket[- ]friendly|"
               r"\bbudget\b(?!\s*(?:of|is)?\s*(?:rs|inr|₹)?\s*\d)|low price|least expensive"),
    ("value", r"value for money|worth (?:the |my |every )?(?:money|price|penny|rupee)|best value|bang for|good deal"),
    ("premium", r"premium|luxury|high[- ]end|top[- ]end|flagship"),
    ("top_rated", r"best rated|top rated|highest rated|best reviewed|most loved"),
]


def detect_goal(text: str) -> str | None:
    t = (text or "").lower()
    return next((g for g, rx in GOAL_RX if re.search(rx, t)), None)


def _trust(p, prior=4.0, k=50):
    """Rating you can trust: few ratings are pulled towards an average 4.0."""
    return (p["rating"] * p["reviews"] + prior * k) / (p["reviews"] + k)


def shortlist(items: list[dict], goal: str, n: int = 3) -> tuple[list[dict], list[dict]]:
    """Narrow a wide set of matches the way a careful shopper would, one visible step at a time.
    Returns (picks, steps); each step is {"text", "kept"} so the UI can show the reasoning."""
    steps: list[dict] = []
    pool = [p for p in items if p.get("in_stock", True)]
    if not pool:
        return [], steps

    def step(text):
        steps.append({"text": text, "kept": len(pool)})

    step(f"Looked at all {len(items)} matches, not just the first few")
    if goal in ("budget", "value"):
        pool.sort(key=lambda p: p["price"])
        step(f"Sorted cheapest first: {inr(pool[0]['price'])} to {inr(pool[-1]['price'])}")
        for bar in (4.0, 3.8, 3.5):
            good = [p for p in pool if p["rating"] >= bar]
            if len(good) >= min(n, len(pool)):
                break
        if good and len(good) < len(pool):
            dropped = len(pool) - len(good)
            pool = good
            step(f"Removed {dropped} rated below {bar}★ (cheap is not worth it if buyers are unhappy)")
        trusted = [p for p in pool if p["reviews"] >= 30]
        if len(trusted) >= min(n, len(pool)) and len(trusted) < len(pool):
            dropped = len(pool) - len(trusted)
            pool = trusted
            step(f"Removed {dropped} with too few ratings to trust (under 30)")
        if not pool:
            return [], steps
        prices = sorted(p["price"] for p in pool)
        cap = prices[max(0, (len(prices) - 1) // 2)] if goal == "budget" else prices[min(len(prices) - 1, (len(prices) * 3) // 4)]
        cap = min(cap, prices[0] * (3 if goal == "budget" else 4))      # a "budget" pick is never luxury-priced
        band = [p for p in pool if p["price"] <= cap]
        if len(band) < len(pool):
            pool = band
            step(f"Kept the affordable band: up to {inr(cap)} (about {3 if goal == 'budget' else 4}× the cheapest good option)")
        lo, hi = min(p["price"] for p in pool), max(p["price"] for p in pool)
        wprice = 0.7 if goal == "budget" else 0.45

        def value(p):
            if hi <= lo:
                cheap = 1
            elif goal == "budget":     # budget: every rupee counts the same
                cheap = 1 - (p["price"] - lo) / (hi - lo)
            else:                      # value: a 2x price must buy clearly more rating
                cheap = 1 - (math.log(p["price"]) - math.log(lo)) / (math.log(hi) - math.log(lo))
            return wprice * cheap + (1 - wprice) * (_trust(p) - 3) / 2
        pool.sort(key=value, reverse=True)
        step("Ranked by value: " + ("price first, then trusted rating" if goal == "budget" else "trusted rating for the price"))
    elif goal == "premium":
        pool.sort(key=lambda p: (-_trust(p), -p["price"]))
        top = [p for p in pool if p["rating"] >= 4.3] or pool
        if len(top) < len(pool):
            pool = top
            step("Kept only 4.3★ and above")
        step("Ranked by trusted rating, then build (price as a tie-break)")
    else:  # top_rated
        pool.sort(key=_trust, reverse=True)
        step("Ranked by trusted rating (rating weighted by how many buyers rated it)")
    picks = pool[:n]
    if picks:
        step(f"Shortlisted {len(picks)}: " + "; ".join(f"{p['name'][:40]} {inr(p['price'])} {p['rating']}★" for p in picks))
    return picks, steps
