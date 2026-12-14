"""Semantic layer for search: find products by MEANING, not only by matching words.

Two parts, both local (no embedding API needed, so it costs nothing and works offline):

1. Need -> product concepts ("query understanding"). Shoppers describe a problem, not a product: "something to keep
   my tea hot", "my phone dies by evening", "noisy neighbours". A curated concept map rewrites such needs into product
   language ("insulated flask thermos bottle") before retrieval. This is the deterministic twin of LLM query rewriting.

2. LSA embeddings learned from the catalogue (Latent Semantic Analysis). Every listing becomes a TF-IDF vector over its
   title, kind, synonyms, tags, highlights and description; a randomized truncated SVD (numpy) compresses the
   N x V matrix to 64 dimensions, so words that appear in similar listings ("rucksack", "daypack", "laptop bag") end up
   close together. Queries are folded into the same space and compared by cosine similarity.

Catalog.search fuses this with BM25 keyword relevance (hybrid retrieval): semantic matches can enter the result set
when keywords find little, and the concept's product kind is ranked first.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import Counter

log = logging.getLogger("cartpilot.semantic")

# (need pattern, what it means in product language, short label for the UI)
NEEDS: list[tuple[str, str, str]] = [
    (r"keep\w*\s+(?:my\s+|the\s+)?(?:tea|coffee|chai|water|drinks?|soup|milk|food)\s+(?:hot|warm|cold|chilled)|"
     r"(?:hot|cold)\s+(?:for\s+)?(?:hours|all\s+day)|thermos", "insulated flask thermos steel water bottle", "keep drinks hot or cold"),
    (r"stay\s+hydrated|drink\s+more\s+water|hydrat\w+", "water bottle", "staying hydrated"),
    (r"can'?t\s+sleep|noisy\s+(?:flat|room|office|neighbou?rs?|commute)|block\w*\s+(?:out\s+)?(?:the\s+)?noise|"
     r"focus\s+in\s+(?:a\s+|the\s+)?(?:noisy\s+)?(?:office|cafe)|quiet\s+on\s+(?:the\s+)?(?:flight|train)",
     "noise cancelling headphones earbuds anc", "blocking out noise"),
    (r"\b(?:rain|rainy|monsoon|stay\s+dry|wet\s+weather|drizzle)\b", "rain jacket waterproof", "rainy weather"),
    (r"\bgym\b|work\s?out|exercise\s+at\s+home|home\s+workout|get\s+fit|lose\s+weight|weight\s+loss|fitness",
     "yoga mat kettlebell dumbbell protein fitness", "getting fit"),
    (r"\b(?:jog|jogging|marathon|5k|10k|start\s+running)\b", "running shoes smartwatch", "running"),
    (r"phone\s+(?:dies|is\s+dead|runs?\s+out|battery\s+(?:dies|is\s+low|drains))|charge\s+(?:my\s+)?phone\s+on\s+the\s+go|"
     r"battery\s+backup|low\s+battery|(?:(?:my\s+)?(?:phone|mobile)(?:'s)?\s+)?battery\s+(?:keeps\s+)?(?:dying|dies|drain\w*|dead|runs?\s+out)", "power bank portable charger",
     "phone battery on the go"),
    (r"crispy|fry\s+without\s+oil|less\s+oil|oil[- ]free|healthy\s+fr(?:y|ies|ying)", "air fryer", "frying with less oil"),
    (r"boil\s+water|make\s+(?:chai|tea|instant\s+noodles)|hot\s+water\s+quickly", "electric kettle", "boiling water fast"),
    (r"\b(?:beach|tan|tanning|uv|sunburn|sunny|summer\s+trip)\b", "sunscreen sunglasses", "sun protection"),
    (r"\b(?:college|commute|office\s+bag|carry\s+(?:my\s+)?laptop)\b", "backpack laptop bag", "carrying a laptop"),
    (r"\b(?:newborn|infant|new\s+baby|baby\s+shower)\b", "diapers baby", "a new baby"),
    (r"\b(?:puppy|my\s+dog|my\s+cat|new\s+pet)\b", "pet supplies dog food", "a pet"),
    (r"movie\s+night|binge|watch\s+(?:films|movies|cricket|ipl|matches)|home\s+theat(?:er|re)", "television smart tv speaker",
     "watching movies at home"),
    (r"\bparty\b|music\s+(?:at|for)\s+(?:home|party)|loud\s+music|dance", "bluetooth speaker smart speaker", "music for a party"),
    (r"\b(?:vlog|vlogging|youtube|content\s+creat\w+|take\s+(?:better\s+)?photos|photography)\b", "camera memory card",
     "taking photos and video"),
    (r"gift\s+(?:for|to)\s+(?:my\s+)?(?:mom|mother|mum|wife|girlfriend|sister|her)\b", "handbag fragrance perfume jewellery watch",
     "a gift for her"),
    (r"gift\s+(?:for|to)\s+(?:my\s+)?(?:dad|father|husband|boyfriend|brother|him)\b", "watch sunglasses fragrance perfume",
     "a gift for him"),
    (r"type\s+(?:faster|a\s+lot|all\s+day)|\bcoding\b|programmer|developer\s+setup", "mechanical keyboard", "typing a lot"),
    (r"store\s+(?:my\s+)?(?:files|photos|movies)|run\w*\s+out\s+of\s+(?:storage|space)|\bbackup\b", "memory card storage ssd",
     "more storage"),
    (r"dry\s+skin|skin\s*care|glowing\s+skin|\bacne\b|moisturi[sz]", "skin care moisturiser cream", "skin care"),
    (r"new\s+(?:house|home|flat)|first\s+(?:flat|kitchen)|set\s+up\s+(?:a|my)\s+kitchen", "cookware kitchen tools", "setting up a kitchen"),
    (r"healthy\s+(?:drink|habit)|detox|metabolism", "green tea", "a healthy drink"),
    (r"track\s+(?:my\s+)?(?:sleep|heart|heart\s*rate|steps)|count\s+(?:my\s+)?steps|step\s+count", "smartwatch fitness tracker",
     "tracking health"),
    (r"video\s+calls?|online\s+class(?:es)?|\bzoom\b|\bteams\s+calls?", "headphones earbuds mic", "video calls"),
    (r"\b(?:wfh|work\s+from\s+home|home\s+office)\b", "laptop keyboard headphones", "working from home"),
    (r"\b(?:trek|trekking|hiking|camping)\b", "backpack water bottle rain jacket", "a trek"),
    (r"\b(?:yoga|meditat\w+|stretch\w*)\b", "yoga mat", "yoga"),
    (r"\b(?:smell\s+good|fragrance|perfume|deo)\b", "fragrance perfume", "smelling good"),
]
_NEEDS = [(re.compile(rx, re.I), exp, label) for rx, exp, label in NEEDS]


def understand(query: str) -> dict | None:
    """Rewrite a described need into product language. None when the query already names products."""
    q = query or ""
    for rx, exp, label in _NEEDS:
        m = rx.search(q)
        if m:
            return {"need": label, "matched": m.group(0), "expanded": exp}
    return None


class SemanticIndex:
    DIM = 64

    def __init__(self, tokenize):
        self.tokenize = tokenize
        self.ready = False
        self.building = False
        self.skus: list[str] = []
        self.row: dict[str, int] = {}
        self.stats: dict = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------- training
    def _doc(self, p: dict, meta: dict) -> list[str]:
        # variants share most of their text (kind, synonyms, highlights), so each distinct piece is tokenised once
        memo = self.__dict__.setdefault("_memo", {})
        out: list[str] = []
        for part in (p["name"], p["name"], p.get("subcategory_label", ""), " ".join(meta.get("synonyms", [])),
                     " ".join(p.get("tags", [])), " ".join((p.get("highlights") or [])[:5]), (p.get("description") or "")[:500]):
            toks = memo.get(part)
            if toks is None:
                toks = memo[part] = self.tokenize(part)
            out.extend(toks)
        return out

    def build(self, products: dict, subcats: dict) -> None:
        try:
            import numpy as np
        except ImportError:          # numpy missing: keyword search + concept rewriting still work
            self.stats = {"error": "numpy not installed - semantic embeddings off (pip install numpy)"}
            log.warning(self.stats["error"])
            return
        with self._lock:
            if self.building:
                return
            self.building = True
        t0 = time.time()
        try:
            skus = list(products)
            docs = [self._doc(products[s], subcats.get(products[s]["subcategory"], {})) for s in skus]
            df = Counter()
            for d in docs:
                df.update(set(d))
            n = len(docs)
            vocab = {t: i for i, t in enumerate(t for t, f in df.items() if f >= 2 and f <= 0.5 * n)}
            idf = np.zeros(len(vocab), dtype=np.float32)
            for t, i in vocab.items():
                idf[i] = math.log((1 + n) / (1 + df[t])) + 1
            rows, cols, vals = [], [], []
            for r, d in enumerate(docs):
                c = Counter(t for t in d if t in vocab)
                if not c:
                    continue
                w = {vocab[t]: (1 + math.log(f)) * idf[vocab[t]] for t, f in c.items()}
                norm = math.sqrt(sum(v * v for v in w.values())) or 1.0
                for j, v in w.items():
                    rows.append(r)
                    cols.append(j)
                    vals.append(v / norm)
            rows = np.asarray(rows, dtype=np.int64)
            cols = np.asarray(cols, dtype=np.int64)
            vals = np.asarray(vals, dtype=np.float32)
            V = len(vocab)
            k = min(self.DIM, max(2, min(n, V) - 1))

            def X_dot(M):          # (n x V) @ (V x m) with X stored as COO (bincount = fast sparse sum)
                return np.stack([np.bincount(rows, weights=vals * M[cols, j], minlength=n) for j in range(M.shape[1])],
                                axis=1).astype(np.float32)

            def Xt_dot(M):         # (V x n) @ (n x m)
                return np.stack([np.bincount(cols, weights=vals * M[rows, j], minlength=V) for j in range(M.shape[1])],
                                axis=1).astype(np.float32)

            rng = np.random.default_rng(7)
            Y = X_dot(rng.standard_normal((V, k + 10)).astype(np.float32))      # randomized SVD (Halko et al.)
            Q, _ = np.linalg.qr(Y)
            Q, _ = np.linalg.qr(X_dot(Xt_dot(Q)))                               # one power iteration
            B = Xt_dot(Q).T                                                     # (k+10) x V
            Ub, S, Vt = np.linalg.svd(B, full_matrices=False)
            S, Vt = S[:k], Vt[:k]
            U = (Q @ Ub[:, :k]) * S                                             # document embeddings
            U /= np.linalg.norm(U, axis=1, keepdims=True) + 1e-9
            self.np = np
            self.vocab, self.idf, self.Vt, self.S = vocab, idf, Vt, S
            self.U = U.astype(np.float32)
            self.skus = skus
            self.row = {s: i for i, s in enumerate(skus)}
            explained = float((S ** 2).sum() / max(1e-9, float((vals ** 2).sum())))
            self.stats = {"products": n, "vocabulary": V, "dimensions": k, "nonzeros": int(len(vals)),
                          "variance_explained": round(explained, 3), "seconds": round(time.time() - t0, 2),
                          "method": "TF-IDF -> randomized truncated SVD (LSA), cosine similarity"}
            self._memo = {}
            self.ready = True
            log.info("Semantic index ready: %s products, %s terms, %s dims in %ss", n, V, k, self.stats["seconds"])
        except Exception:
            log.exception("Semantic index build failed - keyword search only")
            self.stats = {"error": "build failed"}
        finally:
            self.building = False

    def add(self, p: dict, subcats: dict) -> None:
        """Fold a newly listed product into the existing space (no retraining)."""
        if not self.ready:
            return
        v = self._fold(self._doc(p, subcats.get(p["subcategory"], {})))
        if v is None:
            return
        np = self.np
        self.U = np.vstack([self.U, v[None, :]])
        self.row[p["sku"]] = len(self.skus)
        self.skus.append(p["sku"])

    # ------------------------------------------------------------- querying
    def _fold(self, tokens: list[str]):
        np = self.np
        c = Counter(t for t in tokens if t in self.vocab)
        if not c:
            return None
        q = np.zeros(len(self.vocab), dtype=np.float32)
        for t, f in c.items():
            q[self.vocab[t]] = (1 + math.log(f)) * self.idf[self.vocab[t]]
        v = (self.Vt @ q)            # fold-in: q V_k (document space already carries S)
        n = float(np.linalg.norm(v))
        return v / n if n else None

    def similar(self, text: str, top: int = 300) -> dict[str, float]:
        """sku -> cosine similarity for the `top` closest listings."""
        if not self.ready:
            return {}
        v = self._fold(self.tokenize(text))
        if v is None:
            return {}
        np = self.np
        sims = self.U @ v
        top = min(top, len(sims))
        idx = np.argpartition(-sims, top - 1)[:top]
        return {self.skus[i]: float(sims[i]) for i in idx if sims[i] > 0}

    def neighbours(self, word: str, k: int = 8) -> list[str]:
        """Words closest to `word` in the learned space (for the admin explainer)."""
        if not self.ready or word not in self.vocab:
            return []
        np = self.np
        W = self.Vt.T                                       # V x k term loadings
        W = W / (np.linalg.norm(W, axis=1, keepdims=True) + 1e-9)
        sims = W @ W[self.vocab[word]]
        inv = {i: t for t, i in self.vocab.items()}
        return [inv[i] for i in np.argsort(-sims)[1:k + 1]]
