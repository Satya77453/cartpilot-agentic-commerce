"""Mock logistics: warehouse selection, delivery promise and shipment timelines."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ..data.catalog_spec import PIN_PREFIX_TO_WH, WAREHOUSES
from ..store import IST, parse_dt

STATUS_LABELS = {
    "placed": "Order placed",
    "packed": "Packed at warehouse",
    "shipped": "Shipped",
    "in_transit": "In transit",
    "delayed": "Delayed",
    "out_for_delivery": "Out for delivery",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
    "return_requested": "Return requested",
    "return_picked_up": "Return picked up",
    "refunded": "Refunded",
}
CARRIER = "BlueRiver Logistics"


def city_for_pincode(pincode: str | None) -> str | None:
    if not pincode:
        return None
    wh = PIN_PREFIX_TO_WH.get(str(pincode)[:3])
    return WAREHOUSES[wh]["city"] if wh else None


# First digit of an Indian PIN code -> nearest fulfilment centre (used when the 3-digit prefix is not a
# metro we serve directly; such deliveries take one extra day).
PIN_ZONE_TO_WH = {"1": "DEL", "2": "DEL", "3": "BOM", "4": "BOM", "5": "HYD", "6": "MAA"}


def _destination(pincode: str | None) -> tuple[str | None, int]:
    pin = str(pincode or "")
    if wh := PIN_PREFIX_TO_WH.get(pin[:3]):
        return wh, 0
    if pin[:2] in ("56", "57", "58", "59"):
        return "BLR", 1
    if wh := PIN_ZONE_TO_WH.get(pin[:1]):
        return wh, 1
    return None, 0


def delivery_days(warehouse: str, pincode: str | None) -> int:
    dest, extra = _destination(pincode)
    if dest is None:
        return 5
    if dest == warehouse:
        return 1 + extra
    if WAREHOUSES[dest]["region"] == WAREHOUSES[warehouse]["region"]:
        return 2 + extra
    return 4 + extra


def best_fulfilment(stock: dict[str, int], pincode: str | None, qty: int = 1) -> tuple[str, int] | None:
    """Pick the warehouse with enough stock that delivers fastest. None when unavailable."""
    options = [(delivery_days(wh, pincode), wh) for wh, units in (stock or {}).items() if units >= qty]
    if not options:
        return None
    days, wh = min(options)
    return wh, days


def eta_for(stock: dict[str, int], pincode: str | None, today: date, qty: int = 1, express: bool = False) -> dict:
    best = best_fulfilment(stock, pincode, qty)
    if best is None:
        return {"available": False, "units": sum((stock or {}).values()), "eta": None, "days": None, "warehouse": None}
    wh, days = best
    if express and days > 1:
        days -= 1
    return {
        "available": True,
        "units": sum(stock.values()),
        "warehouse": wh,
        "ships_from": WAREHOUSES[wh]["city"],
        "days": days,
        "eta": (today + timedelta(days=days)).isoformat(),
    }


def build_timeline(placed_at: datetime, days: int) -> list[dict]:
    """Planned shipment events. Status at any moment = last event whose ts <= now."""
    eta_day = (placed_at + timedelta(days=days)).date()
    ofd = datetime.combine(eta_day, datetime.min.time(), IST).replace(hour=8)
    delivered = ofd.replace(hour=16)
    shipped = placed_at + (timedelta(hours=5) if days <= 1 else timedelta(hours=20))
    events = [
        {"status": "placed", "ts": placed_at.isoformat()},
        {"status": "packed", "ts": (placed_at + timedelta(hours=2)).isoformat()},
        {"status": "shipped", "ts": shipped.isoformat()},
    ]
    if days >= 2:
        events.append({"status": "in_transit", "ts": (shipped + timedelta(hours=8)).isoformat()})
    events += [
        {"status": "out_for_delivery", "ts": ofd.isoformat()},
        {"status": "delivered", "ts": delivered.isoformat()},
    ]
    return events


def current_status(order: dict, now: datetime) -> dict:
    """Derive status + last event from the order's event timeline."""
    past = [e for e in order.get("timeline", []) if parse_dt(e["ts"]) <= now]
    past.sort(key=lambda e: e["ts"])
    last = past[-1] if past else {"status": "placed", "ts": order.get("placed_at")}
    return {"status": last["status"], "label": STATUS_LABELS.get(last["status"], last["status"]),
            "since": last["ts"], "note": last.get("note")}


def delivered_at(order: dict, now: datetime) -> datetime | None:
    for e in order.get("timeline", []):
        if e["status"] == "delivered" and parse_dt(e["ts"]) <= now:
            return parse_dt(e["ts"])
    return None
