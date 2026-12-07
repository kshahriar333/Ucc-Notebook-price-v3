import csv
import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import monitor

SKU = "UN.35MSI.02B"

def page(price=77500, sku=SKU):
    return f"""<html><head><meta property="product:price:amount" content="{price}"></head>
    <body><h1>Acer Aspire 15 AS15-42-R5</h1><p>Part No: {sku}</p></body></html>"""

class FakeResponse:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

class FakeSession:
    def __init__(self, pages):
        self.pages = pages
    def get(self, url, headers=None, timeout=None):
        if url not in self.pages:
            return FakeResponse("Just a moment...", 403)
        return FakeResponse(self.pages[url])

class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.urls = {"UCC": "ucc", "Ryans": "ryans", "Star Tech": "star", "Techland": "tech"}
        self.product = [{"id": SKU, "name": "Acer Aspire 15", "sku": SKU, "urls": self.urls}]
        self.now = datetime(2026, 11, 25, 14, 0)
        self.pages = {url: page() for url in self.urls.values()}

    def test_alert_threshold_suppresses_small_change(self):
        _, state1 = monitor.run(self.product, {}, FakeSession(self.pages), self.now, sleep=0)
        changed = dict(self.pages)
        changed["star"] = page(76500)  # -1.3%
        quiet, _ = monitor.run(self.product, state1, FakeSession(changed), self.now,
                               sleep=0, alert_pct=5.0)
        self.assertEqual(quiet, [])
        loud, _ = monitor.run(self.product, state1, FakeSession(changed), self.now,
                              sleep=0, alert_pct=0.0)
        self.assertTrue(any("Star Tech price DOWN" in m for m in loud))

    def test_history_roundtrip_and_trend(self):
        _, state1 = monitor.run(self.product, {}, FakeSession(self.pages), self.now, sleep=0)
        events = monitor.build_history_events(self.product, state1, self.now)
        self.assertEqual(len(events), 4)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "price_history.jsonl")
            monitor.append_history(path, events)
            changed = dict(self.pages)
            changed["star"] = page(74500)
            _, state2 = monitor.run(self.product, state1, FakeSession(changed), self.now, sleep=0)
            monitor.append_history(path, monitor.build_history_events(self.product, state2, self.now))
            loaded = monitor.load_history(path)
        trend = monitor.price_trend(loaded, SKU, "Star Tech")
        self.assertEqual(trend["first"], 77500)
        self.assertEqual(trend["last"], 74500)
        self.assertEqual(trend["points"], 2)
        self.assertIsNone(monitor.price_trend(loaded, SKU, "NoSuchSite"))

    def test_csv_report(self):
        _, state1 = monitor.run(self.product, {}, FakeSession(self.pages), self.now, sleep=0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.csv")
            monitor.write_price_report(path, self.product, state1, self.now)
            with open(path, newline="", encoding="utf-8") as f:
                rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["checked_at", "id", "sku", "name", "site", "price", "status", "url"])
        self.assertEqual(len(rows), 5)
        star_row = [r for r in rows if r[4] == "Star Tech"][0]
        self.assertEqual(star_row[5], "77500")
        self.assertEqual(star_row[6], "OK")

    def test_blocked_fetch_is_classified(self):
        empty = FakeSession({})
        r = monitor.check_site("Ryans", "ryans", monitor.norm(SKU), empty)
        self.assertEqual(r["status"], "BLOCKED")

    def test_discount_price_from_text(self):
        text = "Acer Aspire 15 ৳85,000 ৳77,500 incl. VAT"
        self.assertEqual(monitor.price_from_text(text, "Acer Aspire 15"), 77500)


if __name__ == "__main__":
    unittest.main()
