"""Laptop identity extraction and matching.

Two hard lessons baked in here (found by probing the live retailers):

1. Retailers label the *Acer* part number differently. Star Tech shows its
   own internal numeric code under "SKU:" near the top of the page and the
   real Acer part number under "MPN:" in the spec table. Taking the first
   labelled code in the text therefore poisons matching, so ``extract_sku``
   searches by label priority (Part No / MPN first, generic SKU last, and
   only accepts SKU values that look like manufacturer part numbers).

2. A product page also contains related-product sections, so "first CPU in
   pattern order" can pick another laptop's specs. Extraction therefore
   prefers the product title, then the earliest match in the page text
   (the spec table comes before related products), across all patterns.
"""
import re
from dataclasses import dataclass, asdict, replace
from typing import Optional

def normalize(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

def first(patterns, text):
    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return None

@dataclass
class LaptopIdentity:
    brand: Optional[str] = None
    series: Optional[str] = None
    model: Optional[str] = None
    processor: Optional[str] = None
    ram_gb: Optional[int] = None
    ram_type: Optional[str] = None
    storage_gb: Optional[int] = None
    storage_type: Optional[str] = None
    sku: Optional[str] = None
    def to_dict(self): return asdict(self)

# ---------------------------------------------------------------------------
# SKU / part-number extraction (label priority, see module docstring)
# ---------------------------------------------------------------------------
_PART_LABEL_RE = re.compile(
    r"(?:Part\s*(?:No\.?|Number|#)|MPN)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9._/\-]{2,})", re.I)
_SKU_LABEL_RE = re.compile(
    r"\bSKU\s*[:#\-]?\s*([A-Z0-9][A-Z0-9._/\-]{2,})", re.I)
_DOTTED_PN_RE = re.compile(r"\b([A-Z]{2}\.[A-Z0-9]{2,12}\.[A-Z0-9]{2,12})\b")

def _plausible_sku(value):
    """Manufacturer part numbers contain letters+digits (UN.35MSI.02B,
    NH.QX9SI.001, UN35MSI02B). Pure-numeric codes are retailer-internal."""
    v = normalize(value)
    return len(v) >= 6 and any(c.isalpha() for c in v) and any(c.isdigit() for c in v)

def extract_sku(text):
    if not text:
        return None
    m = _PART_LABEL_RE.search(text)
    if m:
        return m.group(1).strip(".")
    for m in _SKU_LABEL_RE.finditer(text):
        if _plausible_sku(m.group(1)):
            return m.group(1).strip(".")
    dotted = set(_DOTTED_PN_RE.findall(text.upper()))
    if len(dotted) == 1:
        return dotted.pop()
    return None

# ---------------------------------------------------------------------------
# Field extraction (title first, then earliest match in the page text)
# ---------------------------------------------------------------------------
_CPU_PATTERNS = [
    r"\b(INTEL\s+CORE\s+ULTRA\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
    r"\b(CORE\s+ULTRA\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
    r"\b(INTEL\s+CORE\s+i[3579][ -]?\d{3,5}[A-Z]{0,2})\b",
    r"\b(CORE\s+i[3579][ -]?\d{3,5}[A-Z]{0,2})\b",
    r"\b(INTEL\s+CORE\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
    r"\b(CORE\s+[3579]\s+\d{3,5}[A-Z]{0,2})\b",
    r"\b(INTEL\s+PROCESSOR\s+N\d{2,3})\b",
    r"\b(AMD\s+RYZEN\s+[3579]\s+\d{4,5}[A-Z]{0,2})\b",
    r"\b(RYZEN\s+[3579]\s+\d{4,5}[A-Z]{0,2})\b",
]
_SERIES_PATTERNS = [
    r"\b(ASPIRE\s*[A-Z]?\s*\d{1,2})\b",
    r"\b(NITRO\s*[A-Z]?\s*\d{1,2})\b",
    r"\b(SWIFT\s*(?:GO|EDGE|X)?\s*\d{1,2})\b",
    r"\b(TRAVELMATE\s*[A-Z]?\s*\d{1,2})\b",
    r"\b(EXTENSA\s*\d{1,2})\b",
    r"\b(PREDATOR\s*(?:HELIOS|TRITON)\s*(?:NEO\s*)?\d{1,2})\b",
    r"\b(CHROMEBOOK\s*\d{1,2})\b",
]
_MODEL_PATTERNS = [
    # 1-4 letter prefixes: A715-79G as well as older AS15-42 style models.
    r"\b([A-Z]{1,4}\d{2,3}[- ][A-Z0-9]{2,12})\b",
    r"\b([A-Z]{1,4}\d{2,3})\b",
]

def _earliest(patterns, text):
    """Earliest-position match across all patterns (pattern order breaks ties)."""
    best = None
    for order, pattern in enumerate(patterns):
        for m in re.finditer(pattern, text, re.I):
            candidate = (m.start(), order, re.sub(r"\s+", " ", m.group(1)).strip())
            if best is None or candidate[:2] < best[:2]:
                best = candidate
    return best[2] if best else None

def _clean_cpu(cpu):
    if cpu:
        cpu = re.sub(r"\s+", " ", cpu).replace("INTEL ", "").replace("AMD ", "")
    return cpu

def _ram_in(text):
    """Return (gb, type_or_None) or (None, None). prefers GB+DDR pairs,
    earliest in the text; falls back to 'NGB RAM' wording."""
    best = None
    for m in re.finditer(r"\b(\d{1,3})\s*GB\s*(DDR[345]|LPDDR[345X]?)\b", text, re.I):
        if best is None or m.start() < best[0]:
            best = (m.start(), int(m.group(1)), m.group(2).upper())
    if best:
        return best[1], best[2]
    m = re.search(r"\b(\d{1,3})\s*GB\s*(?:RAM|MEMORY)\b", text, re.I)
    if m:
        return int(m.group(1)), None
    return None, None

def _storage_in(text):
    """Return (gb, 'SSD'/'HDD') or (None, None). Handles '512GB NVMe SSD',
    '512GB PCIe Gen3 NVMe SSD', bare '512GB NVMe' (implies SSD) and TB sizes."""
    candidates = []
    pcie = r"(?:PCIE\S*(?:\s+GEN\d)?\s*)?"
    for m in re.finditer(
            r"\b(\d{3,4})\s*GB\s*" + pcie + r"(?:NVME\s*)?(SSD|HDD)\b", text, re.I):
        candidates.append((m.start(), int(m.group(1)), m.group(2).upper()))
    for m in re.finditer(
            r"\b(\d{3,4})\s*GB\s*" + pcie + r"NVME\b", text, re.I):
        candidates.append((m.start(), int(m.group(1)), "SSD"))
    for m in re.finditer(
            r"\b([1-9])\s*TB\s*" + pcie + r"(?:NVME\s*)?(SSD|HDD)\b", text, re.I):
        candidates.append((m.start(), int(m.group(1)) * 1024, m.group(2).upper()))
    for m in re.finditer(r"\b([1-9])\s*TB\s*" + pcie + r"NVME\b", text, re.I):
        candidates.append((m.start(), int(m.group(1)) * 1024, "SSD"))
    # Bare "512 PCIe NVMe" without the GB unit (common in UCC titles).
    for m in re.finditer(r"\b(\d{3,4})\s*PCIE\S*(?:\s+GEN\d)?\s*NVME\b", text, re.I):
        candidates.append((m.start(), int(m.group(1)), "SSD"))
    if candidates:
        _, gb, stype = min(candidates)
        return gb, stype
    return None, None

def extract_identity(title, page_text):
    title_u = re.sub(r"\s+", " ", str(title or "")).upper()
    page_u = re.sub(r"\s+", " ", str(page_text or "")).upper()

    brand = "Acer" if re.search(r"\bACER\b", title_u) or re.search(r"\bACER\b", page_u) else None
    series = _earliest(_SERIES_PATTERNS, title_u) or _earliest(_SERIES_PATTERNS, page_u)
    model = _earliest(_MODEL_PATTERNS, title_u) or _earliest(_MODEL_PATTERNS, page_u)

    cpu = _clean_cpu(_earliest(_CPU_PATTERNS, title_u) or _earliest(_CPU_PATTERNS, page_u))

    ram, rtype = _ram_in(title_u)
    if ram is None:
        ram, rtype = _ram_in(page_u)
    elif rtype is None:
        # title gave capacity only (e.g. "8GB RAM"); borrow the type from the
        # spec table only if it describes the same capacity.
        page_ram, page_type = _ram_in(page_u)
        if page_ram == ram:
            rtype = page_type

    storage, stype = _storage_in(title_u)
    if storage is None:
        storage, stype = _storage_in(page_u)

    sku = extract_sku(page_text or title or "")
    if sku is None:
        sku = extract_sku(f"{title or ''} {page_text or ''}")

    return LaptopIdentity(brand, series, model, cpu, ram, rtype, storage, stype, sku)

def effective_sku(identity):
    """The manufacturer part number, or None when the 'SKU' is just the
    model number itself (e.g. UCC lists A715-79G). Such a value carries no
    variant information, so it must not veto a spec-identical match against
    a page showing the real MPN (e.g. UN.DWCSI.004)."""
    if identity.sku and identity.model and normalize(identity.sku) == normalize(identity.model):
        return None
    return identity.sku


def compare_laptops(a, b):
    sa, sb = normalize(effective_sku(a)), normalize(effective_sku(b))
    if sa and sb:
        return {"matched": sa == sb, "method": "EXACT_SKU" if sa == sb else "SKU_CONFLICT", "reasons": ["SKU exact" if sa == sb else "SKU differs"]}
    required = ("brand", "series", "processor", "ram_gb", "storage_gb", "storage_type")
    missing = [k for k in required if getattr(a, k) in (None, "") or getattr(b, k) in (None, "")]
    if missing: return {"matched": False, "method": "INSUFFICIENT_SPECS", "reasons": ["Missing: " + ", ".join(missing)]}
    diffs = []
    for k in required:
        x, y = getattr(a, k), getattr(b, k)
        if normalize(x) != normalize(y): diffs.append(f"{k}: {x} != {y}")
    if a.ram_type and b.ram_type and a.ram_type != b.ram_type: diffs.append(f"ram_type: {a.ram_type} != {b.ram_type}")
    if a.model and b.model and normalize(a.model) != normalize(b.model): diffs.append(f"model: {a.model} != {b.model}")
    if diffs: return {"matched": False, "method": "SPEC_CONFLICT", "reasons": diffs}
    return {"matched": True, "method": "SPEC_MATCH", "reasons": ["Acer series/model, processor, RAM and storage match"]}


def compare_specs_only(a, b):
    """Spec-fingerprint comparison ignoring part numbers entirely. Only for
    human-confirmed manual overrides (see catalog.apply_manual_overrides):
    the human asserts the pages are the same variant despite different
    retailer/region part numbers, and every extracted spec must still match."""
    return compare_laptops(replace(a, sku=None), replace(b, sku=None))
