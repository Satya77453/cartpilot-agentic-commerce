"""The real-catalog importer, end to end against a local fake of the Hugging Face dataset-viewer API
(/rows for the reviews dataset, /filter for the 552k-listing dataset; /search is down to exercise the fallback)."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from cartpilot.data import import_amazon_in, import_catalog
from cartpilot.data.live_catalog import build_live
from tests.test_live_catalog import ROWS


def fill_row(i, name, sub, price, rating="4.1", count="1,234"):
    return {"name": name, "main_category": "x", "sub_category": sub, "ratings": rating, "no_of_ratings": count,
            "image": f"https://m.media-amazon.com/images/I/IMG{i}._AC_UL320_.jpg", "link": f"https://www.amazon.in/x/dp/B0TEST{i:04d}/ref=1",
            "discount_price": f"₹{price:,}", "actual_price": f"₹{price * 2:,}"}


WATCHES = [fill_row(i, f"Brand{i % 15} Smart Watch Pro {i} with Bluetooth Calling, AMOLED", "Watches", 1999 + i) for i in range(130)]
WATCHES += [fill_row(500 + i, f"Titan Analog Men's Watch {i}", "Watches", 2995 + i) for i in range(20)]
WATCHES.append(fill_row(999, "Silicone Strap for Smart Watch 22mm", "Watches", 199))           # accessory: rejected
ACS = [fill_row(700 + i, f"Voltas 1.5 Ton {3 + i % 3} Star Inverter Split AC (Copper, 2023 Model)", "Air Conditioners", 31990 + i)
       for i in range(12)]
FILL = {"Watches": WATCHES, "Air Conditioners": ACS}


class FakeHF(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        off, length = int(q.get("offset", 0)), int(q.get("length", 100))
        if u.path == "/rows":
            rows = ROWS if q["dataset"] == import_amazon_in.DATASETS[0] else []
        elif u.path == "/filter":
            name = q["where"].split("'", 1)[1].rsplit("'", 1)[0].replace("''", "'")
            rows = FILL.get(name, [])
        else:
            self.send_response(501)
            self.end_headers()
            return
        body = json.dumps({"rows": [{"row_idx": off + i, "row": r} for i, r in enumerate(rows[off:off + length])],
                           "num_rows_total": len(rows)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class ImportCatalogTest(unittest.TestCase):
    def test_import_against_fake_dataset_viewer(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeHF)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        old_api, old_rows = import_catalog.API, import_amazon_in.ROWS_API
        import_catalog.API = base
        import_amazon_in.ROWS_API = base + "/rows?dataset={ds}&config=default&split=train&offset={off}&length=100"
        tmp = tempfile.TemporaryDirectory()
        try:
            out = Path(tmp.name) / "real_catalog.json"
            self.assertEqual(import_catalog.main(["--out", str(out)]), 0)
            doc = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(doc["version"], 4)
            counts = doc["counts"]
            self.assertEqual(counts["smartwatch"], 100)                 # 1 with reviews + 99 filled, capped at 100
            self.assertEqual(counts["watches"], 20)                     # analog watches go to Watches
            self.assertEqual(counts["large_appliances"], 3)             # 12 rows, 3 distinct models (variants collapse)
            names = [p["name"] for p in doc["products"]]
            self.assertNotIn("Silicone Strap for Smart Watch 22mm", names)
            sw = [p for p in doc["products"] if p["subcategory"] == "smartwatch"]
            self.assertTrue(sw[0]["real_reviews"])                      # the listing with real reviews ranks first
            self.assertLessEqual(max(sum(1 for p in sw if p["brand"] == b) for b in {p["brand"] for p in sw}), 12)
            self.assertEqual(len({p["sku"] for p in doc["products"]}), len(doc["products"]))
            ac = next(p for p in doc["products"] if p["subcategory"] == "large_appliances")
            self.assertEqual((ac["attributes"]["tonnage"], ac["attributes"]["type"]), (1.5, "Air Conditioner"))
            self.assertTrue(ac["image"].endswith("._SL500_.jpg"))
            specs, products, info = build_live(out)
            per = {}
            for p in products:
                per[p["subcategory"]] = per.get(p["subcategory"], 0) + 1
            self.assertEqual(per["smartwatch"], 100)                    # bundled + imported, still capped at 100
            self.assertEqual(import_catalog.main(["--out", str(out)]), 0)  # second run: already imported
        finally:
            import_catalog.API, import_amazon_in.ROWS_API = old_api, old_rows
            srv.shutdown()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
