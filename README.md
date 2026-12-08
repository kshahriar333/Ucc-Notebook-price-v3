# UCC Acer Laptop Price Monitor (v3)

This monitor is intentionally limited to **Acer laptops only**. It discovers
Acer laptops at UCC, finds the same models at Ryans, Star Tech and Techland,
verifies the manufacturer part number on every page, and sends a Telegram
alert when a verified price changes, a page repeatedly fails, or a page
recovers. Prices are never guessed: conflicting or unverifiable SKUs are
reported as such and excluded from comparison.

## Product sources

- UCC source category: https://www.ucc.com.bd/laptops
  - Only product detail pages identified as Acer are kept; non-Acer
    products (including Z590/Z690 motherboard pages) are excluded.
- Ryans Acer category: https://www.ryans.com/category/all-laptop-acer
- Star Tech Acer category: https://www.startech.com.bd/acer-laptop
- Techland Acer category: https://www.techlandbd.com/shop-laptop-computer/brand-laptops/shop-acer-laptop

Competitor products are discovered only from these three Acer category
pages. The monitor does not search the retailers' general catalogues.

## Matching and alerts

1. Read the UCC Acer product title, SKU/MPN/Part Number and current price.
2. Build an index of Acer product pages from each retailer category.
   Page title/SKU/specs are cached in `catalog_cache.json` for 7 days
   (`CATALOG_CACHE_TTL_DAYS=0` disables); prices are always fetched fresh.
3. Match by exact normalized SKU / Part Number first. If a SKU is missing
   on either side, use a strict Acer specification fallback
   (series/model, processor, RAM capacity/type, storage capacity/type).
   If both sides show different SKUs, the match is rejected.
   Part numbers are extracted by label priority — `Part No:`/`MPN:` beat a
   retailer's own internal `SKU:` code (Star Tech shows its numeric
   internal code first and the real Acer MPN in the spec table).
4. Specs are taken from the product title first, then the spec table
   (earliest in the page), so related-product sections can't pollute a match.
5. Save previous verified prices in `state.json`; append every check to
   `price_history.jsonl` (one JSON event per product/site/run).
6. Send Telegram alerts when a verified price changes, a monitored page
   repeatedly fails, or a page recovers.

### Manual match overrides

Automatic matching rejects a page when both sides show real but different
part numbers. Occasionally that is the *same variant* sold under a different
retailer/region part number (e.g. UCC `UN.34YSI.024` vs Techland
`UN.34YSI.01B`, with identical CPU/RAM/storage/OS/colour). For those cases
only, a human can confirm the match in `overrides.json`, keyed by product id:

```json
{ "UN34YSI024": { "Techland": "https://www.techlandbd.com/acer-aspire-3-a325-53-i5-laptop" } }
```

An override takes effect only if the URL is found in that retailer's Acer
category index **and** every extracted spec still matches (part numbers
ignored). It is recorded as `MANUAL_SPEC_MATCH` and re-verified against the
live page on every run — if the retailer's specs drift, its price is
discarded again. Never use an override for a merely similar model.

The first successful run sends one Telegram baseline summary even if an
older `state.json` already exists (tracked via `_meta.baseline_sent`).
Unmatched products are reported as not found/unverified.

## WhatsApp alerts (free, optional)

Alerts can also be sent to your own WhatsApp number for free via the
[CallMeBot](https://www.callmebot.com/blog/free-api-whatsapp-messages/) API
(`whatsapp_sender.py`). One-time setup:

1. Note the **current** bot number shown on that page (it changes; if slots
   are full, check back later).
2. Save it as a contact and WhatsApp it: `I allow callmebot to send me messages`
3. The bot replies with your API key. Test it in a browser:
   `https://api.callmebot.com/whatsapp.php?phone=8801XXXXXXXXX&text=Test&apikey=YOUR_KEY`
4. Put `WHATSAPP_PHONE` (international format) and `CALLMEBOT_APIKEY` in the
   environment / GitHub Secrets. Never commit the key.

Telegram and WhatsApp can be used together or either alone
(`WHATSAPP_ENABLED=0` disables WhatsApp). CallMeBot is best-effort: if
Telegram is configured, a WhatsApp failure is logged as a warning and does
not block saving state; if WhatsApp is the only channel, its failure blocks
saving exactly like Telegram does. Bot messages are chunked under WhatsApp's
4096-character limit.

## Configuration

Real environment variables only — a `.env` *file* is not read. See
`.env.example`. GitHub Actions reads repository secrets with the same names.

| Variable | Default | Meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | — | Telegram channel (with WhatsApp below, at least one channel required) |
| `WHATSAPP_PHONE`, `CALLMEBOT_APIKEY` | — | Free WhatsApp channel via CallMeBot (see above) |
| `WHATSAPP_ENABLED` | on when configured | `0` disables WhatsApp |
| `FORCE_REPORT` | off | `1` = full report this run |
| `PRICE_ALERT_MIN_PCT` | `0` (any change) | Only alert moves ≥ this % (stored price still updates, so slow drift alerts once a single move crosses the threshold) |
| `USE_EXISTING_PRODUCTS` | off | `1` / `--use-existing-products` = skip discovery, monitor saved `products.json` |
| `REPORT_FILE` | off | `--report prices.csv` or env = CSV snapshot each run |
| `PRODUCTS_FILE`, `STATE_FILE`, `PRICE_HISTORY_FILE` | repo paths | Override data files |
| `CATALOG_CACHE_TTL_DAYS`, `CATALOG_CACHE_FILE` | `7`, `catalog_cache.json` | Identity-cache tuning |

## Schedule and setup (GitHub Actions)

GitHub Actions runs every 6 hours, after pushes to `main`, and manually
(`workflow_dispatch`, with an optional full report). Required secrets:
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Enable **Settings → Actions →
General → Workflow permissions → Read and write permissions** so the bot can
commit `products.json`, `state.json` and `price_history.jsonl` back.
The identity cache is persisted between runs with `actions/cache`.

## Run locally / on Android Termux

Run from the repository root (data-file paths are relative to it):

```bash
pkg install python git -y        # Termux; skip on desktop
git clone https://github.com/kshahriar333/Ucc-Notebook-price-v3.git
cd Ucc-Notebook-price-v3
python -m venv .venv && source .venv/bin/activate   # optional but recommended
pip install -r requirements.txt

# Offline regression tests (no network, no file writes)
python tests/test_monitor.py
python tests/test_catalog.py
python tests/test_spec_matcher.py
python tests/test_features.py

# Live dry run: fetches real pages, prints would-be alerts, writes NOTHING
python monitor.py --dry-run

# Fast re-check without rediscovery:
python monitor.py --dry-run --use-existing-products

# Real run (Termux):
export TELEGRAM_BOT_TOKEN="..." TELEGRAM_CHAT_ID="..."
python monitor.py --report prices.csv
```

On Termux keep the app in the foreground (or disable battery optimization /
`termux-wake-lock`) during long scans — Android may kill background work.
For unattended scheduling, GitHub Actions (above) is the recommended home;
Termux is best for manual checks and debugging.

## Coverage notes

A product without a visible UCC SKU, a retailer listing without the same
SKU, a blocked retailer page, or a changed site layout remains unverified.
Check the Actions logs for exact counts. Retailer structures and anti-bot
protections change over time; if a retailer suddenly matches nothing,
inspect one of its product pages first — the usual cause is a part-number
label change (`SKU:` vs `MPN:` vs `Part No:`) or specs moving sections.
