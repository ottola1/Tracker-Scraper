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

    for i, row in filtered.iterrows():
        index = i + 1
        era = sanitize_folder_name(str(row[era_col]))
        link = fix_link(str(row[links_col]).strip())
        raw_title = str(row[name_col])
        clean_title = clean_song_title(raw_title)

        if not link:
            continue

        target_dir = os.path.join(new_dir, era)
        legacy_dir = os.path.join(artist_dir, era)
        os.makedirs(target_dir, exist_ok=True)
        os.makedirs(legacy_dir, exist_ok=True)

        if is_imgur_page_link(link):
            title_hint = clean_filename(clean_title)
            existing_path = find_existing_audio_file_in_dirs([target_dir, legacy_dir], title_hint)
            if existing_path:
                print(f"[{index}/{total_files}] Already downloaded: {existing_path}")
                continue

            try:
                print(f"[{index}/{total_files}] Resolving Imgur page: {link}")
                save_path = download_imgur_page_music(
                    link,
                    target_dir=target_dir,
                    filename_hint=title_hint,
                )
                if not save_path:
                    print(f"[X] [{index}/{total_files}] Failed to resolve Imgur link: {link}\n")
                    continue

                save_path = convert_wav_to_flac(save_path)
                if NORMALIZE_MP3_SAMPLE_RATE:
                    save_path = normalize_mp3_sample_rate(save_path)
                print(f"Saved: {save_path}\n")
                apply_metadata(save_path, clean_title, ARTIST_NAME, era, GENRE)
            except Exception as e:
                print(f"[X] [{index}/{total_files}] Failed to download from {link}: {e}\n")

            continue

        if is_unsupported_page_link(link):
            print(f"[{index}/{total_files}] Skipping unsupported link: {link}")
            continue

        filename = clean_filename(get_filename_from_link(link))
        if not filename:
            print(f"[{index}/{total_files}] Skipping non-audio or unsupported link: {link}")
            continue

        existing_path = find_existing_audio_file_in_dirs([target_dir, legacy_dir], filename)
        if existing_path:
            print(f"[{index}/{total_files}] Already downloaded: {existing_path}")
            continue

        save_path = os.path.join(target_dir, filename)

        try:
            print(f"[{index}/{total_files}] Downloading {link}")
            download_stream_to_file(link, save_path)
            save_path = convert_wav_to_flac(save_path)
            if NORMALIZE_MP3_SAMPLE_RATE:
                save_path = normalize_mp3_sample_rate(save_path)
            print(f"Saved: {save_path}\n")
        except Exception as e:
            print(f"[X] [{index}/{total_files}] Failed to download from {link}: {e}\n")
            continue

        apply_metadata(save_path, clean_title, ARTIST_NAME, era, GENRE)


def main() -> None:
    """Run the full tracker scraping workflow."""
    filtered, columns = build_filtered_rows()
    if not confirm_downloads(filtered, columns):
        raise SystemExit
    process_downloads(filtered, columns)
    print("Script finished.")


if __name__ == "__main__":
    main()
