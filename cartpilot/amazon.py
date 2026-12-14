"""Optional user-initiated Amazon.in lookup. No model, session data or cart access."""
import os
import re
import time
from datetime import datetime, timezone
from threading import Lock
from urllib.parse import urlsplit

import requests

TERMS = {"smartphones":"smartphone", "tablets":"tablet", "headphones":"headphones",
         "earbuds":"earbuds", "laptop":"laptop", "smartwatch":"smartwatch"}
EXCLUDE = re.compile(r"\b(covers?|cases?|glass|chargers?|cables?|protectors?|holders?|stands?|mounts?|stylus|sleeves?|bags?|guards?|accessories|compatible|replacement|adapters?|pouches|skins?|straps?|writing pad|screen guard|tempered|dummy|toy|earpads?|renewed|refurbished)\b", re.I)
_lock = Lock()
_token, _expires = "", 0


def _post(url, payload, **headers):
    r = requests.post(url, json=payload, headers=headers, timeout=(3, 7), allow_redirects=False)
    r.raise_for_status()
    return r.json()


def _auth(client, secret):
    global _token, _expires
    with _lock:
        if time.monotonic() >= _expires:
            data = _post("https://api.amazon.co.uk/auth/o2/token", {
                "client_id":client, "client_secret":secret, "grant_type":"client_credentials",
                "scope":"creatorsapi::default"})
            _token = data["access_token"]
            _expires = time.monotonic() + max(0, int(data.get("expires_in", 300))-90)
        return _token


def offers(rows, term, cap):
    found = {}
    for row in rows:
        try:
            title = row["itemInfo"]["title"]["displayValue"]
            url = row["detailPageURL"]
            asin = row["asin"]
            if not re.fullmatch("[A-Z0-9]{10}", asin) or asin in found:
                continue
            if urlsplit(url).scheme != "https" or urlsplit(url).netloc not in ("www.amazon.in","amazon.in"):
                continue
            if EXCLUDE.search(title) or not re.search(r"\b"+term+r"s?\b", title, re.I):
                continue
            prices = []
            for listing in row["offersV2"]["listings"]:
                money = (listing.get("price") or {}).get("money") or {}
                n = money.get("amount")
                if money.get("currency") == "INR" and type(n) in (int,float) and 0 < n <= cap:
                    prices.append(n)
            if prices:
                photo = (((row.get("images") or {}).get("primary") or {}).get("medium") or {}).get("url") or ""
                found[asin] = dict(title=title[:190], url=url, price=min(prices),
                                   image=photo if photo.startswith("https://m.media-amazon.com/") else "")
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    return sorted(found.values(), key=lambda x:x["price"])[:5]


def search(sub, cap):
    if not isinstance(sub,str) or sub not in TERMS or type(cap) is not int or not 0 < cap <= 10000000:
        return {"status":"invalid"}
    client,secret,tag = [os.getenv("AMAZON_"+k,"").strip() for k in ("CLIENT_ID","CLIENT_SECRET","PARTNER_TAG")]
    if not (client and secret and tag):
        return {"status":"unconfigured"}
    try:
        result = _post("https://creatorsapi.amazon/catalog/v1/searchItems", {
            "marketplace":"www.amazon.in","partnerTag":tag,"keywords":TERMS[sub],
            "condition":"New","itemCount":10,"resources":["itemInfo.title","images.primary.medium","offersV2.listings.price"]},
            **{"Authorization":"Bearer "+_auth(client,secret),"x-marketplace":"www.amazon.in"})
        rows = result["searchResult"]["items"]
        if not isinstance(rows,list):
            return {"status":"unavailable"}
        return {"status":"ok","checked":len(rows),"items":offers(rows, TERMS[sub],cap),
                "fetched":datetime.now(timezone.utc).isoformat()}
    except (requests.RequestException, KeyError, TypeError, ValueError, AttributeError):
        return {"status":"unavailable"}
