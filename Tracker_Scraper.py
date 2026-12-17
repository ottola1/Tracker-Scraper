import argparse
from types import SimpleNamespace

import pandas as pd

from tracker_scraper.config import (
    ALLOWED_PORTIONS,
    ALLOWED_QUALITIES,
    ARTIST_NAME,
    BASE_FOLDER,
    COLUMN_SELECTORS,
    USE_COVERS,
    GENRE,
    INVALID_LINK_PLACEHOLDERS,
    NORMALIZE_MP3_SAMPLE_RATE,
    DOWNLOAD_WORKERS,
    SELECTED_ERAS,
    SHEET_ID,
    SHEET_NAME,
)
from tracker_scraper.sheet import format_era_selection, load_filtered_rows
from tracker_scraper.engine import download_rows, retry_rows


def build_filtered_rows() -> tuple[pd.DataFrame, dict[str, str]]:
    filtered, columns, stats = load_filtered_rows(
        SHEET_ID, SHEET_NAME, COLUMN_SELECTORS, ALLOWED_PORTIONS, ALLOWED_QUALITIES,
        INVALID_LINK_PLACEHOLDERS, SELECTED_ERAS,
    )
    if stats["placeholder_skipped"]:
        print(
            f"Skipping {stats['placeholder_skipped']} rows with placeholder links: "
            f"{', '.join(sorted(INVALID_LINK_PLACEHOLDERS))}"
        )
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
        print(f"- {field_name}: {column_name[:35]}")

    while True:
        choice = input("Continue with download? [y/n]: ").strip().casefold()
        if choice == "y":
            return True
        if choice == "n":
            print("Download cancelled.")
            return False
        print("Please enter y or n.")


def process_downloads(filtered: pd.DataFrame, columns: dict[str, str], covers: bool = USE_COVERS) -> None:
    """Download, convert, and tag each filtered song row."""
    settings = SimpleNamespace(
        use_covers=covers, artist_name=ARTIST_NAME, genre=GENRE, base_folder=BASE_FOLDER,
        download_workers=DOWNLOAD_WORKERS, normalize_mp3_sample_rate=NORMALIZE_MP3_SAMPLE_RATE,
    )
    result = download_rows(filtered, columns, settings)
    while result["retry_items"]:
        for item in result["retry_items"]:
            if item.status == "partial":
                print(f"Partial file: {item.path} ({item.error})")
        try:
            choice = input("Retry partial files locally and failed transfers online? [y/N] ")
        except EOFError:
            break
        if choice.strip().casefold() not in ("y", "yes"):
            break
        result = retry_rows(result)


def main() -> None:
    """Run the full tracker scraping workflow."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--covers", action=argparse.BooleanOptionalAction, default=USE_COVERS,
                        help="Embed matching era images from the artist's folder under covers/")
    args = parser.parse_args()
    try:
        filtered, columns = build_filtered_rows()
        print(f"Local album covers: {'on' if args.covers else 'off'}")
        if not confirm_downloads(filtered, columns):
            raise SystemExit
        process_downloads(filtered, columns, args.covers)
        print("Script finished.")
    except Exception as exc:
        print(f"Error: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
