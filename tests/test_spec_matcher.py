import unittest
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spec_matcher import extract_identity, compare_laptops

class Tests(unittest.TestCase):
 def test_exact_sku(self):
  a=extract_identity("Acer Aspire 5","Part No: UN.35MSI.02B")
  b=extract_identity("Acer Aspire 5","SKU: UN.35MSI.02B")
  self.assertEqual(compare_laptops(a,b)["method"],"EXACT_SKU")
 def test_spec_fallback(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB NVMe SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Intel Core i5-1335U 16GB DDR5 512GB SSD","")
  self.assertTrue(compare_laptops(a,b)["matched"])
  self.assertEqual(compare_laptops(a,b)["method"],"SPEC_MATCH")
 def test_cpu_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i7-1355U 16GB DDR5 512GB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_ram_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 8GB DDR5 512GB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_storage_conflict(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 1TB SSD","")
  self.assertFalse(compare_laptops(a,b)["matched"])
 def test_intel_core_5_model(self):
  a=extract_identity("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD","")
  b=extract_identity("Acer Aspire 7 A715-79G Core 5 210H 16GB DDR4 512GB SSD","")
  self.assertTrue(compare_laptops(a,b)["matched"])
 def test_insufficient_data(self):
  a=extract_identity("Acer Aspire 5","")
  self.assertFalse(compare_laptops(a,a)["matched"])
 def test_different_sku_blocks_fallback(self):
  a=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","Part No: UN.35MSI.02B")
  b=extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB SSD","Part No: UN.35MSI.03C")
  self.assertFalse(compare_laptops(a,b)["matched"])

import unittest as _u2
from spec_matcher import extract_sku as _extract_sku
class StarTechRegressionTests(_u2.TestCase):
    def test_mpn_beats_internal_sku_and_title_specs_win(self):
        # Realistic Star Tech page order: internal SKU near the top, Acer MPN
        # and the spec table next, related products (other CPUs) last.
        a = extract_identity(
            "Acer Aspire 15 AS15-42-R7 Ryzen 7 7730U 8GB RAM 15.6 inch Laptop",
            "SKU: 54502 MPN: UN.35MSI.026 RAM: 8GB DDR4 3200MHz "
            "Storage: 512GB PCIe Gen3 NVMe SSD related: Intel Core 3 100U 16GB DDR4 1TB SSD")
        self.assertEqual(a.sku, "UN.35MSI.026")
        self.assertEqual(a.processor, "RYZEN 7 7730U")
        self.assertEqual(a.ram_gb, 8)
        self.assertEqual(a.storage_gb, 512)
        self.assertEqual(a.storage_type, "SSD")
    def test_internal_numeric_sku_rejected(self):
        self.assertIsNone(_extract_sku("only SKU: 54502 here"))
        self.assertEqual(_extract_sku("SKU: UN35MSI02B"), "UN35MSI02B")
    def test_bare_nvme_storage(self):
        a = extract_identity("Acer Aspire 5 A515-58M Core i5-1335U 16GB DDR5 512GB NVMe", "")
        self.assertEqual(a.storage_gb, 512)
        self.assertEqual(a.storage_type, "SSD")
    def test_single_letter_model_prefix(self):
        a = extract_identity("Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD", "")
        self.assertEqual(a.model, "A715-79G")
    def test_model_as_sku_allows_spec_fallback_with_real_mpn(self):
        # UCC lists only the model as its "SKU"; Star Tech shows the real MPN.
        a = extract_identity(
            "Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512 PCIe NVMe RTX 3050", "SKU: A715-79G")
        b = extract_identity(
            "Acer Aspire 7 A715-79G Core 5 210H RTX 3050 4GB Gaming Laptop",
            "MPN: UN.DWCSI.004 Memory: 16GB DDR4 Storage: 512GB PCIe NVMe SSD")
        d = compare_laptops(a, b)
        self.assertTrue(d["matched"], d)
        self.assertEqual(d["method"], "SPEC_MATCH")
    def test_model_as_sku_still_rejects_different_variant(self):
        a = extract_identity(
            "Acer Aspire 7 A715-79G Intel Core 5 210H 16GB DDR4 512GB SSD", "SKU: A715-79G")
        b = extract_identity(
            "Acer Aspire 7 A715-79G Core 5 210H 8GB DDR4 512GB SSD", "MPN: UN.DWCSI.004")
        self.assertFalse(compare_laptops(a, b)["matched"])
if __name__=="__main__": unittest.main()
