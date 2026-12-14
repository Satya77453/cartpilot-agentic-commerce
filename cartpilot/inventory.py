"""Seller Central-style inventory for the operations console: stock by warehouse, restock, price edits,
demand-based restock plan. Every change is written to the store, applied to the live catalog at once
(shoppers see new stock within a second through /api/sync) and recorded in the audit ledger."""
from __future__ import annotations

from datetime import datetime, timedelta

from .data.catalog_spec import SUBCATEGORIES, WAREHOUSES

LOW = 10          # units: "low stock"
MAX_UNITS = 10000


class InventoryError(ValueError):
    pass


class Inventory:
    def __init__(self, platform):
        self.p = platform

    # ---------------------------------------------------------------- reads
    def _sales(self, days: int = 30) -> dict[str, int]:
        """Units sold per SKU in the last N days (demand signal for the restock plan)."""
        since = self.p.clock.now() - timedelta(days=days)
        out: dict[str, int] = {}
        for o in self.p.store.list("orders"):
            try:
                placed = datetime.fromisoformat(o["placed_at"])
            except (KeyError, ValueError):
                continue
            if placed.tzinfo is None and since.tzinfo is not None:
                placed = placed.replace(tzinfo=since.tzinfo)
            if placed < since or o.get("status") == "cancelled":
                continue
            for i in o.get("items", []):
                out[i["sku"]] = out.get(i["sku"], 0) + int(i.get("qty", 1))
        return out

    def _row(self, p: dict, sold: int) -> dict:
        units = sum((p.get("stock") or {}).values())
        per_day = sold / 30
        cover = round(units / per_day) if per_day else None
        status = "out" if units <= 0 else "low" if units < LOW or (cover is not None and cover < 7) else "ok"
        return {"sku": p["sku"], "name": p["name"], "brand": p.get("brand"), "image": p.get("image"),
                "subcategory": p["subcategory"], "category": p.get("category"),
                "sub_label": SUBCATEGORIES.get(p["subcategory"], {}).get("label", p["subcategory"]),
                "price": p["price"], "mrp": p["mrp"], "rating": p["rating"], "reviews": p.get("review_count", 0),
                "units": units, "stock": dict(p.get("stock") or {}), "sold_30d": sold, "days_cover": cover,
                "status": status, "value": units * p["price"], "active": not p.get("delisted")}

    def list(self, q: str = "", sub: str = "", status: str = "", limit: int = 200) -> dict:
        sales = self._sales()
        q = (q or "").lower().strip()
        rows = []
        for p in self.p.catalog.products.values():
            if sub and p["subcategory"] != sub and p.get("category") != sub:
                continue
            if q and q not in p["name"].lower() and q not in p["sku"].lower() and q not in (p.get("brand") or "").lower():
                continue
            r = self._row(p, sales.get(p["sku"], 0))
            if status and r["status"] != status:
                continue
            rows.append(r)
        order = {"out": 0, "low": 1, "ok": 2}
        rows.sort(key=lambda r: (order[r["status"]], -r["sold_30d"], r["units"]))
        everything = [self._row(p, sales.get(p["sku"], 0)) for p in self.p.catalog.products.values()]
        kpi = {"skus": len(everything), "units": sum(r["units"] for r in everything),
               "value": sum(r["value"] for r in everything),
               "out": sum(r["status"] == "out" for r in everything), "low": sum(r["status"] == "low" for r in everything),
               "sold_30d": sum(r["sold_30d"] for r in everything)}
        subs = sorted({(r["subcategory"], r["sub_label"]) for r in everything}, key=lambda x: x[1])
        return {"rows": rows[:limit], "total": len(rows), "kpi": kpi, "warehouses": WAREHOUSES,
                "subcategories": [{"id": s, "label": l} for s, l in subs]}

    def plan(self, sub: str = "") -> list[dict]:
        """Restock plan: enough for 30 days of demand (min 20 units) for every out/low SKU, sent to the
        warehouse that is emptiest for that SKU."""
        sales = self._sales()
        out = []
        for p in self.p.catalog.products.values():
            if sub and p["subcategory"] != sub:
                continue
            r = self._row(p, sales.get(p["sku"], 0))
            if r["status"] == "ok":
                continue
            target = max(20, int(r["sold_30d"] * 1.2) + 5)
            add = max(0, target - r["units"])
            if not add:
                continue
            wh = min(WAREHOUSES, key=lambda w: r["stock"].get(w, 0))
            why = ("out of stock" if r["status"] == "out" else f"{r['units']} left") + (
                f", sold {r['sold_30d']} in 30 days" if r["sold_30d"] else "")
            out.append({"sku": p["sku"], "name": p["name"], "warehouse": wh, "units": add, "why": why,
                        "cost_estimate": add * int(p.get("floor_price") or p["price"] * 0.9)})
        out.sort(key=lambda x: (-sales.get(x["sku"], 0), x["sku"]))
        return out

    # ---------------------------------------------------------------- writes
    def _save(self, p: dict, actor: str, action: str, data: dict, quiet: bool = False) -> dict:
        self.p.store.put("products", p["sku"], p)
        self.p.catalog.products[p["sku"]] = p
        self.p.audit.record(actor, action, {"sku": p["sku"], **data})
        self.p.store.kv_incr("metric.inventory_changes")
        return {"sku": p["sku"]} if quiet else self._row(p, self._sales().get(p["sku"], 0))

    def _product(self, sku: str) -> dict:
        p = self.p.catalog.get(sku)
        if not p:
            raise InventoryError(f"No product {sku}.")
        return p

    def adjust(self, sku: str, warehouse: str, units: int, actor: str, mode: str = "add", quiet: bool = False) -> dict:
        p = self._product(sku)
        if warehouse not in WAREHOUSES:
            raise InventoryError(f"Unknown warehouse {warehouse}.")
        units = int(units)
        stock = p.setdefault("stock", {})
        before = int(stock.get(warehouse, 0))
        after = before + units if mode == "add" else units
        if after < 0 or after > MAX_UNITS:
            raise InventoryError(f"Stock must stay between 0 and {MAX_UNITS:,} units.")
        stock[warehouse] = after
        return self._save(p, actor, "inventory.adjust", {"warehouse": warehouse, "before": before, "after": after}, quiet)

    def price(self, sku: str, price: int, mrp: int | None, actor: str) -> dict:
        p = self._product(sku)
        price, mrp = int(price), int(mrp or max(p["mrp"], price))
        if price <= 0 or mrp < price:
            raise InventoryError("Price must be positive and not above MRP.")
        before = p["price"]
        p["price"], p["mrp"] = price, mrp
        p["floor_price"] = min(p.get("floor_price") or price, int(price * 0.92))   # negotiation floor follows the price
        return self._save(p, actor, "inventory.price", {"before": before, "after": price, "mrp": mrp})

    def apply_plan(self, items: list[dict], actor: str) -> dict:
        done = []
        for it in items[:500]:
            try:
                done.append(self.adjust(it["sku"], it["warehouse"], int(it["units"]), actor, quiet=True))
            except (InventoryError, KeyError, ValueError):
                continue
        return {"restocked": len(done), "units": sum(int(i.get("units", 0)) for i in items[:len(done)])}

    def bulk(self, sub: str, warehouse: str, units: int, actor: str) -> dict:
        skus = [p["sku"] for p in self.p.catalog.products.values() if p["subcategory"] == sub]
        if not skus:
            raise InventoryError(f"No products in {sub}.")
        for s in skus:
            self.adjust(s, warehouse, units, actor, quiet=True)
        return {"restocked": len(skus), "units": len(skus) * int(units)}
