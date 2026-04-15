# Tracker Scraper

Downloads songs from a Google Sheets tracker, normalizes file names, converts WAV files to FLAC, and writes basic metadata tags into the saved audio files.

## What it does

The current workflow is:

1. Load the tracker sheet from Google Sheets as CSV.
2. Resolve the configured columns for era, title, portion, quality, and links.
3. Filter rows by allowed portions, allowed qualities, placeholder links, and optional era selection.
4. Download direct audio URLs or resolve supported Imgur page links.
5. Convert WAV files to FLAC when needed.
6. Tag the output with title, artist, album, and genre metadata.

Files are saved under `songs/<artist>/<era>/` by default.

## Setup

Install the Python dependencies:

```bash
pip install -r requirements.txt
```

The script also depends on `ffmpeg` through `pydub` for audio conversion. Install it separately and make sure it is available on your PATH.

## Run

Run the scraper with:

```bash
python Tracker_Scraper.py
```

Run the Streamlit UI with:

```bash
streamlit run streamlit_app.py
```

The UI supports the same core workflow as the CLI script:

1. Configure sheet source, output metadata, filtering values, and column selectors.
2. Preview rows that match your current filters.
3. Start downloading with progress updates and a live log panel.
4. Stop an active run cooperatively between files.
5. Retry only the links that failed in the last run.
6. Apply WAV to FLAC conversion and metadata tagging during download.
7. Skip unsupported, placeholder, and already-downloaded rows.

The app also saves your UI settings to `streamlit_profile.json` in the project folder so the next launch restores the same values.

The unsupported page host list is editable from the UI, so you can add or remove hosts without changing code.

## Configuration

All editable settings live in [tracker_scraper/config.py](tracker_scraper/config.py).

- `SHEET_ID` and `SHEET_NAME` control the Google Sheet source.
- `ARTIST_NAME`, `GENRE`, and `BASE_FOLDER` control the output folder and tags.
- `SELECTED_ERAS` limits downloads to one era, multiple eras, or all eras.
- `ALLOWED_PORTIONS` and `ALLOWED_QUALITIES` control which rows are kept.
- `INVALID_LINK_PLACEHOLDERS` skips rows where the sheet still contains placeholder text.
- `COLUMN_SELECTORS` maps required fields to either a zero-based column index or an exact header name.

`COLUMN_SELECTORS` accepts either:

- A zero-based column index, including negative indexes like `-1`
- An exact column header name, such as `Era` or `Links`

`SELECTED_ERAS` accepts:

- `None` to download every era
- A single string like `"ILCK"`
- A list, tuple, or set of era names like `['ILCK', 'NS+']`

## Output

Each matched row is saved into a folder structure like:

```text
songs/
  Playboi Carti/
    Die Lit/
      song-name.flac
```

Existing downloads are skipped when the script finds a matching filename already on disk.

## Notes

- Direct audio URLs are downloaded as-is when possible.
- Supported Imgur page links are scraped for the underlying audio file.
- Unsupported page links, such as Discord invite pages, are skipped.
- If no rows match the filters, the script exits after printing a short message.
