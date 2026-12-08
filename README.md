# Pan-India Used Car Crawler & Incremental ETL

Single-mode parallel crawler and stateful ETL pipeline covering **14 Indian used-car dealers and platforms** across Gujarat, Maharashtra, Delhi NCR, Punjab, Karnataka, Kerala, and pan-India hubs, with each dealer isolated in its own module under `crawlers/` for straightforward debugging.

## Dealer Modules (`crawlers/`)

| Module Key | Dealer | Region | Scraping Pattern |
|---|---|---|---|
| `kamdhenucars` | Kamdhenu Cars | Ahmedabad, Gujarat | Laravel SSR + `X-CSRF-TOKEN` + keyset `last_id` AJAX (`used` + `premium`) |
| `navinmotors` | Navin Motors | Ahmedabad, Gujarat | CarTrade Exchange portal (`global_token` rotating `POST /buy-used-cars`, classic theme) |
| `bestmotors` | Best Motors | Ahmedabad, Gujarat | CarTrade Exchange portal (`global_token` rotating `POST /buy-used-cars`, classic theme) |
| `rkmotors` | R K Motors | Mumbai, Maharashtra | CarTrade Exchange portal (`global_token` rotating `POST /buy-used-cars`, classic theme) |
| `carmax` | CarMax Surat | Surat, Gujarat | CarTrade Exchange portal (`global_token` rotating `POST /buy-used-cars`, Bootstrap v3 theme) |
| `jollymotors` | Jolly Motors | Ahmedabad, Gujarat | SocialEngine `Sesproduct` + widget `POST` (`Crawl-delay: 10` respected) |
| `carstreet` | CarStreet India | New Delhi, Delhi NCR | `POST /allstock.php` HTML batches + `/car/<slug>_<id>.htm` |
| `autobest` | Autobest Emperio | New Delhi, Delhi NCR | SSR `/pre-owned-cars?page={n}` + tabbed detail specs |
| `luxuryride` | Luxury Ride | North India | WordPress TF-Car-Listing `/lrbuycar/page/{n}/` + `/listing/<slug>/` |
| `autolounge` | Autolounge India | Ludhiana, Punjab | WordPress `/inventory/page/{n}/` + `/cars/<slug>/` |
| `luxurymotorz` | Luxury Motorz | Bengaluru, Karnataka | SSR `.listing-item` cards + `/car-description/<id>/<slug>` |
| `luxemoto` | Luxe Moto | Kochi, Kerala | Framer SSR `/luxe-garage` + `/luxe-mini-garage` |
| `bigboytoyz` | Big Boy Toyz | Pan-India | JSON REST API `api.v2.bigboytoyz.com/api/products` |
| `spinny` | Spinny | Pan-India (15 Hubs) | JSON REST API `api.spinny.com/v3/api/listing/v3/` (full specs inline) |

## Single-Mode Parallel ETL (`etl.py`)

Running `python3 etl.py` executes one unified workflow:

1. **Parallel Dealer Extraction**: Runs all dealer modules concurrently (`ThreadPoolExecutor`).
2. **Parallel Detail Enrichment**: Fetches full detail pages concurrently (`enrich_many`) for every new, reactivated, card-changed, or undetailed listing.
3. **Incremental Reconciliation (`data/inventory.db`)**:
   - **Insert** new `(source, listing_id)` records and seed `price_history` + `etl_changelog`.
   - **Update** records whose `card_hash` or `full_hash` changed, recording field-level `{old, new}` diffs in `etl_changelog` and price updates in `price_history`.
   - **Remove** active DB rows missing from a completed dealer extract (`is_active = 0`, `etl_state = 'removed'`, `removed_at = <utc>`).
   - **Reactivate** previously removed listings if they reappear.
   - **Per-Module Failure Isolation**: Every dealer run is logged in `site_runs` (with `module_name`, `phase`, `duration_ms`, `error_type`, `error_message`, `traceback`) and `data/etl_report.json`. A failed dealer never deletes its previously active rows or blocks other dealers.
4. **Exports**: Writes current active listings to `data/listings.json` and run diagnostics/diffs to `data/etl_report.json`.

## Usage & Module Debugging

```bash
pip install -r requirements.txt

# Run automated parser, parallel ETL, and failure-isolation tests
python3 -m unittest test_etl.py -v

# Run full parallel ETL sync across all 14 dealers
python3 etl.py

# Debug a single dealer module standalone (fetches cards + 3 sample detail pages)
python3 -m crawlers.bestmotors --limit 3

# Run ETL for specific dealer modules only
python3 etl.py --sites bestmotors rkmotors carmax
```
