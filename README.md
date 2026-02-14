# Property Scraper (uv)

This project uses [`uv`](https://docs.astral.sh/uv/) for dependency and environment management.

## 1) Install dependencies

```powershell
uv sync
```

## 2) Run the scraper

```powershell
uv run property-scraper --postcodes "SW1A 1AA,EC1A 1BB" --terms "garden,garage,annexe" --min-score 82 --output matches.csv
```

You can also pass files:

```powershell
uv run property-scraper --postcodes-file postcodes.txt --terms-file terms.txt
```

`postcodes.txt` should contain one postcode per line.
`terms.txt` should contain one search term per line.

## Notes

- This is a starter implementation and Rightmove markup may change.
- Scraping can be blocked or rate-limited; tune `--delay-seconds` and keep request volume low.
- Output is written to CSV with best fuzzy term and score per listing.
