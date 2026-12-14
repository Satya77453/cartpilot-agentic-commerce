"""Local product photos: data/images/<SKU>.<ext>, filled by `python -m cartpilot.data.fetch_images`.

Photos are served from this app (/media/...), so they load even where an image CDN is blocked."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
EXTS = (".jpg", ".jpeg", ".png", ".webp")


def media_dir() -> Path:
    return Path(os.getenv("MEDIA_DIR") or (ROOT / "data" / "images")).resolve()


def local_images() -> dict[str, str]:
    """SKU -> /media/<file> for every downloaded photo."""
    d = media_dir()
    if not d.is_dir():
        return {}
    out = {}
    for f in d.iterdir():
        try:
            if f.suffix.lower() in EXTS and not f.stem.startswith("draft_") and f.stat().st_size > 2000:
                out[f.stem.upper()] = "/media/" + f.name
        except OSError:          # file removed or locked while we were looking (OneDrive sync, antivirus)
            continue
    return out


def apply(products) -> int:
    """Put the local photo first on every product that has one (in place). Returns how many were changed."""
    local = local_images()
    n = 0
    for p in products:
        url = local.get(p["sku"].upper())
        if url and p.get("image") != url:
            p["images"] = [url] + [i for i in (p.get("images") or []) if i and i != url][:5]
            p["image"] = url
            n += 1
    return n
