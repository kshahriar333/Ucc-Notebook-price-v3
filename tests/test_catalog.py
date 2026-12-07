import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import catalog


class AcerCatalogueTests(unittest.TestCase):
    def test_extracts_acer_title_and_part_number(self):
        html = """
        <html><head><title>Acer Aspire 15</title></head>
        <body><h1>Acer Aspire 15 AS15-42</h1>
        <div>Part No: UN.35MSI.02B</div></body></html>
        """
        title, sku, is_acer = catalog.extract_identity(html, "https://ucc.com.bd/acer-aspire")
        self.assertIn("Acer", title)
        self.assertEqual(sku, "UN.35MSI.02B")
        self.assertTrue(is_acer)

    def test_excludes_non_acer_products(self):
        html = """
        <html><head><title>MSI Z590 Motherboard</title></head>
        <body><h1>MSI Z590</h1><div>Part No: 7D11-001R</div></body></html>
        """
        title, sku, is_acer = catalog.extract_identity(html, "https://ucc.com.bd/msi-z590")
        self.assertFalse(is_acer)

    def test_category_listing_keeps_only_same_host_product_links(self):
        html = """
        <div class="product-thumb">
          <a href="/acer-aspire-15">Acer Aspire 15</a>
          <a href="https://example.com/not-ours">External</a>
        </div>
        <a href="/category/other">Category</a>
        """
        links = catalog.listing_links(html, "https://www.ryans.com/category/all-laptop-acer", "ryans.com")
        self.assertEqual(links, {"https://www.ryans.com/acer-aspire-15"})

    def test_competitor_category_filters_non_acer_product_urls(self):
        html = """
        <div class="product-thumb">
          <a href="/acer-aspire-5-a515">Acer Aspire 5</a>
          <a href="/hp-15s-laptop">HP 15s</a>
          <a href="/product-123">Generic product without brand</a>
        </div>
        """
        links = catalog.listing_links(
            html, "https://www.startech.com.bd/acer-laptop",
            "startech.com.bd", require_acer=True
        )
        self.assertEqual(links, {"https://www.startech.com.bd/acer-aspire-5-a515"})

    def test_page_url_preserves_category_query(self):
        url = catalog.page_url("https://example.com/category?sort=price", 2)
        self.assertIn("sort=price", url)
        self.assertIn("page=2", url)


    def test_extract_identity_prefers_mpn_over_internal_sku(self):
        html = """
        <html><head><title>Acer Aspire 15</title></head>
        <body><h1>Acer Aspire 15 AS15-42-R7 Ryzen 7 7730U 8GB RAM</h1>
        <div>SKU: 54502</div><div>MPN: UN.35MSI.02B</div></body></html>
        """
        title, sku, is_acer = catalog.extract_identity(html, "https://www.startech.com.bd/acer-aspire-15")
        self.assertEqual(sku, "UN.35MSI.02B")
        self.assertTrue(is_acer)

    def test_bare_brand_path_is_not_a_product(self):
        html = """
        <div class="product-thumb">
          <a href="/acer">Acer brand shop</a>
          <a href="/acer-aspire-15-as15-42-r7">Acer Aspire 15</a>
        </div>
        """
        links = catalog.listing_links(
            html, "https://www.startech.com.bd/acer-laptop", "startech.com.bd", require_acer=True)
        self.assertEqual(links, {"https://www.startech.com.bd/acer-aspire-15-as15-42-r7"})


    def test_product_records_uses_fresh_cache_without_fetching(self):
        import time as _time
        class BoomSession:
            def get(self, url, headers=None, timeout=None):
                raise AssertionError("network must not be touched for fresh cache")

        url = "https://www.startech.com.bd/acer-aspire-15"
        cache = {url: {"name": "Acer Aspire 15", "sku": "UN.35MSI.02B", "v": catalog.CACHE_VERSION,
                       "identity": {"brand": "Acer"}, "fetched_at": _time.time()}}
        records = catalog.product_records(BoomSession(), [url], "Star Tech", cache=cache)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["sku"], "UN.35MSI.02B")

    def test_product_records_refetches_stale_cache(self):
        class FakeResp:
            status_code = 200
            text = "<html><body><h1>Acer Aspire 15</h1><p>MPN: UN.35MSI.02B</p></body></html>"
            def raise_for_status(self): pass

        class FakeSession:
            def get(self, url, headers=None, timeout=None):
                return FakeResp()

        url = "https://www.startech.com.bd/acer-aspire-15"
        cache = {url: {"name": "Stale", "sku": "OLD", "identity": {}, "fetched_at": 0}}
        records = catalog.product_records(FakeSession(), [url], "Star Tech",
                                          cache=cache, ttl_seconds=3600)
        self.assertEqual(records[0]["sku"], "UN.35MSI.02B")


    def test_model_as_sku_product_matches_by_specs(self):
        from spec_matcher import extract_identity as ex
        ref = ex("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD", "SKU: A715-79G")
        cand = ex("Acer Aspire 7 A715-79G Core 5 210H 16GB DDR4 512GB SSD", "MPN: UN.DWCSI.004")
        product = {"identity": ref.to_dict()}
        index = {"Star Tech": [{"name": "Acer Aspire 7 A715-79G", "sku": "UN.DWCSI.004",
                                 "identity": cand.to_dict(),
                                 "url": "https://www.startech.com.bd/acer-aspire-7-a715-79g-core-5-laptop"}]}
        url, method = catalog.find_verified_match(None, "Star Tech", product, index)
        self.assertEqual(method, "SPEC_MATCH")
        self.assertTrue(url.startswith("https://www.startech.com.bd/"))


    def test_product_records_refetches_old_cache_version(self):
        import time as _time

        class FakeResp:
            status_code = 200
            text = "<html><body><h1>Acer Aspire 15</h1><p>MPN: UN.35MSI.02B</p></body></html>"
            def raise_for_status(self): pass

        class FakeSession:
            def get(self, url, headers=None, timeout=None):
                return FakeResp()

        url = "https://www.startech.com.bd/acer-aspire-15"
        # Fresh timestamp but written by an older extractor version: must refetch.
        cache = {url: {"name": "StaleVersion", "sku": "OLD", "v": catalog.CACHE_VERSION - 1,
                       "identity": {}, "fetched_at": _time.time()}}
        records = catalog.product_records(FakeSession(), [url], "Star Tech", cache=cache)
        self.assertEqual(records[0]["sku"], "UN.35MSI.02B")
        self.assertEqual(cache[url]["v"], catalog.CACHE_VERSION)


    def test_manual_override_applies_when_specs_match(self):
        from spec_matcher import extract_identity as ex
        ref = ex("Acer Aspire 3 A325-53 Intel Core i5-1334U 8GB DDR4 512GB SSD", "MPN: UN.34YSI.024")
        cand = ex("Acer Aspire 3 A325-53-i5 Intel Core i5 1334U 8GB RAM 512GB SSD", "MPN: UN.34YSI.01B")
        product = {"id": "UN34YSI024", "identity": ref.to_dict(),
                   "urls": {"Techland": ""}, "match_methods": {"Techland": "NO_MATCH"}}
        index = {"Techland": [{"name": cand.sku, "sku": cand.sku, "identity": cand.to_dict(),
                                "url": "https://www.techlandbd.com/acer-aspire-3-a325-53-i5-laptop"}]}
        overrides = {"UN34YSI024": {"Techland": "https://www.techlandbd.com/acer-aspire-3-a325-53-i5-laptop?srsltid=xyz"}}
        catalog.apply_manual_overrides([product], index, overrides)
        self.assertEqual(product["match_methods"]["Techland"], "MANUAL_SPEC_MATCH")
        self.assertEqual(product["urls"]["Techland"],
                         "https://www.techlandbd.com/acer-aspire-3-a325-53-i5-laptop")

    def test_manual_override_rejected_when_specs_differ(self):
        from spec_matcher import extract_identity as ex
        ref = ex("Acer Aspire 3 A325-53 Intel Core i5-1334U 8GB DDR4 512GB SSD", "MPN: UN.34YSI.024")
        cand = ex("Acer Aspire 3 A325-53-i5 Intel Core i5 1334U 16GB DDR4 512GB SSD", "MPN: UN.34YSI.01B")
        product = {"id": "UN34YSI024", "identity": ref.to_dict(),
                   "urls": {"Techland": ""}, "match_methods": {"Techland": "NO_MATCH"}}
        index = {"Techland": [{"name": "x", "sku": cand.sku, "identity": cand.to_dict(),
                                "url": "https://www.techlandbd.com/other"}]}
        overrides = {"UN34YSI024": {"Techland": "https://www.techlandbd.com/other"}}
        catalog.apply_manual_overrides([product], index, overrides)
        self.assertEqual(product["match_methods"]["Techland"], "NO_MATCH")

    def test_manual_override_rejected_when_url_not_in_index(self):
        from spec_matcher import extract_identity as ex
        ref = ex("Acer Aspire 3 A325-53 Intel Core i5-1334U 8GB DDR4 512GB SSD", "MPN: UN.34YSI.024")
        product = {"id": "UN34YSI024", "identity": ref.to_dict(),
                   "urls": {"Techland": ""}, "match_methods": {"Techland": "NO_MATCH"}}
        overrides = {"UN34YSI024": {"Techland": "https://www.techlandbd.com/not-discovered"}}
        catalog.apply_manual_overrides([product], {"Techland": []}, overrides)
        self.assertEqual(product["match_methods"]["Techland"], "NO_MATCH")


if __name__ == "__main__":
    unittest.main()
