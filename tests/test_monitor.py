import unittest
import os
import sys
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

class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.urls = {"UCC":"ucc", "Ryans":"ryans", "Star Tech":"star", "Techland":"tech"}
        self.product = [{"id":SKU, "name":"Acer Aspire 15", "sku":SKU, "urls":self.urls}]
        self.now = datetime(2026,11,25,14,0)
        self.pages = {url:page() for url in self.urls.values()}

    def test_sku_and_price_parse(self):
        r = monitor.check_site("Ryans","ryans",monitor.norm(SKU),FakeSession(self.pages))
        self.assertEqual(r["price"],77500)
        self.assertEqual(r["sku_status"],"VERIFIED")

    def test_wrong_sku_never_compares_price(self):
        pages=dict(self.pages); pages["star"]=page(57900,"UN.35MSI.00M")
        r=monitor.check_site("Star Tech","star",monitor.norm(SKU),FakeSession(pages))
        self.assertEqual(r["status"],"SKU_MISMATCH")
        self.assertIsNone(r["price"])

    def test_unverified_sku_never_compares_price(self):
        pages=dict(self.pages); pages["star"]="<html><h1>Acer Aspire 15</h1><p>Price ৳77,500</p></html>"
        r=monitor.check_site("Star Tech","star",monitor.norm(SKU),FakeSession(pages))
        self.assertEqual(r["status"],"SKU_UNVERIFIED")
        self.assertIsNone(r["price"])

    def test_price_drop_alert(self):
        first,_=monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertTrue(first and "Monitoring started" in first[0])
        changed=dict(self.pages); changed["star"]=page(74500)
        alerts,_=monitor.run(self.product,monitor.run(self.product,{},FakeSession(self.pages),self.now,sleep=0)[1],FakeSession(changed),self.now,sleep=0)
        self.assertTrue(any("Star Tech price DOWN" in msg for msg in alerts))

    def test_missing_competitor_is_explicit(self):
        p=[{"id":SKU,"name":"Acer Aspire 15","sku":SKU,
            "urls":{"UCC":"ucc","Ryans":"ryans","Star Tech":"","Techland":"tech"}}]
        msgs,_=monitor.run(p,{},FakeSession(self.pages),self.now,sleep=0)
        self.assertTrue(any("same-SKU product page not found" in msg for msg in msgs))

    def test_startech_mpn_beats_internal_sku(self):
        pages = dict(self.pages)
        pages["star"] = """<html><head><meta property="product:price:amount" content="85000"></head>
        <body><h1>Acer Aspire 15 AS15-42-R7 Ryzen 7 7730U 8GB RAM</h1>
        <p>SKU: 54502</p><p>MPN: UN.35MSI.02B</p>
        <p>Memory: 8GB DDR4 3200MHz Storage: 512GB PCIe Gen3 NVMe SSD</p></body></html>"""
        pages["ryans"] = pages["star"]
        r = monitor.check_site("Star Tech", "star", monitor.norm(SKU), FakeSession(pages))
        self.assertEqual(r["price"], 85000)
        self.assertEqual(r["sku_status"], "VERIFIED")

    def test_chunk_text_breaks_on_newlines(self):
        text = "\n".join("line-%03d %s" % (i, "x" * 20) for i in range(300))
        chunks = monitor.chunk_text(text, limit=500)
        self.assertTrue(all(len(c) <= 500 for c in chunks))
        self.assertEqual("\n".join(chunks), text)

    def test_chunk_text_hard_splits_long_line(self):
        chunks = monitor.chunk_text("x" * 1200, limit=500)
        self.assertEqual([len(c) for c in chunks], [500, 500, 200])

    def test_spec_match_bypasses_model_as_sku_mismatch(self):
        from spec_matcher import extract_identity as ex_id
        ref = ex_id("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD", "SKU: A715-79G")
        pages = dict(self.pages)
        pages["star"] = """<html><head><meta property="product:price:amount" content="115000"></head>
        <body><h1>Acer Aspire 7 A715-79G Core 5 210H 16GB DDR4 512GB SSD</h1>
        <p>MPN: UN.DWCSI.004</p></body></html>"""
        r = monitor.check_site("Star Tech", "star", monitor.norm("A715-79G"),
                               FakeSession(pages), ref.to_dict(), "SPEC_MATCH")
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["price"], 115000)
        self.assertEqual(r["sku_status"], "SPEC_MATCH")

    def test_manual_spec_match_ignores_part_number_but_checks_specs(self):
        from spec_matcher import extract_identity as ex_id
        ref = ex_id("Acer Aspire 3 A325-53 Intel Core i5-1334U 8GB DDR4 512GB SSD", "MPN: UN.34YSI.024")
        pages = dict(self.pages)
        pages["tech"] = """<html><head><meta property="product:price:amount" content="81900"></head>
        <body><h1>Acer Aspire 3 A325-53-i5 Intel Core i5 1334U 8GB RAM 512GB SSD</h1>
        <p>MPN: UN.34YSI.01B</p></body></html>"""
        r = monitor.check_site("Techland", "tech", monitor.norm("UN.34YSI.024"),
                               FakeSession(pages), ref.to_dict(), "MANUAL_SPEC_MATCH")
        self.assertEqual(r["status"], "OK")
        self.assertEqual(r["price"], 81900)
        self.assertEqual(r["sku_status"], "MANUAL_SPEC_MATCH")

    def test_out_of_stock_page_borrows_no_related_price(self):
        pages = dict(self.pages)
        filler = "specification details redacted prose " * 400
        pages["ryans"] = f"""<html><body>
        <h1>Acer Aspire 15 AS15-42-R3 Ryzen 3 7330U 8GB RAM 512GB SSD</h1>
        <div class="price">Out Of Stock</div>
        <p>Part No: {SKU}</p><p>{filler}</p>
        <p>Similar Products Acer Aspire 3 Tk 59,000</p></body></html>"""
        r = monitor.check_site("Ryans", "ryans", monitor.norm(SKU), FakeSession(pages))
        self.assertEqual(r["status"], "OUT_OF_STOCK")
        self.assertIsNone(r["price"])

    def test_price_from_text_ignores_distant_related_price(self):
        text = "Acer Aspire 15 AS15-42 " + ("filler words here " * 800) + "Tk 59,000"
        self.assertIsNone(monitor.price_from_text(text, "Acer Aspire 15 AS15-42"))

if __name__=="__main__":
    unittest.main()
