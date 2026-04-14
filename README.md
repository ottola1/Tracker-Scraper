# Tracker-Scraper
Used to scrape songs from selected columns in Google Sheets trackers.

## Configuration

All editable settings are in `Tracker_Scraper.py` at the top of the file.

- `SHEET_ID` and `SHEET_NAME`: target Google Sheet.
- `ARTIST_NAME`, `GENRE`, and `BASE_FOLDER`: metadata/output settings.
- `SELECTED_ERAS`: limit downloads to one era, multiple eras, or all eras.
- `ALLOWED_PORTIONS` and `ALLOWED_QUALITIES`: filter values.
- `COLUMN_SELECTORS`: mapping for each required field in the sheet.

`COLUMN_SELECTORS` values can be either:

- A zero-based column index (example: `0`, `7`, `-1`)
- An exact column header name (example: `"Era"`, `"Links"`)

This makes it easy to switch between different tracker sheets where column order or names vary.

`SELECTED_ERAS` accepts:

- `None` to download every era
- A single string like `"ILCK"`
- A list/tuple/set of era names like `["ILCK", "NS+"]` or `{ "ILCK", "NS+" }`
