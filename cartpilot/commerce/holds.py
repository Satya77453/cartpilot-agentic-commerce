"""Time-bound inventory holds ("reserved for you for 10 minutes").

When a checkout is prepared, the units it needs are reserved in the warehouse that will ship them. Everyone else
sees stock minus active holds, so two shoppers (or two agents) can never both pay for the last unit. A hold ends
in one of three ways: the order is placed (stock is deducted and the hold consumed), the shopper rejects the
checkout (released), or the timer runs out (expired - the units return to sale automatically).

reserve() runs under one lock: check-and-reserve is atomic, which is what the "8 buyers, 1 unit" demo proves.
"""
from __future__ import annotations

import threading
from datetime import timedelta

from ..store import parse_dt
from .logistics import best_fulfilment

TTL_MIN = 10


class HoldError(Exception):
    def __init__(self, sku: str, message: str):
        super().__init__(message)
        self.sku = sku
        self.message = message


class HoldBook:
    KEY = "inventory_holds"

    def __init__(self, store, clock, audit=None):
        self.store = store
        self.clock = clock
        self.audit = audit
        self.lock = threading.RLock()
        self.holds: dict[str, dict] = self.store.kv_get(self.KEY, {}) or {}
        self.version = 0

    # ---------------------------------------------------------------- state
    def _save(self) -> None:
        self.version += 1
        self.store.kv_set(self.KEY, self.holds)

    def _prune(self) -> None:
        now = self.clock.now()
        gone = [ref for ref, h in self.holds.items() if parse_dt(h["expires_at"]) <= now]
        for ref in gone:
            h = self.holds.pop(ref)
            if self.audit and not ref.startswith("race_"):
                self.audit.record("inventory", "hold.expired", {"ref": ref, "owner": h["owner"],
                                                                "lines": h["lines"]})
        if gone:
            self._save()

    def held(self, sku: str, exclude_ref: str | None = None, exclude_owner: str | None = None) -> dict[str, int]:
        out: dict[str, int] = {}
        for ref, h in self.holds.items():
            if ref == exclude_ref or (exclude_owner and h["owner"] == exclude_owner):
                continue
            for ln in h["lines"]:
                if ln["sku"] == sku:
                    out[ln["wh"]] = out.get(ln["wh"], 0) + ln["qty"]
        return out

    def available_stock(self, p: dict, exclude_ref: str | None = None, exclude_owner: str | None = None) -> dict:
        """Warehouse stock minus units other shoppers have on hold."""
        stock = p.get("stock") or {}
        if not self.holds:
            return stock
        with self.lock:
            self._prune()
            held = self.held(p["sku"], exclude_ref, exclude_owner)
        if not held:
            return stock
        return {wh: max(0, units - held.get(wh, 0)) for wh, units in stock.items()}

    def units_held(self, sku: str) -> int:
        with self.lock:
            self._prune()
            return sum(self.held(sku).values())

    # --------------------------------------------------------------- writes
    def reserve(self, ref: str, owner: str, lines: list[tuple[dict, str | None, int]], ttl_min: int = TTL_MIN,
                label: str = "checkout") -> dict:
        """Atomically reserve every line or nothing. lines: (product, pincode, qty)."""
        with self.lock:
            self._prune()
            self.holds.pop(ref, None)
            picked = []
            for p, pincode, qty in lines:
                avail = self.available_stock(p, exclude_ref=ref, exclude_owner=owner)
                f = best_fulfilment(avail, pincode, qty)
                if not f:
                    others = sum(self.held(p["sku"], exclude_owner=owner).values())
                    why = (f"the last unit{'s are' if others > 1 else ' is'} reserved by another shopper's checkout"
                           if others else "it is out of stock")
                    raise HoldError(p["sku"], f"{p['name']} can't be reserved: {why}.")
                picked.append({"sku": p["sku"], "wh": f[0], "qty": int(qty)})
            now = self.clock.now()
            hold = {"ref": ref, "owner": owner, "label": label, "lines": picked, "created_at": now.isoformat(),
                    "expires_at": (now + timedelta(minutes=ttl_min)).isoformat()}
            self.holds[ref] = hold
            self._save()
        if self.audit and not ref.startswith("race_"):
            self.audit.record("inventory", "hold.placed", {"ref": ref, "owner": owner, "lines": picked, "minutes": ttl_min})
        return hold

    def release(self, ref: str, reason: str = "released") -> bool:
        with self.lock:
            h = self.holds.pop(ref, None)
            if h:
                self._save()
        if h and self.audit and not ref.startswith("race_"):
            self.audit.record("inventory", f"hold.{reason}", {"ref": ref, "owner": h["owner"], "lines": h["lines"]})
        return bool(h)

    def release_owner(self, owner: str, skus: set[str], keep: str | None = None) -> None:
        """A shopper starting a new checkout for the same items replaces their older hold."""
        with self.lock:
            refs = [r for r, h in self.holds.items() if h["owner"] == owner and r != keep
                    and any(ln["sku"] in skus for ln in h["lines"])]
        for r in refs:
            self.release(r, "replaced")

    def get(self, ref: str) -> dict | None:
        with self.lock:
            self._prune()
            return self.holds.get(ref)

    def view(self, h: dict | None) -> dict | None:
        if not h:
            return None
        left = int((parse_dt(h["expires_at"]) - self.clock.now()).total_seconds())
        return {"expires_at": h["expires_at"], "seconds_left": max(0, left), "units": sum(ln["qty"] for ln in h["lines"]),
                "lines": h["lines"]}

    def active(self) -> list[dict]:
        with self.lock:
            self._prune()
            rows = [dict(h, **self.view(h)) for r, h in self.holds.items() if not r.startswith("race_")]
        return sorted(rows, key=lambda h: h["seconds_left"])

    # ----------------------------------------------------------------- demo
    def race(self, product: dict, buyers: int = 8) -> dict:
        """N shoppers press Buy at the same instant for a product with exactly ONE unit left.

        Runs the real reserve() (same lock, same code path as checkout) in N threads released by one barrier, on a
        private copy of the product so live stock is never touched."""
        import time
        buyers = max(2, min(int(buyers or 8), 32))
        wh = next(iter(product.get("stock") or {"BLR": 1}))
        copy = dict(product, sku=f"{product['sku']}#race", stock={wh: 1})
        gate = threading.Barrier(buyers)
        t0 = time.perf_counter()
        results: list[dict] = []
        res_lock = threading.Lock()

        def shopper(i: int) -> None:
            gate.wait()
            start = time.perf_counter()
            try:
                self.reserve(f"race_{i}", f"buyer_{i}", [(copy, None, 1)], ttl_min=1, label="race")
                row = {"buyer": i + 1, "won": True, "message": "Reserved the last unit - proceeds to payment"}
            except HoldError as e:
                row = {"buyer": i + 1, "won": False, "message": e.message.split(": ", 1)[-1]}
            row["at_ms"] = round((time.perf_counter() - t0) * 1000, 2)
            row["took_ms"] = round((time.perf_counter() - start) * 1000, 2)
            with res_lock:
                results.append(row)

        threads = [threading.Thread(target=shopper, args=(i,)) for i in range(buyers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for i in range(buyers):
            self.release(f"race_{i}")
        results.sort(key=lambda r: r["at_ms"])
        winners = [r for r in results if r["won"]]
        if self.audit:
            self.audit.record("inventory", "hold.race_demo", {"sku": product["sku"], "buyers": buyers,
                                                              "winners": len(winners)})
        return {"sku": product["sku"], "name": product["name"], "image": product.get("image"), "buyers": buyers,
                "units": 1, "winners": len(winners), "oversold": len(winners) > 1, "results": results,
                "verdict": ("Exactly one buyer got the unit. No oversell." if len(winners) == 1 else
                            f"{len(winners)} buyers got one unit - OVERSOLD")}
