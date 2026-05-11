import os

import pandas as pd

from tracker_scraper.config import (
    ALLOWED_PORTIONS,
    ALLOWED_QUALITIES,
    ARTIST_NAME,
    BASE_FOLDER,
    COLUMN_SELECTORS,
    GENRE,
    INVALID_LINK_PLACEHOLDERS,
    NORMALIZE_MP3_SAMPLE_RATE,
    DOWNLOAD_WORKERS,
    NEW_FOLDER,
    SELECTED_ERAS,
    SHEET_ID,
    SHEET_NAME,
)
from tracker_scraper.download import (
    download_imgur_page_music,
    download_stream_to_file,
    get_filename_from_link,
)
from tracker_scraper.links import (
    fix_link,
    is_imgur_page_link,
    is_placeholder_link,
    is_unsupported_page_link,
)
from tracker_scraper.media import apply_metadata, convert_wav_to_flac, normalize_mp3_sample_rate
from tracker_scraper.naming import (
    clean_filename,
    clean_song_title,
    find_existing_audio_file_in_dirs,
    sanitize_folder_name,
)
from tracker_scraper.sheet import (
    fetch_sheet_data,
    filter_rows,
    format_era_selection,
    get_column_mapping,
    normalize_era_selection,
    normalize_invalid_link_placeholders,
)
from tracker_scraper.engine import download_rows


def _truncate_label(value: str, max_length: int = 35) -> str:
    """Trim a label to a short, readable preview."""
    return value[:max_length]


def build_filtered_rows() -> tuple[pd.DataFrame, dict[str, str]]:
    """Load source sheet data and return filtered rows with resolved column mapping."""
    df = fetch_sheet_data(SHEET_ID, SHEET_NAME)

    #print("Sheet preview:")
    #print(df.head(5))
    #print("\nColumns:", list(df.columns))
    #print(f"\nTotal rows loaded: {len(df)}\n")

    columns = get_column_mapping(df, COLUMN_SELECTORS)
    era_col = columns["era"]
    portion_col = columns["portion"]
    quality_col = columns["quality"]
    links_col = columns["links"]
    name_col = columns["name"]

    #print(
    #    f"\nEra column: {era_col}\n"
    #    f"Portion column: {portion_col}\n"
    #    f"Quality column: {quality_col}\n"
    #    f"Links column: {links_col}\n"
    #    f"Name column: {name_col}"
    #)

    filtered = filter_rows(df, columns, ALLOWED_PORTIONS, ALLOWED_QUALITIES)

    if filtered.empty:
        print(f"Selected era filter: {format_era_selection(SELECTED_ERAS)}")
        return filtered, columns

    invalid_link_placeholders = normalize_invalid_link_placeholders(INVALID_LINK_PLACEHOLDERS)
    placeholder_rows = filtered[links_col].astype(str).map(
        lambda link: is_placeholder_link(link, invalid_link_placeholders)
    )
    placeholder_count = int(placeholder_rows.to_numpy(dtype=bool).sum())
    if placeholder_count:
        filtered = filtered[~placeholder_rows].reset_index(drop=True)
        print(
            "Skipping "
            f"{placeholder_count} rows with placeholder links: "
            f"{', '.join(sorted(INVALID_LINK_PLACEHOLDERS))}"
        )

    selected_eras = normalize_era_selection(SELECTED_ERAS)
    if selected_eras:
        filtered = filtered[
            filtered[era_col].astype(str).str.strip().str.casefold().isin(selected_eras)
        ].reset_index(drop=True)

    print(f"Selected era filter: {format_era_selection(SELECTED_ERAS)}")

    return filtered, columns


def confirm_downloads(filtered: pd.DataFrame, columns: dict[str, str]) -> bool:
    """Show a short preview and ask the user whether to continue."""
    total_files = len(filtered)
    print(f"Found {total_files} matching songs to download.")

    if total_files == 0:
        print("No matching songs found - check your column indexes or filters.")
        raise SystemExit

    print("Columns in use:")
    for field_name in ["era", "name", "portion", "quality", "links"]:
        column_name = columns[field_name]
        print(f"- {field_name}: {_truncate_label(column_name)}")

    while True:
        choice = input("Continue with download? [y/n]: ").strip().casefold()
        if choice == "y":
            return True
        if choice == "n":
            print("Download cancelled.")
            return False
        print("Please enter y or n.")


def process_downloads(filtered: pd.DataFrame, columns: dict[str, str]) -> None:
    """Download, convert, and tag each filtered song row."""
    era_col = columns["era"]
    links_col = columns["links"]
    name_col = columns["name"]

    total_files = len(filtered)

    artist_folder = sanitize_folder_name(ARTIST_NAME) if ARTIST_NAME else "Unknown Artist"
    artist_dir = os.path.join(BASE_FOLDER, artist_folder)
    new_dir = os.path.join(artist_dir, NEW_FOLDER)
    os.makedirs(new_dir, exist_ok=True)

    # Delegate the work to the shared engine so CLI and UI behave the same.
    # Create a minimal settings-like object for the engine to consume.
    class _Settings:
        artist_name = ARTIST_NAME
        genre = GENRE
        base_folder = BASE_FOLDER
        download_workers = DOWNLOAD_WORKERS
        normalize_mp3_sample_rate = NORMALIZE_MP3_SAMPLE_RATE

    settings = _Settings()
    result = download_rows(filtered, columns, settings=settings, job=None)
    print(
        f"Saved: {result.get('saved', 0)} | Skipped: {result.get('skipped', 0)} | Failed: {result.get('failed', 0)}"
    )


def main() -> None:
    """Run the full tracker scraping workflow."""
    try:
        filtered, columns = build_filtered_rows()
        if not confirm_downloads(filtered, columns):
            raise SystemExit
        process_downloads(filtered, columns)
        print("Script finished.")
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Error: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
