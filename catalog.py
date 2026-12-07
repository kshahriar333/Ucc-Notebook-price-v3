"""Discover UCC Acer laptops and exact-SKU pages from the three Acer categories."""
import json
import os
import re
import time
from urllib.parse import urljoin, urlparse, parse_qsl, urlencode, urlunparse

import requests
from bs4 import BeautifulSoup

from monitor import HEADERS, PRODUCTS_FILE, norm, check_site, visible_text
from spec_matcher import extract_identity as extract_laptop_identity, extract_sku, effective_sku, compare_laptops, compare_specs_only

UCC_CATEGORY = "https://www.ucc.com.bd/laptops"
COMPETITOR_CATEGORIES = {
    "Ryans": "https://www.ryans.com/category/all-laptop-acer",
    "Star Tech": "https://www.startech.com.bd/acer-laptop",
    "Techland": "https://www.techlandbd.com/shop-laptop-computer/brand-laptops/shop-acer-laptop",
}
HOSTS = {
    "UCC": "ucc.com.bd",
    "Ryans": "ryans.com",
    "Star Tech": "startech.com.bd",
    "Techland": "techlandbd.com",
}
TIMEOUT = (12, 25)
MAX_CATEGORY_PAGES = 30
CARD_SELECTORS = (
    ".product-thumb", ".product-layout", ".product-item", ".product-card",
    ".product-grid .item", ".product-list .item", "[class*='product-item']",
    "[class*='product-card']",
)
EXCLUDED_PATHS = (
    "category", "brand", "search", "account", "checkout", "compare",
    "wishlist", "blog", "news", "contact", "information", "cart",
    "shop-laptop-computer", "all-laptop-acer", "acer-laptop",
)
EXACT_EXCLUDED_PATHS = {"acer", "laptops", "acer-brand-laptops"}

# Identity cache: product title/SKU/specs rarely change, prices are always
# fetched fresh by monitor.py. Caching identities avoids re-inspecting every
# competitor detail page on every run. Disable with CATALOG_CACHE_TTL_DAYS=0.
# CACHE_VERSION must be bumped whenever identity extraction logic changes,
# otherwise pages cached by the old logic keep feeding stale identities.
CACHE_VERSION = 2
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.getenv("CATALOG_CACHE_FILE", os.path.join(BASE_DIR, "catalog_cache.json"))
CACHE_TTL_SECONDS = float(os.getenv("CATALOG_CACHE_TTL_DAYS", "7")) * 86400

# Human-confirmed matches for pages the automatic matcher rejects because
# both sides show real but different part numbers (same variant, different
# retailer/region PN). See apply_manual_overrides and README.
OVERRIDES_FILE = os.getenv("MANUAL_OVERRIDES_FILE", os.path.join(BASE_DIR, "overrides.json"))


def load_cache(path):
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(path, cache):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as file:
        json.dump(cache, file, ensure_ascii=False)
    os.replace(tmp, path)


def _cache_fresh(entry, ttl_seconds, now=None):
    if not entry or ttl_seconds <= 0:
        return False
    if entry.get("v") != CACHE_VERSION:
        return False
    return (time.time() if now is None else now) - entry.get("fetched_at", 0) < ttl_seconds


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def get(session, url):
    """Fetch with retries on transient failures. 4xx (incl. retailer bot
    blocks) is not retried — the block is respected immediately."""
    last = None
    for attempt in range(3):
        try:
            response = session.get(url, headers=HEADERS, timeout=TIMEOUT)
        except requests.RequestException as exc:
            last = exc
            time.sleep(1 + attempt)
            continue
        if response.status_code >= 500:
            last = requests.HTTPError(f"{response.status_code} for {url}", response=response)
            time.sleep(1 + attempt)
            continue
        response.raise_for_status()
        return response.text
    raise last


def page_url(base, page):
    if page == 1:
        return base
    parsed = urlparse(base)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["page"] = str(page)
    return urlunparse(parsed._replace(query=urlencode(query)))


def is_product_path(url, host):
    parsed = urlparse(url)
    if parsed.netloc.lower().removeprefix("www.") != host:
        return False
    path = parsed.path.strip("/").lower()
    if not path or path.count("/") > 2:
        return False
    if any(part in path for part in EXCLUDED_PATHS):
        return False
    if path in EXACT_EXCLUDED_PATHS:
        return False
    return True


def listing_links(html, listing_url, host, require_acer=False):
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for selector in CARD_SELECTORS:
        cards = soup.select(selector)
        if cards:
            break

    anchors = []
    if cards:
        for card in cards:
            anchors.extend(card.select("a[href]"))
    else:
        anchors = soup.select("a[href]")

    links = set()
    for anchor in anchors:
        href = anchor.get("href", "").strip()
        if not href:
            continue
        url = urljoin(listing_url, href).split("#", 1)[0]
        anchor_text = clean(anchor.get_text(" ", strip=True)).lower()
        if is_product_path(url, host):
            if require_acer and "acer" not in url.lower() and "acer" not in anchor_text:
                continue
            links.add(url)
    return links


def discover_listing_products(session, category_url, site):
    host = HOSTS[site]
    found = set()
    empty_streak = 0
    for page in range(1, MAX_CATEGORY_PAGES + 1):
        url = page_url(category_url, page)
        html = get(session, url)
        batch = listing_links(html, url, host, require_acer=(site != "UCC"))
        new_links = batch - found
        found.update(batch)
        print(f"{site} category page {page}: {len(batch)} links, {len(new_links)} new")
        # Require two consecutive pages with nothing new before stopping:
        # some retailers repeat a sponsored/footer block on page 2, which a
        # single-empty-page break would mistake for the end of the listing.
        if page > 1 and not new_links:
            empty_streak += 1
            if empty_streak >= 2:
                break
        else:
            empty_streak = 0
        time.sleep(0.25)
    return sorted(found)


def extract_identity(html, url):
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    title = clean(
        heading.get_text(" ", strip=True) if heading
        else (soup.title.get_text(" ", strip=True) if soup.title else url)
    )
    text = clean(soup.get_text(" ", strip=True))

    brand_values = []
    for tag in soup.select('[itemprop="brand"], meta[property="product:brand"], meta[name="brand"]'):
        brand_values.extend([tag.get("content", ""), tag.get_text(" ", strip=True)])
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                brand = item.get("brand")
                if isinstance(brand, dict):
                    brand_values.append(brand.get("name", ""))
                elif isinstance(brand, str):
                    brand_values.append(brand)
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))

    # Label priority (spec_matcher.extract_sku): "MPN:"/"Part No:" beats a
    # retailer's own internal "SKU:" code shown earlier on the page.
    sku = extract_sku(text)
    is_acer = "acer" in title.lower() or any("acer" in str(v).lower() for v in brand_values)
    return title, sku, is_acer


def product_records(session, urls, site, cache=None, ttl_seconds=None):
    if ttl_seconds is None:
        ttl_seconds = CACHE_TTL_SECONDS
    records = []
    for index, url in enumerate(urls, 1):
        cached = cache.get(url) if cache else None
        if cached and _cache_fresh(cached, ttl_seconds):
            records.append({"name": cached["name"], "sku": cached.get("sku"),
                            "identity": cached["identity"], "url": url})
            continue
        try:
            html = get(session, url)
            title, sku, is_acer = extract_identity(html, url)
            if is_acer:
                identity = extract_laptop_identity(title, visible_text(html))
                record = {"name": title, "sku": sku, "identity": identity.to_dict(), "url": url}
                records.append(record)
                if cache is not None:
                    cache[url] = {"name": title, "sku": sku, "v": CACHE_VERSION,
                                  "identity": record["identity"], "fetched_at": time.time()}
        except Exception as exc:
            print(f"{site} detail skipped: {url} ({type(exc).__name__}: {str(exc)[:100]})")
        if index % 20 == 0:
            print(f"{site}: inspected {index}/{len(urls)} product pages")
        time.sleep(0.12)
    return records


def identity_from_dict(data):
    from spec_matcher import LaptopIdentity
    return LaptopIdentity(**{k: data.get(k) for k in LaptopIdentity.__dataclass_fields__})


def find_verified_match(session, site, reference, index):
    ref_identity = identity_from_dict(reference["identity"])
    # Pass 1: exact SKU match always wins, regardless of category ordering.
    ref_sku = norm(ref_identity.sku)
    if ref_sku:
        for record in index.get(site, []):
            candidate = identity_from_dict(record["identity"])
            if candidate.sku and norm(candidate.sku) == ref_sku:
                print(f"    {site}: EXACT_SKU -> {record['url']}")
                return record["url"], "EXACT_SKU"
    # Pass 2: only when at least one side lacks a SKU, require the full spec
    # fingerprint. Conflicting SKUs are explicitly excluded.
    for record in index.get(site, []):
        candidate = identity_from_dict(record["identity"])
        if effective_sku(ref_identity) and effective_sku(candidate):
            continue
        decision = compare_laptops(ref_identity, candidate)
        if decision["matched"] and decision["method"] == "SPEC_MATCH":
            print(f"    {site}: SPEC_MATCH -> {record['url']}")
            return record["url"], "SPEC_MATCH"
    return "", "NO_MATCH"


def _load_existing_products(path):
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return None
    if isinstance(data, list) and data and all(
            isinstance(p, dict) and p.get("identity") and p.get("urls") for p in data):
        return data
    return None


def load_overrides(path):
    """Human-confirmed manual matches: {product_id: {site: url}}."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _clean_url(url):
    return str(url or "").split("?", 1)[0].split("#", 1)[0]


def apply_manual_overrides(products, competitor_index, overrides):
    """Apply operator-confirmed matches that automatic matching rejected.

    An override only takes effect when the override URL was actually found
    in that retailer's Acer-category index *and* every extracted spec
    (series/model/processor/RAM/storage) still matches, ignoring part
    numbers. The price re-verification in monitor.py enforces the specs
    again on every run (method MANUAL_SPEC_MATCH)."""
    for product in products:
        entries = overrides.get(product.get("id")) or overrides.get(norm(product.get("sku"))) or {}
        if not isinstance(entries, dict):
            continue
        ref_identity = identity_from_dict(product["identity"])
        for site, url in entries.items():
            if site not in COMPETITOR_CATEGORIES:
                print(f"  override ignored ({site}): unknown retailer for {product.get('id')}")
                continue
            clean_url = _clean_url(url)
            candidate = next((r for r in competitor_index.get(site, [])
                              if _clean_url(r["url"]) == clean_url), None)
            if candidate is None:
                print(f"  override not in {site} category index (skipped): {clean_url}")
                continue
            decision = compare_specs_only(ref_identity, identity_from_dict(candidate["identity"]))
            if decision["matched"]:
                product["urls"][site] = clean_url
                product["match_methods"][site] = "MANUAL_SPEC_MATCH"
                print(f"  override applied {site}: MANUAL_SPEC_MATCH -> {clean_url}")
            else:
                print(f"  override rejected {site} (specs differ: {decision.get('reasons')}): {clean_url}")
    return products


def build_catalog(output_file=None, write_output=True, use_cache=True, cache_file=None, overrides_file=None):
    """Discover the catalogue. ``write_output=False`` (dry runs) returns the
    products without touching products.json at all. The output path honours
    the PRODUCTS_FILE environment variable via monitor.PRODUCTS_FILE."""
    output_file = output_file or PRODUCTS_FILE
    cache_path = cache_file or CACHE_FILE
    cache = load_cache(cache_path) if use_cache else None
    with requests.Session() as session:
        session.headers.update(HEADERS)

        # UCC's all-laptop category is the source, but only Acer product details
        # are retained. Z-series boards and every non-Acer product are excluded.
        try:
            ucc_links = discover_listing_products(session, UCC_CATEGORY, "UCC")
            print("UCC listing product links:", len(ucc_links))
            ucc_records = product_records(session, ucc_links, "UCC", cache=cache)
        except Exception as exc:
            # A UCC outage should not lose monitoring entirely: fall back to
            # the last saved catalogue when one exists, and say so loudly.
            fallback = _load_existing_products(output_file)
            if not fallback:
                raise RuntimeError(
                    f"UCC discovery failed ({type(exc).__name__}: {exc}) and no "
                    f"usable existing catalogue at {output_file}.") from exc
            print(f"WARNING: UCC discovery failed ({exc}); reusing existing "
                  f"catalogue with {len(fallback)} products from {output_file}.")
            products = fallback
            ucc_records = None
        if ucc_records is not None:
            products_by_sku = {}
            for record in ucc_records:
                sku = record.get("sku")
                key = norm(sku) if sku else "NOSKU-" + norm(record["url"])
                products_by_sku.setdefault(key, {
                    "id": key, "name": record["name"], "sku": sku,
                    "identity": record["identity"],
                    "urls": {"UCC": record["url"], "Ryans": "", "Star Tech": "", "Techland": ""},
                    "match_methods": {"UCC": "UCC_SOURCE", "Ryans": "", "Star Tech": "", "Techland": ""},
                })
            products = list(products_by_sku.values())
            print("UCC Acer products discovered:", len(products))
            if not products:
                raise RuntimeError("No Acer laptop was found on UCC. Existing state was not replaced.")

        # Build each competitor index only from the Acer category URL supplied
        # by the user. No generic laptop searches and no non-Acer category scans.
        competitor_index = {}
        site_errors = {}
        for site, category in COMPETITOR_CATEGORIES.items():
            try:
                links = discover_listing_products(session, category, site)
                print(f"{site} Acer listing product links:", len(links))
                competitor_index[site] = product_records(session, links, site, cache=cache)
                print(f"{site} Acer product details inspected:", len(competitor_index[site]))
            except requests.HTTPError as exc:
                # Some retailers block automated category requests (e.g. HTTP 403).
                # Respect the block, continue other retailers, and never guess prices.
                print(f"{site} Acer category unavailable: {exc}. Skipping this retailer for this run.")
                competitor_index[site] = []
                site_errors[site] = f"Category unavailable: HTTP {getattr(exc.response, 'status_code', 'request error')}"
            except requests.RequestException as exc:
                print(f"{site} Acer category request failed: {exc}. Skipping this retailer for this run.")
                competitor_index[site] = []
                site_errors[site] = f"Category request failed: {str(exc)[:120]}"

        for number, product in enumerate(products, 1):
            print(f"[{number}/{len(products)}] {product['name']} | SKU {product.get('sku') or 'not listed'}")
            for site in ("Ryans", "Star Tech", "Techland"):
                url, method = find_verified_match(session, site, product, competitor_index)
                product["urls"][site] = url
                product["match_methods"][site] = method
                if site in site_errors:
                    product.setdefault("site_errors", {})[site] = site_errors[site]
                print(f"  {site}: {method}")

        overrides = load_overrides(overrides_file or OVERRIDES_FILE)
        if overrides:
            apply_manual_overrides(products, competitor_index, overrides)

    if write_output:
        with open(output_file, "w", encoding="utf-8") as file:
            json.dump(products, file, ensure_ascii=False, indent=2)
        print("Saved Acer-only catalogue:", len(products), "->", output_file)
        if cache is not None:
            save_cache(cache_path, cache)
            print(f"Saved identity cache: {len(cache)} entries -> {cache_path}")
    else:
        print("Dry run: catalogue built in memory, products file not written.")
    return products


if __name__ == "__main__":
    build_catalog()
