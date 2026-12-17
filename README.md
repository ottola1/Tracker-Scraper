# Tracker Scraper

Downloads songs from a Google Sheets tracker, normalizes file names, converts WAV files to FLAC when needed, and writes basic metadata tags into the saved audio files.

## What it does

The current workflow is:

1. Load the tracker sheet from Google Sheets as CSV.
2. Resolve the configured columns for era, name, portion, quality, and links.
3. Filter rows by allowed portions, allowed qualities, placeholder links, and optional era selection.
4. Download direct audio URLs or resolve supported Imgur page links.
5. Skip unsupported page links and files that already exist on disk.
6. Convert WAV files to FLAC when needed and normalize MP3/M4A audio when enabled.
7. Tag the output with title, artist, album, and genre metadata.

Files are saved under `songs/<artist>/_new/<era>/` by default.

## Album covers

Set `USE_COVERS` in `tracker_scraper/config.py` or override it for one run
with `python Tracker_Scraper.py --covers` or `python Tracker_Scraper.py --no-covers`.
Streamlit has a **Use local album covers** checkbox.

Put JPEG, PNG or WebP images in the project's [covers](covers/) folder,
one subfolder per artist. For example, `covers/che_covers/sayso_says.png`
matches Che's “Sayso Says” era. `covers/carti_covers/whole_lotta_red_v2.jpg`
matches Playboi Carti's “Whole Lotta Red [V2]”.

Use the full era name, including any version number. Matching normalizes
case, accents, spaces and punctuation, so `alive.jpg` matches “Alivë”.
Missing or ambiguous matches are skipped.
Only new downloads are tagged. Personal images stay local and Git ignores them.

## Setup

Install the Python dependencies:

```bash
pip install -r requirements.txt
```

Install `ffmpeg` separately and make sure it is available on your PATH.
The CLI and Streamlit run FFmpeg directly so decoded audio stays out of
Python memory. The standalone notebook still uses `pydub`.

## Run

Run the scraper with:

```bash
python Tracker_Scraper.py
```

Run the Streamlit UI with:

```bash
streamlit run streamlit_app.py
```

The CLI prints a short error message and exits cleanly if the sheet name or column selectors are wrong.

The Streamlit UI supports the same core workflow as the CLI script:

1. Configure sheet source, output metadata, filtering values, and column selectors.
2. Preview rows that match your current filters before starting a run.
3. Start downloading with progress updates and a live log panel.
4. Stop an active run cooperatively between files.
5. Retry only the links that failed in the last run.
6. Skip unsupported, placeholder, and already-downloaded rows.
7. Save the current UI settings to `streamlit_profile.json` so the next launch restores them.

The unsupported page host list is editable from the UI, so you can add or remove hosts without changing code.

## Configuration

All editable settings live in [tracker_scraper/config.py](tracker_scraper/config.py).

- `SHEET_ID` and `SHEET_NAME` control the Google Sheet source.
- `ARTIST_NAME`, `GENRE`, and `BASE_FOLDER` control the output folder and tags.
- `SELECTED_ERAS` limits downloads to one era, multiple eras, or all eras.
- `ALLOWED_PORTIONS` and `ALLOWED_QUALITIES` control which rows are kept.
- `INVALID_LINK_PLACEHOLDERS` skips rows where the sheet still contains placeholder text.
- `NORMALIZE_MP3_SAMPLE_RATE` enables 44.1 kHz normalization for MP3s and lossy M4A files.
- `DOWNLOAD_WORKERS` controls bounded parallel downloads in the shared engine.
- `COLUMN_SELECTORS` maps required fields to either a zero-based column index or an exact header name.

`COLUMN_SELECTORS` accepts either:

- A zero-based column index, including negative indexes like `-1`
- An exact column header name, such as `Era` or `Links`

`SELECTED_ERAS` accepts:

- `None` to download every era
- A single string like `"ILCK"`
- A list, tuple, or set of era names like `['ILCK', 'NS+']`

`SHEET_NAME` is often something like `✨Special` or `⭐ Best Of`, depending on the tracker tab name.

## Output

Each matched row is saved into a folder structure like:

```text
songs/
  Lil Uzi Vert/
    _new/
      Eternal Atake [V1]/
        song-name.flac
```

The CLI and Streamlit check both this folder and the older `songs/<artist>/<era>/`
layout. A matching audio filename stem (for example, `song-name.wav` and
`song-name.flac`) counts as a name conflict. The scraper keeps the existing
file, logs the conflict and counts the row as skipped. Check the log if two
different tracks share a name.

Parallel workers and separate app processes coordinate through the era's
`.locks` directory. Downloads, conversions and tagging run in private
`.part-*` folders before the final file appears. If conversion fails, the
original format is kept. Interrupted transfers are cleaned up on error.
A forced shutdown can leave a staging folder, which later runs ignore.

## Results and retries

**Saved** means all required processing succeeded. **Partial** means the
audio is on disk but conversion, normalization or tagging failed. The log
shows the file, step and error. **Failed** means the scraper could not save
the transfer. Existing files, unsupported hosts and empty links are counted
separately. Placeholder rows are excluded before the run.

Use **Retry Partial and Failed** in Streamlit or answer `y` at the CLI retry
prompt. A retry uses the original artist, folder, tags and audio settings.
For partial files it verifies the file contents, resumes at the failed step
and finishes the remaining steps locally. A missing or changed file blocks
that retry. Failed transfers try the original links again.

Retry information stays in memory. Retry before starting a new download or
closing the session. A fresh run treats files already on disk as existing.
**Stop Current Run** lets active files finish and reports rows that never
started as **Untouched**. Start another run to pick those up.

## Notes

- Direct audio URLs are downloaded as-is when possible.
- Supported Imgur page links are scraped for the underlying audio file.
- Unsupported page links, such as Discord invite pages, are skipped.
- If no rows match the filters, the script exits after printing a short message.
- If the sheet loads but the configured columns do not resolve, the script prints a concise configuration error and exits.
