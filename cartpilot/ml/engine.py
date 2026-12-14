"""CartPilot recommendation engine: six small models and a learned ranker, in pure Python.

Pipeline (the same two-stage shape large stores use):

1. Training data  - real orders from the store plus simulated shopper sessions (``_simulate``). The simulator knows
   shopper archetypes and which products go together; the models do NOT. They only see the sessions.
2. Candidate models
   * Popularity           - rating x review volume (the baseline every recommender must beat)
   * Content (TF-IDF)     - cosine similarity of product text and specs ("similar items")
   * Association rules   - support / confidence / lift between kinds ("frequently bought together")
   * Markov chain        - P(next kind | last kind), Laplace-smoothed ("what shoppers buy next")
   * BPR matrix factorisation - implicit-feedback latent factors over kind x price tier ("for you")
   * Price affinity       - where in each category's price range this shopper buys (percentile fit)
3. Ranker - logistic regression trained on the sessions (next item = positive, sampled items = negatives).
   It learns how much to trust each model. Then MMR re-ranking keeps the list diverse, and guardrails
   (stock, blocked categories, avoided brands, spend limit) run last.
4. Offline evaluation - held-out shoppers, sampled ranking (1 positive + 49 negatives): HR@10, NDCG@10, MRR for
   every model alone and for the hybrid.

Everything is deterministic (fixed seed) and runs in a few seconds without numpy.
"""
from __future__ import annotations

import bisect
import math
import random
import re
import threading
import time
from collections import Counter, defaultdict

from .knowledge import COMPLEMENTS, ESSENTIALS, PERSONAS

FEATURES = ["lift", "markov", "bpr", "content", "brand", "price_fit", "rating", "popularity", "co_bought"]
MODEL_OF = {"lift": "assoc", "confidence": "assoc", "markov": "markov", "bpr": "bpr", "content": "content",
            "brand": "content", "price_fit": "price", "rating": "popularity", "popularity": "popularity",
            "co_bought": "assoc"}
MODELS = {
    "popularity": ("Popularity", "Rating × review volume. The baseline."),
    "content": ("Content similarity (TF-IDF)", "Cosine similarity of names, brands and specs."),
    "assoc": ("Association rules", "Support, confidence and lift between categories and items."),
    "markov": ("Markov chain", "P(next category | last category), Laplace-smoothed."),
    "bpr": ("BPR matrix factorisation", "Implicit-feedback latent factors (k=8) over category × price tier."),
    "price": ("Price affinity", "Where in each category's price range this shopper buys."),
    "hybrid": ("Hybrid ranker (logistic regression)", "Learns how much to trust each model, then MMR for diversity."),
}
STOP = {"for", "with", "and", "the", "of", "in", "to", "a", "an", "by", "on", "pack", "new", "set", "-", "x"}
TOKEN_RX = re.compile(r"[a-z0-9]+")


def _sig(x: float) -> float:
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, x))))


def tier_of(pct: float) -> str:
    return "low" if pct < .34 else "high" if pct > .66 else "mid"


class RecEngine:
    def __init__(self, platform, users: int = 1200, seed: int = 7):
        self.p = platform
        self.users, self.seed = users, seed
        self.ready = False
        self.lock = threading.Lock()
        self.stats: dict = {}
        self._vec: dict[str, dict[str, float]] = {}
        self._pct: dict = {}

    # ================================================================== data
    def _index(self) -> None:
        products = self.p.catalog.products
        self.products = products
        self.by_kind: dict[str, list[dict]] = defaultdict(list)
        for p in products.values():
            self.by_kind[p["subcategory"]].append(p)
        self.prices = {k: sorted(x["price"] for x in v) for k, v in self.by_kind.items()}
        self._pct: dict = {}
        self.label = {k: v[0].get("subcategory_label") or k.replace("_", " ").title() for k, v in self.by_kind.items()}

        def pop(p):
            return (p["rating"] or 0) * math.log1p(p.get("review_count") or 0)
        self.pool = {k: sorted((p for p in v if any(p["stock"].values()) and not p.get("age_restricted")),
                               key=lambda p: (-pop(p), p["sku"]))[:150] for k, v in self.by_kind.items()}
        self.max_pop = max((pop(p) for p in products.values()), default=1) or 1
        # inverse document frequency over the whole catalog
        df: Counter = Counter()
        for p in products.values():
            df.update(set(self._tokens(p)))
        n = max(1, len(products))
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
        self._vec = {}

    def pct(self, p: dict) -> float:
        key = (p["subcategory"], p["price"])
        v = self._pct.get(key)
        if v is None:
            arr = self.prices.get(p["subcategory"]) or [p["price"]]
            lo, hi = bisect.bisect_left(arr, p["price"]), bisect.bisect_right(arr, p["price"])
            v = self._pct[key] = (lo + .5 * (hi - lo)) / len(arr)
        return v

    def quantile(self, kind: str, q: float) -> int:
        arr = self.prices.get(kind) or [0]
        return arr[min(len(arr) - 1, max(0, int(q * (len(arr) - 1))))]

    @staticmethod
    def _tokens(p: dict) -> list[str]:
        words = [w for w in TOKEN_RX.findall(f"{p['name']} {p['subcategory']}".lower()) if w not in STOP and len(w) > 1]
        words.append("brand:" + p["brand"].lower())
        for k, v in (p.get("attributes") or {}).items():
            if isinstance(v, bool):
                if v:
                    words.append(f"has:{k}")
            elif isinstance(v, (int, float)):
                words.append(f"{k}:{round(math.log1p(abs(v)), 0)}")
            elif isinstance(v, str) and len(v) < 30:
                words.append(f"{k}:{v.lower()}")
        return words

    def vec(self, sku: str) -> dict[str, float]:
        v = self._vec.get(sku)
        if v is None:
            p = self.products.get(sku)
            if not p:
                return {}
            tf = Counter(self._tokens(p))
            v = {t: (1 + math.log(c)) * self.idf.get(t, 1.0) for t, c in tf.items()}
            norm = math.sqrt(sum(x * x for x in v.values())) or 1
            v = {t: x / norm for t, x in v.items()}
            if len(self._vec) > 60000:
                self._vec.clear()
            self._vec[sku] = v
        return v

    def cos(self, a: str, b: str) -> float:
        va, vb = self.vec(a), self.vec(b)
        if len(va) > len(vb):
            va, vb = vb, va
        return sum(x * vb.get(t, 0.0) for t, x in va.items())

    # ================================================================== simulator
    def _pick(self, rng: random.Random, kind: str, tier: float, brands: set[str]) -> dict | None:
        pool = self.pool.get(kind) or []
        if not pool:
            return None
        weights = []
        for p in pool:
            w = max(.05, (p["rating"] or 3) - 2.5) ** 2 * math.exp(-((self.pct(p) - tier) ** 2) / (2 * .12 ** 2))
            if p["brand"] in brands:
                w *= 3
            weights.append(w + 1e-9)
        return rng.choices(pool, weights)[0]

    def _simulate(self) -> list[dict]:
        rng = random.Random(self.seed)
        kinds = {k for k, v in self.pool.items() if v}
        personas = []
        for pid, label, emoji, share, tier, ks in PERSONAS:
            ks = {k: w for k, w in ks.items() if k in kinds}
            if ks:
                personas.append((pid, share, tier, ks))
        if not personas:      # tiny or unusual catalog: one generic archetype over whatever exists
            personas = [("value", 1.0, .5, {k: 1 for k in kinds})]
        sessions = []
        for u in range(self.users):
            pid, _, tier0, ks = rng.choices(personas, [x[1] for x in personas])[0]
            tier = min(.95, max(.05, rng.gauss(tier0, .15)))
            for s in range(rng.randint(2, 4)):
                kind = rng.choices(list(ks), list(ks.values()))[0]
                first = self._pick(rng, kind, tier, set())
                if not first:
                    continue
                seq, seen = [first], {kind}
                for _ in range(rng.choice([1, 1, 2, 2, 3, 4])):
                    last = seq[-1]["subcategory"]
                    comp = {k: w for k, w in COMPLEMENTS.get(last, {}).items() if k in kinds and k not in seen}
                    if comp and rng.random() < .65:
                        kind = rng.choices(list(comp), list(comp.values()))[0]
                    else:
                        free = {k: w for k, w in ks.items() if k not in seen}
                        if not free:
                            break
                        kind = rng.choices(list(free), list(free.values()))[0]
                    nxt = self._pick(rng, kind, tier, {x["brand"] for x in seq} if rng.random() < .35 else set())
                    if nxt:
                        seq.append(nxt)
                        seen.add(kind)
                sessions.append({"user": f"sim{u}", "persona": pid, "skus": [x["sku"] for x in seq], "real": False})
        return sessions

    def _real_sessions(self) -> list[dict]:
        out = []
        for o in sorted(self.p.store.list("orders"), key=lambda o: o.get("placed_at") or ""):
            skus = [i["sku"] for i in o.get("items", []) if i.get("sku") in self.products]
            if skus:
                out.append({"user": o.get("customer_id") or "?", "persona": None, "skus": skus, "real": True})
        return out

    # ================================================================== training
    def train(self) -> dict:
        with self.lock:
            t0 = time.time()
            self._index()
            sims = self._simulate()
            real = self._real_sessions()
            test_users = {f"sim{u}" for u in range(self.users) if u % 5 == 0}
            train = [s for s in sims if s["user"] not in test_users] + real * 3      # real orders count three times
            test = [s for s in sims if s["user"] in test_users]
            self._fit_counts(train)
            self._fit_bpr(train)
            self.persona_centroids = self._centroids(train)
            self.weights = self._fit_ranker(train)
            self.ready = True
            self.metrics = self._evaluate(test)
            self.stats = {"trained_at": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - t0, 2),
                          "products": len(self.products), "kinds": len(self.by_kind),
                          "sessions": len(sims), "sim_users": self.users, "real_orders": len(real),
                          "train_sessions": len(train), "test_sessions": len(test),
                          "interactions": sum(len(s["skus"]) for s in train)}
            return self.stats

    def _fit_counts(self, sessions: list[dict]) -> None:
        self.n_sessions = len(sessions) or 1
        self.kind_n: Counter = Counter()
        self.pair_n: dict[str, Counter] = defaultdict(Counter)
        self.trans: dict[str, Counter] = defaultdict(Counter)
        self.item_co: dict[str, Counter] = defaultdict(Counter)
        self.item_n: Counter = Counter()
        for s in sessions:
            kinds = [self.products[x]["subcategory"] for x in s["skus"]]
            ks = set(kinds)
            self.kind_n.update(ks)
            for a in ks:
                for b in ks:
                    if a != b:
                        self.pair_n[a][b] += 1
            for a, b in zip(kinds, kinds[1:]):
                if a != b:
                    self.trans[a][b] += 1
            uniq = list(dict.fromkeys(s["skus"]))
            self.item_n.update(uniq)
            for a in uniq:
                for b in uniq:
                    if a != b:
                        self.item_co[a][b] += 1
        self.n_kinds = max(1, len(self.by_kind))

    def lift(self, a: str, b: str) -> float:
        n_ab = self.pair_n.get(a, {}).get(b, 0)
        if not n_ab:
            return 0.0
        return n_ab * self.n_sessions / (self.kind_n[a] * self.kind_n[b])

    def confidence(self, a: str, b: str) -> float:
        return self.pair_n.get(a, {}).get(b, 0) / self.kind_n[a] if self.kind_n.get(a) else 0.0

    def markov(self, a: str, b: str) -> float:
        row = self.trans.get(a)
        total = sum(row.values()) if row else 0
        return ((row or {}).get(b, 0) + .1) / (total + .1 * self.n_kinds)

    # ---------------------------------------------------------------- BPR
    def token(self, p: dict) -> str:
        return f"{p['subcategory']}|{tier_of(self.pct(p))}"

    def _fit_bpr(self, sessions: list[dict], k: int = 8, epochs: int = 10, lr: float = .07, reg: float = .01) -> None:
        rng = random.Random(self.seed + 1)
        user_items: dict[str, set[str]] = defaultdict(set)
        for s in sessions:
            for sku in s["skus"]:
                user_items[s["user"]].add(self.token(self.products[sku]))
        tokens = sorted({f"{kd}|{t}" for kd in self.by_kind for t in ("low", "mid", "high")})
        self.V = {t: [rng.gauss(0, .1) for _ in range(k)] for t in tokens}
        self.Vb = {t: 0.0 for t in tokens}
        U = {u: [rng.gauss(0, .1) for _ in range(k)] for u in user_items}
        pairs = [(u, i) for u, items in user_items.items() for i in items]
        self.bpr_loss = []
        for ep in range(epochs):
            rng.shuffle(pairs)
            loss = 0.0
            for u, i in pairs:
                j = rng.choice(tokens)
                if j in user_items[u]:
                    continue
                uu, vi, vj = U[u], self.V[i], self.V[j]
                x = self.Vb[i] - self.Vb[j] + sum(a * (b - c) for a, b, c in zip(uu, vi, vj))
                g = 1 - _sig(x)
                loss += -math.log(_sig(x) + 1e-9)
                self.Vb[i] += lr * (g - reg * self.Vb[i])
                self.Vb[j] += lr * (-g - reg * self.Vb[j])
                for f in range(k):
                    a, b, c = uu[f], vi[f], vj[f]
                    uu[f] += lr * (g * (b - c) - reg * a)
                    vi[f] += lr * (g * a - reg * b)
                    vj[f] += lr * (-g * a - reg * c)
            self.bpr_loss.append(round(loss / max(1, len(pairs)), 4))
        self.U = U
        self.k = k

    def fold_in(self, skus: list[str]) -> list[float] | None:
        """A shopper the model never saw: average the factors of what they hold (item-based fold-in)."""
        vs = [self.V.get(self.token(self.products[s])) for s in skus if s in self.products]
        vs = [v for v in vs if v]
        if not vs:
            return None
        return [sum(v[f] for v in vs) / len(vs) for f in range(self.k)]

    def bpr(self, uvec: list[float] | None, p: dict) -> float:
        if not uvec:
            return .5
        t = self.token(p)
        v = self.V.get(t)
        return _sig(self.Vb.get(t, 0) + sum(a * b for a, b in zip(uvec, v))) if v else .5

    def _centroids(self, sessions: list[dict]) -> dict[str, list[float]]:
        by: dict[str, list] = defaultdict(list)
        for s in sessions:
            if s["persona"] and s["user"] in self.U:
                by[s["persona"]].append(self.U[s["user"]])
        return {pid: [sum(v[f] for v in vs) / len(vs) for f in range(self.k)] for pid, vs in by.items() if vs}

    # ================================================================== features + ranker
    def context(self, skus: list[str], history: list[str] | None = None) -> dict:
        skus = [s for s in dict.fromkeys(skus) if s in self.products]
        hist = [s for s in dict.fromkeys(history or []) if s in self.products]
        items = [self.products[s] for s in skus]
        basis = items or [self.products[s] for s in hist]
        return {"skus": skus, "kinds": {p["subcategory"] for p in items},
                "last": items[-1]["subcategory"] if items else (self.products[hist[-1]]["subcategory"] if hist else None),
                "brands": {p["brand"] for p in items}, "uvec": self.fold_in(skus + hist),
                "tier": sum(self.pct(p) for p in basis) / len(basis) if basis else .5}

    def features(self, ctx: dict, p: dict) -> list[float]:
        kind = p["subcategory"]
        kinds = [k for k in ctx["kinds"] if k != kind]
        lift = max((self.lift(k, kind) for k in kinds), default=0.0)
        mk = self.markov(ctx["last"], kind) if ctx["last"] and ctx["last"] != kind else 0.0
        content = max((self.cos(s, p["sku"]) for s in ctx["skus"][-4:]), default=0.0)
        co = max((self.item_co.get(s, {}).get(p["sku"], 0) for s in ctx["skus"]), default=0)
        return [math.log1p(lift), mk * 4, self.bpr(ctx["uvec"], p), content,
                1.0 if p["brand"] in ctx["brands"] else 0.0,
                math.exp(-((self.pct(p) - ctx["tier"]) ** 2) / (2 * .15 ** 2)),
                ((p["rating"] or 3) - 3) / 2,
                (p["rating"] or 0) * math.log1p(p.get("review_count") or 0) / self.max_pop,
                math.log1p(max(0, co - 2)) / 3]      # 1-2 co-purchases is noise, not a pattern

    def score(self, f: list[float]) -> float:
        return self.weights[0] + sum(w * x for w, x in zip(self.weights[1:], f))

    def _negatives(self, rng: random.Random, pos: dict, n_same: int, n_other: int) -> list[dict]:
        out = []
        same = self.pool.get(pos["subcategory"]) or []
        kinds = [k for k, v in self.pool.items() if v]
        for _ in range(n_same):
            if same:
                c = rng.choice(same)
                if c["sku"] != pos["sku"]:
                    out.append(c)
        for _ in range(n_other):
            k = rng.choice(kinds)
            if k != pos["subcategory"]:
                out.append(rng.choice(self.pool[k]))
        return out

    def _fit_ranker(self, sessions: list[dict], epochs: int = 5, lr: float = .08, reg: float = 1e-4) -> list[float]:
        rng = random.Random(self.seed + 2)
        rows = []
        for s in rng.sample(sessions, min(len(sessions), 1600)):
            for t in range(1, len(s["skus"])):
                ctx = self.context(s["skus"][:t])
                pos = self.products[s["skus"][t]]
                rows.append((self.features(ctx, pos), 1))
                for neg in self._negatives(rng, pos, 2, 3):
                    rows.append((self.features(ctx, neg), 0))
        w = [0.0] * (len(FEATURES) + 1)
        for ep in range(epochs):
            rng.shuffle(rows)
            for f, y in rows:
                g = y - _sig(w[0] + sum(a * b for a, b in zip(w[1:], f)))
                w[0] += lr * g
                for i, x in enumerate(f):
                    w[i + 1] += lr * (g * x - reg * w[i + 1])
        self.ranker_rows = len(rows)
        return w

    # ================================================================== evaluation
    def _evaluate(self, test: list[dict], max_cases: int = 350) -> dict:
        rng = random.Random(self.seed + 3)
        cases = [(s, t) for s in test for t in range(1, len(s["skus"]))]
        cases = rng.sample(cases, min(len(cases), max_cases))
        idx = {f: i for i, f in enumerate(FEATURES)}
        scorers = {
            "popularity": lambda f: f[idx["popularity"]] + .2 * f[idx["rating"]],
            "content": lambda f: f[idx["content"]] + f[idx["brand"]] * .1,
            "assoc": lambda f: f[idx["lift"]] + f[idx["co_bought"]],
            "markov": lambda f: f[idx["markov"]],
            "bpr": lambda f: f[idx["bpr"]],
            "price": lambda f: f[idx["price_fit"]],
            "hybrid": self.score,
        }
        acc = {m: {"hr": 0.0, "ndcg": 0.0, "mrr": 0.0} for m in scorers}
        for s, t in cases:
            ctx = self.context(s["skus"][:t])
            pos = self.products[s["skus"][t]]
            cands = [pos] + self._negatives(rng, pos, 19, 30)
            feats = [self.features(ctx, c) for c in cands]
            for m, fn in scorers.items():
                sc = [fn(f) for f in feats]
                greater = sum(1 for x in sc[1:] if x > sc[0])
                ties = sum(1 for x in sc[1:] if x == sc[0])
                rank = greater + ties / 2            # expected rank under random tie-breaking
                if rank < 10:
                    acc[m]["hr"] += 1
                    acc[m]["ndcg"] += 1 / math.log2(rank + 2)
                acc[m]["mrr"] += 1 / (rank + 1)
        n = max(1, len(cases))
        out = {m: {k: round(v / n, 3) for k, v in r.items()} for m, r in acc.items()}
        return {"cases": len(cases), "candidates": 50, "models": out}

    # ================================================================== serving
    def ensure(self) -> "RecEngine":
        if not self.ready:
            self.train()
        return self

    def _eligible(self, cid: str | None):
        if not cid:
            return lambda p: any(p["stock"].values()) and not p.get("age_restricted")
        c = self.p.commerce.customer(cid)
        prefs, rules = c.get("preferences", {}), c.get("guardrails", {})
        avoid = {x.lower() for x in prefs.get("avoid_brands", [])}
        blocked = set(rules.get("blocked_categories", []))
        limit = rules.get("per_order_limit") or float("inf")
        return lambda p: (any(p["stock"].values()) and not p.get("age_restricted") and p["brand"].lower() not in avoid
                          and p["category"] not in blocked and p["price"] <= limit)

    def _explain(self, ctx: dict, p: dict, f: list[float]) -> tuple[str, list[dict]]:
        contrib = {name: self.weights[i + 1] * f[i] for i, name in enumerate(FEATURES)}
        by_model: dict[str, float] = defaultdict(float)
        for name, v in contrib.items():
            by_model[MODEL_OF[name]] += max(0.0, v)
        total = sum(by_model.values()) or 1
        signals = [{"model": m, "label": MODELS[m][0].split(" (")[0], "share": round(v / total, 2)}
                   for m, v in sorted(by_model.items(), key=lambda kv: -kv[1]) if v / total >= .06]
        kind, lbl = p["subcategory"], lambda k: self.label.get(k, k).lower()
        # Lead with the strongest *relationship* to what the shopper holds; taste / price / rating only as fallback.
        relation = {k: contrib[k] for k in ("co_bought", "lift", "markov", "brand", "content") if contrib[k] > .05}
        co_n = max((self.item_co.get(s, {}).get(p["sku"], 0) for s in ctx["skus"]), default=0)
        top = max(relation, key=relation.get) if relation else max(("bpr", "price_fit", "rating"), key=lambda k: contrib[k])
        anchor = max(ctx["kinds"] - {kind}, key=lambda k: self.lift(k, kind), default=None)
        co = max(ctx["skus"], key=lambda s: self.item_co.get(s, {}).get(p["sku"], 0), default=None)
        if top == "co_bought" and co and co_n >= 3:
            why = f"Bought together with {self.products[co]['name'][:40]} by {self.item_co[co][p['sku']]} shoppers"
        elif top == "lift" and anchor and self.lift(anchor, kind) > 1:
            why = (f"{round(self.confidence(anchor, kind) * 100)}% of shoppers with {lbl(anchor)} also buy {lbl(kind)} "
                   f"({self.lift(anchor, kind):.1f}× more likely than average)")
        elif top == "markov" and ctx["last"]:
            why = f"Shoppers usually buy {lbl(kind)} next after {lbl(ctx['last'])}"
        elif top == "brand":
            why = f"Same brand as your {p['brand']} item - they work together"
        elif top == "content":
            why = "Very close in specs to what you're looking at"
        elif top == "price_fit":
            why = f"Priced where you usually buy ({round(self.pct(p) * 100)}th percentile of {lbl(kind)})"
        elif top == "bpr":
            why = "Shoppers with a taste like yours rate this kind highly"
        else:
            why = f"{p['rating']}★ from {p.get('review_count', 0):,} ratings"
        if top != "price_fit" and f[FEATURES.index("price_fit")] > .6:
            why += " · fits your price range"
        return why, signals

    def _view(self, p: dict, pin: str | None, why: str, signals: list[dict], score: float) -> dict:
        v = self.p.catalog.public(p, pin)
        v.pop("_injection_flags", None)
        v.update(why=why, signals=signals, score=round(score, 3))
        return v

    def rank(self, ctx: dict, cid: str | None, exclude: set[str], n: int = 8, kinds: list[str] | None = None,
             per_kind: int = 40, mmr: float = .72) -> list[tuple[float, dict, list[float]]]:
        ok = self._eligible(cid)
        if kinds is None:
            scores = Counter()
            for k in self.by_kind:
                if k in ctx["kinds"]:
                    continue
                scores[k] = (max((math.log1p(self.lift(a, k)) for a in ctx["kinds"]), default=0)
                             + (self.markov(ctx["last"], k) * 4 if ctx["last"] else 0)
                             + (self.bpr(ctx["uvec"], {"subcategory": k, "price": self.quantile(k, ctx["tier"])}) if ctx["uvec"] else 0))
            kinds = [k for k, _ in scores.most_common(8)]
        cands = []
        for k in kinds:
            for p in (self.pool.get(k) or [])[:per_kind]:
                if p["sku"] not in exclude and ok(p):
                    f = self.features(ctx, p)
                    cands.append((self.score(f), p, f))
        cands.sort(key=lambda c: (-c[0], c[1]["sku"]))
        cands = cands[:120]
        picked: list[tuple[float, dict, list[float]]] = []
        seen_kinds: set[str] = set()
        while cands and len(picked) < n:            # Maximal Marginal Relevance: relevance minus redundancy
            fresh = [c for c in cands if c[1]["subcategory"] not in seen_kinds] or cands   # one per kind first

            def gain(c):
                red = max((1.0 if c[1]["subcategory"] == q[1]["subcategory"] else .5 * self.cos(c[1]["sku"], q[1]["sku"])
                           for q in picked), default=0.0)
                return mmr * _sig(c[0]) - (1 - mmr) * red
            best = max(fresh, key=gain)
            seen_kinds.add(best[1]["subcategory"])
            picked.append(best)
            cands.remove(best)
        return picked

    # ---------------------------------------------------------------- public API
    def for_cart(self, cid: str, extra: list[str] | None = None, n: int = 8) -> dict:
        self.ensure()
        cart = self.p.commerce.cart_view(cid)
        skus = [li["sku"] for li in cart["items"]] + [s for s in (extra or []) if s in self.products]
        hist = self._history(cid)
        ctx = self.context(skus, hist)
        pin = self._pin(cid)
        if not skus:
            nb = self.next_buy(cid)
            return {"items": nb["items"], "bundle": None, "essentials": [], "context": [], "mode": "next_buy",
                    "headline": "Picked from your order history" if hist else "Popular right now"}
        picks = self.rank(ctx, cid, set(skus), n)
        items = []
        for sc, p, f in picks:
            why, sig = self._explain(ctx, p, f)
            items.append(self._view(p, pin, why, sig, sc))
        essentials = []
        for kind in ctx["kinds"]:
            need, reason = ESSENTIALS.get(kind, (None, ""))
            if need and need not in ctx["kinds"] and self.pool.get(need):
                best = self.rank(ctx, cid, set(skus), 1, kinds=[need])
                if best:
                    v = self._view(best[0][1], pin, reason, [{"model": "rule", "label": "Rule", "share": 1.0}], best[0][0])
                    essentials.append({"for": self.label.get(kind, kind), "kind": self.label.get(need, need), "reason": reason, "item": v})
        bundle = None
        anchor = max((self.products[s] for s in skus), key=lambda p: p["price"])
        adds = []
        for it in items:
            if it["subcategory"] not in {a["subcategory"] for a in adds} and it["subcategory"] != anchor["subcategory"]:
                adds.append(it)
            if len(adds) == 2:
                break
        if adds:
            bundle = {"anchor": self._view(anchor, pin, "In your cart", [], 0),
                      "items": adds, "total": anchor["price"] + sum(a["price"] for a in adds),
                      "add_total": sum(a["price"] for a in adds),
                      "title": f"Complete your {self.label.get(anchor['subcategory'], 'setup').lower()} setup"}
        return {"items": items, "bundle": bundle, "essentials": essentials[:2], "mode": "cart",
                "context": [{"sku": s, "name": self.products[s]["name"]} for s in skus[:6]],
                "headline": f"Goes with your cart ({len(skus)} item{'s' if len(skus) != 1 else ''})"}

    def for_skus(self, skus: list[str], n: int = 8) -> dict:
        """Model Lab playground: recommendations for any basket, with each model's raw signal."""
        self.ensure()
        skus = [s for s in skus if s in self.products]
        if not skus:
            return {"items": [], "basket": []}
        ctx = self.context(skus)
        out = []
        for sc, p, f in self.rank(ctx, None, set(skus), n):
            why, sig = self._explain(ctx, p, f)
            v = self._view(p, None, why, sig, sc)
            v["features"] = {name: round(x, 3) for name, x in zip(FEATURES, f)}
            out.append(v)
        return {"items": out, "basket": [{"sku": s, "name": self.products[s]["name"], "kind": self.label.get(self.products[s]["subcategory"])}
                                         for s in skus]}

    def for_product(self, sku: str, cid: str | None = None) -> dict:
        self.ensure()
        p = self.products.get(sku)
        if not p:
            return {"together": [], "similar": []}
        pin = self._pin(cid) if cid else None
        ctx = self.context([sku], self._history(cid) if cid else [])
        together = []
        for sc, q, f in self.rank(ctx, cid, {sku}, 6):
            why, sig = self._explain(ctx, q, f)
            together.append(self._view(q, pin, why, sig, sc))
        ok = self._eligible(cid)
        same = [q for q in self.by_kind.get(p["subcategory"], []) if q["sku"] != sku and ok(q)]
        pp = self.pct(p)
        scored = sorted(((.6 * self.cos(sku, q["sku"]) + .25 * math.exp(-((self.pct(q) - pp) ** 2) / (2 * .15 ** 2))
                          + .15 * ((q["rating"] or 3) - 3) / 2, q) for q in same[:1500]), key=lambda t: (-t[0], t[1]["sku"]))
        similar, names = [], set()
        for s, q in scored:
            key = q.get("variant_of") or q["name"][:28]
            if key in names:
                continue
            names.add(key)
            d = q["price"] - p["price"]
            diff = f"₹{abs(d):,} cheaper" if d < 0 else f"₹{d:,} more" if d > 0 else "same price"
            similar.append(self._view(q, pin, f"Similar specs · {diff} · {q['rating']}★",
                                      [{"model": "content", "label": "Content similarity", "share": .6},
                                       {"model": "price", "label": "Price affinity", "share": .25}], s))
            if len(similar) == 8:
                break
        return {"together": together, "similar": similar}

    def next_buy(self, cid: str, n: int = 6) -> dict:
        self.ensure()
        hist = self._history(cid)
        pin = self._pin(cid)
        if not hist:
            ok = self._eligible(cid)
            tops = []
            for k, pool in self.pool.items():
                best = next((p for p in pool if ok(p)), None)
                if best:
                    tops.append(best)
            tops.sort(key=lambda p: -(p["rating"] * math.log1p(p.get("review_count") or 0)))
            return {"items": [self._view(p, pin, "Popular with shoppers", [{"model": "popularity", "label": "Popularity", "share": 1}], 0)
                              for p in tops[:n]], "kinds": []}
        ctx = self.context(hist[-3:], hist)
        ctx["kinds"] = {self.products[s]["subcategory"] for s in hist[-3:]}
        picks = self.rank(ctx, cid, set(hist), n)
        items = []
        for sc, p, f in picks:
            why, sig = self._explain(ctx, p, f)
            items.append(self._view(p, pin, why, sig, sc))
        mk = Counter({k: self.markov(ctx["last"], k) for k in self.by_kind if k != ctx["last"]})
        total = sum(mk.values()) or 1
        kinds = [{"kind": k, "label": self.label.get(k, k), "p": round(v / total, 3)} for k, v in mk.most_common(4)]
        recent = list(dict.fromkeys(self.label.get(self.products[s]["subcategory"], "") for s in reversed(hist)))[:3]
        return {"items": items, "kinds": kinds, "after": ", ".join(recent),
                "last_label": self.label.get(ctx["last"], ctx["last"]).lower()}

    def dna(self, cid: str) -> dict:
        self.ensure()
        hist = self._history(cid)
        cart = [li["sku"] for li in self.p.commerce.cart_view(cid)["items"]]
        skus = hist + cart
        u = self.fold_in(skus)
        meta = {pid: (label, emoji) for pid, label, emoji, *_ in PERSONAS}
        if not u or not self.persona_centroids:
            return {"traits": [], "tier": None, "based_on": 0}
        def cos(a, b):
            na, nb = math.sqrt(sum(x * x for x in a)) or 1, math.sqrt(sum(x * x for x in b)) or 1
            return sum(x * y for x, y in zip(a, b)) / (na * nb)
        sims = {pid: cos(u, c) for pid, c in self.persona_centroids.items()}
        ex = {pid: math.exp(4 * s) for pid, s in sims.items()}
        tot = sum(ex.values()) or 1
        traits = [{"id": pid, "label": meta[pid][0], "emoji": meta[pid][1], "share": round(v / tot, 3)}
                  for pid, v in sorted(ex.items(), key=lambda kv: -kv[1])]
        tier = sum(self.pct(self.products[s]) for s in skus if s in self.products) / max(1, len(skus))
        return {"traits": traits[:4], "tier": round(tier, 2), "tier_label": {"low": "Value-first", "mid": "Balanced",
                                                                             "high": "Premium-leaning"}[tier_of(tier)],
                "based_on": len(skus)}

    def lab(self) -> dict:
        self.ensure()
        rules = []
        for a, row in self.pair_n.items():
            for b, n in row.items():
                if n >= 8:
                    rules.append({"if": self.label.get(a, a), "then": self.label.get(b, b), "support": round(n / self.n_sessions, 4),
                                  "confidence": round(self.confidence(a, b), 3), "lift": round(self.lift(a, b), 2)})
        rules.sort(key=lambda r: (-r["lift"], -r["confidence"]))
        trans = []
        for a, row in self.trans.items():
            tot = sum(row.values())
            b, n = row.most_common(1)[0]
            trans.append({"from": self.label.get(a, a), "to": self.label.get(b, b), "p": round(n / tot, 3), "n": tot})
        trans.sort(key=lambda r: -r["n"])
        return {"stats": self.stats, "metrics": self.metrics,
                "weights": [{"feature": f, "model": MODEL_OF[f], "weight": round(w, 3)} for f, w in zip(FEATURES, self.weights[1:])],
                "bias": round(self.weights[0], 3), "ranker_rows": self.ranker_rows,
                "models": [{"id": m, "name": n, "what": d} for m, (n, d) in MODELS.items()],
                "rules": rules[:15], "transitions": trans[:12], "bpr_loss": self.bpr_loss,
                "personas": [{"id": pid, "label": label, "emoji": emoji, "share": share, "tier": tier}
                             for pid, label, emoji, share, tier, _ in PERSONAS]}

    # ---------------------------------------------------------------- helpers
    def _history(self, cid: str | None) -> list[str]:
        if not cid:
            return []
        out = []
        for o in sorted(self.p.store.list("orders", owner=cid), key=lambda o: o.get("placed_at") or ""):
            out += [i["sku"] for i in o.get("items", []) if i.get("sku") in self.products]
        return out[-20:]

    def _pin(self, cid: str | None) -> str | None:
        try:
            return self.p.commerce.address(self.p.commerce.customer(cid), None)["pincode"]
        except Exception:  # noqa: BLE001 - recommendations still work without delivery estimates
            return None
