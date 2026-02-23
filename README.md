# Property Scraper (PostgreSQL Star Schema)

This project collects Rightmove listings and stores them in PostgreSQL using a star schema.

## Postcode CSV Directory

Put all postcode CSVs in:

`data/postcodes/`

Each CSV must contain a `Postcode` column (or provide a different column name via CLI).

Group names are derived from CSV filenames.
Example:
- `data/postcodes/london_postcodes.csv` -> group `London`
- `data/postcodes/south_east_postcodes.csv` -> group `South East`

Suffix `_postcodes` is stripped, separators are converted to spaces, and names are title-cased.

## Star Schema

All tables are in schema `properties`:
- `properties.outward_codes`
- `properties.postcodes`
- `properties.postcode_groups`
- `properties.postcode_group_members`
- `properties.properties`

`properties.properties` links to:
- `properties.outward_codes` via `outward_code_id`
- `properties.postcode_groups` via `postcode_group_id` (nullable)

## Setup

```bash
uv sync
docker compose up -d
uv run alembic upgrade head
```

## Just Recipes

This repo includes a `justfile` with common workflows:
- `just db-reset`
- `just seed-db`
- `just fetch-postcode "SE27"`
- `just fetch-region "South East"`
- `just fetch-england`

Log-capture variants (write output to files under `logs/` by default):
- `just db-reset-log`
- `just seed-db-log`
- `just fetch-postcode-log "SE27"`
- `just fetch-region-log "South East"`
- `just fetch-england-log`
- `just db-logs-file`

`just` fetch recipes use automatic worker detection by default (from `os.cpu_count()`, capped in the app).  
You can still override workers by passing the numeric positional worker argument in the recipe call.

## Seed Postcode Dimensions

Load all CSV files from the postcode directory:

```bash
uv run property-scraper seed-postcodes
```

Optional overrides:

```bash
uv run property-scraper seed-postcodes --csv-dir data/postcodes --postcode-column Postcode
```

## Scrape Properties (No Filtering)

By explicit postcode(s):

```bash
uv run property-scraper scrape --postcode "SE27,BH21 6AS"
```

By postcode group(s):

```bash
uv run property-scraper scrape --postcode-group "London"
```

You can combine both:

```bash
uv run property-scraper scrape --postcode "SE27" --postcode-group "South East"
```

Useful options:
- `--workers 8`
- `--delay-seconds 0.2`
- `--max-pages-per-postcode 0` (`0` means all pages)
- `--batch-size 200`

## Notes

- CSV values are stored as full postcode strings in `properties.postcodes`.
- Rightmove search is executed by outward code derived at runtime.
- All discovered properties are stored/upserted (no search-term/exclusion filtering).
- If listing pages expose coordinates, latitude/longitude are stored in `properties.properties`.
