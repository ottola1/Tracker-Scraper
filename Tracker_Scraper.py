import os
import re
import requests
import pandas as pd
from urllib.parse import quote_plus, unquote, urlparse
from mutagen import File
from pydub import AudioSegment  # for wav to flac conversion

# --- CONFIGURATION ---
SHEET_ID = "1ivoRJskby8zykhH_szifY4a1HIQCTnVh6c2WfIfMbkM"
SHEET_NAME = "💿 Unreleased"

ARTIST_NAME = "Playboi Carti"  # change this anytime
GENRE = "Hip-Hop"  # automatic genre for all songs
BASE_FOLDER = "songs"

# Set to None for all eras, a single era name for one album, or a list/tuple/set for multiple eras.
SELECTED_ERAS = "Whole Lotta Red [V1]"

INVALID_LINK_PLACEHOLDERS = {"LINK NEEDED", "TBD", "N/A"}

ALLOWED_PORTIONS = ["OG File", "Full"]
ALLOWED_QUALITIES = ["CD Quality", "High Quality", "Lossless", "Low Quality"]

# Use either a zero-based index (including -1) or an exact header name.
COLUMN_SELECTORS = {
    "era": 0,
    "name": 1,
    "portion": 7, # Portion or Available Length
    "quality": 8,
    "links": -1,
}

def fetch_sheet_data(sheet_id, sheet_name):
    encoded_sheet_name = quote_plus(sheet_name)
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={encoded_sheet_name}"
    return pd.read_csv(url)


def resolve_column_name(dataframe, selector, field_name):
    if isinstance(selector, int):
        if selector < 0:
            selector = len(dataframe.columns) + selector
        if selector < 0 or selector >= len(dataframe.columns):
            raise ValueError(
                f"Column index for '{field_name}' is out of range: {selector}. "
                f"Available columns: {len(dataframe.columns)}"
            )
        return dataframe.columns[selector]

    if isinstance(selector, str):
        selector = selector.strip()
        if selector in dataframe.columns:
            return selector

        if selector.lstrip("-").isdigit():
            return resolve_column_name(dataframe, int(selector), field_name)

    raise ValueError(
        f"Invalid column selector for '{field_name}': {selector}. "
        "Use a column name or column index in Tracker_Scraper.py."
    )


def get_column_mapping(dataframe, column_selectors):
    return {
        "era": resolve_column_name(dataframe, column_selectors["era"], "era"),
        "name": resolve_column_name(dataframe, column_selectors["name"], "name"),
        "portion": resolve_column_name(dataframe, column_selectors["portion"], "portion"),
        "quality": resolve_column_name(dataframe, column_selectors["quality"], "quality"),
        "links": resolve_column_name(dataframe, column_selectors["links"], "links"),
    }


def sanitize_name(name, max_len=200):
    if not isinstance(name, str):
        return "downloaded_file"
    name = unquote(name).strip()
    name = re.sub(r'[\\/*?:"<>|]', "_", name)
    return name[:max_len] or "downloaded_file"


def sanitize_folder_name(name):
    return sanitize_name(name, max_len=150)


def clean_filename(name):
    return sanitize_name(name, max_len=200)


def clean_song_title(raw_title):
    if not isinstance(raw_title, str):
        return "Unknown Title"

    title = raw_title.strip()
    title = re.sub(r'^[^\wA-Za-z0-9]+', '', title)
    title = title.rstrip('*').strip()
    title = re.sub(r'\(prod\.[^)]+\)', '', title, flags=re.IGNORECASE)

    cleaned_lines = []
    for line in title.splitlines():
        line = line.strip()
        if re.search(r'\((feat\.|with)\s', line, re.IGNORECASE):
            cleaned_lines.append(line)
            continue
        if re.fullmatch(r'\(.*\)', line):
            continue
        cleaned_lines.append(line)

    final_title = " ".join(cleaned_lines)
    final_title = re.sub(r'\s+', ' ', final_title).strip()
    return final_title


def apply_metadata(file_path, title, artist, album, genre):
    try:
        audio = File(file_path, easy=True)
        if audio is None:
            return

        audio["title"] = title
        audio["artist"] = artist
        audio["album"] = album
        audio["genre"] = genre
        audio.save()

        print("Metadata set:")
        print(f"   Title  : {title}")
        print(f"   Artist : {artist}")
        print(f"   Genre  : {genre}")
        print(f"   Album  : {album}\n")
    except Exception as e:
        print(f"[!] Metadata update failed: {e}\n")


def normalize_era_selection(selection):
    if selection is None:
        return None

    if isinstance(selection, str):
        items = [selection]
    else:
        try:
            items = list(selection)
        except TypeError:
            items = [selection]

    normalized = {str(item).strip().casefold() for item in items if str(item).strip()}
    return normalized or None


def format_era_selection(selection):
    if selection is None:
        return "all eras"

    if isinstance(selection, str):
        return selection.strip() or "all eras"

    try:
        items = [str(item).strip() for item in selection]
    except TypeError:
        return str(selection).strip() or "all eras"

    items = [item for item in items if item]
    return ", ".join(items) if items else "all eras"


def normalize_invalid_link_placeholders(placeholders):
    return {str(item).strip().casefold() for item in placeholders if str(item).strip()}


def is_placeholder_link(value, invalid_placeholders):
    if not isinstance(value, str):
        return False
    return value.strip().casefold() in invalid_placeholders

# --- FETCH SHEET DATA ---
df = fetch_sheet_data(SHEET_ID, SHEET_NAME)

# --- DISPLAY PREVIEW FOR REFERENCE ---
print("Sheet preview:")
print(df.head(5))
print("\nColumns:", list(df.columns))
print(f"\nTotal rows loaded: {len(df)}\n")

# --- RESOLVE COLUMNS FROM CONFIGURATION ---
columns = get_column_mapping(df, COLUMN_SELECTORS)
era_col = columns["era"]
portion_col = columns["portion"]
quality_col = columns["quality"]
links_col = columns["links"]
name_col = columns["name"]

# --- CLEAN AND FILTER DATA ---
df = df.dropna(subset=[era_col, links_col, portion_col, quality_col])

print(
    f"\nEra column: {era_col}\n"
    f"Portion column: {portion_col}\n"
    f"Quality column: {quality_col}\n"
    f"Links column: {links_col}\n"
    f"Name column: {name_col}"
)

filtered = df[
    df[portion_col].isin(ALLOWED_PORTIONS) &
    df[quality_col].isin(ALLOWED_QUALITIES)
]

filtered = filtered[
    (filtered[era_col].astype(str).str.strip() != '') &
    (filtered[links_col].astype(str).str.strip() != '')
].reset_index(drop=True)

invalid_link_placeholders = normalize_invalid_link_placeholders(INVALID_LINK_PLACEHOLDERS)
placeholder_rows = filtered[links_col].astype(str).apply(
    lambda link: is_placeholder_link(link, invalid_link_placeholders)
)
placeholder_count = int(placeholder_rows.sum())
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

# --- REPORT MATCH COUNT ---
total_files = len(filtered)
print(f"Found {total_files} matching songs to download.\n")

if total_files == 0:
    print("No matching songs found - check your column indexes or filters.")
    raise SystemExit

# --- FUNCTION TO FIX LINKS ---
def fix_link(link):
    if not isinstance(link, str):
        return None

    link = link.strip()
    parsed = urlparse(link)
    domain = parsed.netloc.lower()
    path = parsed.path.strip("/")

    # --- PILLOWS ---
    # Format in sheet: https://pillows.su/f/<id>
    if "pillows.su" in domain:
        parts = path.split("/")
        if len(parts) >= 2 and parts[0] == "f":
            song_id = parts[1]
            return f"https://api.pillows.su/api/download/{song_id}"
        return link  # fallback

    # --- FROSTE ---
    # https://music.froste.lol/song/<id>[/download]
    if "music.froste.lol" in domain:
        if link.endswith("/download"):
            return link
        elif link.endswith("/play"):
            return link[:-5] + "/download"
        else:
            if not link.endswith("/"):
                link += "/"
            return link + "download"

    # --- Unknown domain ---
    return link


def is_imgur_page_link(link):
    if not isinstance(link, str):
        return False
    parsed = urlparse(link.strip())
    domain = parsed.netloc.lower()
    if "imgur.gg" not in domain:
        return False
    # Direct file links should stay in the regular path.
    return re.search(r'\.(m4a|mp3|wav|ogg)(?:$|\?)', parsed.path, flags=re.IGNORECASE) is None


def _safe_filename(name):
    return sanitize_name(name, max_len=200)


def download_imgur_page_music(page_url, target_dir=".", filename_hint=None):
    domain = "temp.imgur.gg" if "temp.imgur.gg" in page_url else "imgur.gg"

    # Looks for direct i.imgur links OR signed Cloudflare R2 links in page HTML.
    patterns = [
        r'https://i\.(?:temp\.)?imgur\.gg/[^\s"\'<>]+?\.(?:m4a|mp3|wav|ogg)',
        r'https://[^\s"\'<>]+?cloudflarestorage\.com/[^\s"\'<>]+?X-Amz-Signature=[a-f0-9]+'
    ]

    os.makedirs(target_dir, exist_ok=True)

    with requests.Session() as session:
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0",
            "Referer": f"https://{domain}/"
        })

        try:
            res = session.get(page_url, timeout=(5, 30))
            res.raise_for_status()

            download_url = next((re.search(p, res.text).group(0) for p in patterns if re.search(p, res.text)), None)

            if not download_url:
                print(f"[-] No direct audio link found: {page_url}")
                return None

            with session.get(download_url, stream=True, timeout=(5, 60)) as r:
                r.raise_for_status()

                cd = r.headers.get("Content-Disposition", "")
                if "filename=" in cd:
                    name = re.findall(r'filename="?([^"]+)"?', cd)[0]
                else:
                    name = download_url.split("/")[-1].split("?")[0]

                filename = _safe_filename(name)

                # Keep scraped extension if hint has no extension.
                if filename_hint:
                    hint = _safe_filename(filename_hint)
                    hint_root, hint_ext = os.path.splitext(hint)
                    _, scraped_ext = os.path.splitext(filename)
                    filename = hint if hint_ext else f"{hint_root}{scraped_ext}"

                save_path = os.path.join(target_dir, filename)

                print(f"[+] Downloading from Imgur page: {filename}")
                with open(save_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)

                return save_path

        except Exception as e:
            print(f"[!] Error with {page_url}: {e}")
            return None


# --- CONVERSION FUNCTION FOR WAV TO FLAC---
def convert_wav_to_flac(file_path):
    """
    Converts a .wav file to .flac with maximum lossless compression (level 8).
    Returns the new file path.
    """
    if not file_path.lower().endswith('.wav'):
        return file_path

    print(f"Converting {os.path.basename(file_path)} to FLAC...")
    try:
        # Load the WAV file
        audio = AudioSegment.from_wav(file_path)
        
        # Define new path
        flac_path = os.path.splitext(file_path)[0] + ".flac"
        
        # Export as FLAC. 
        # compression_level 8 is the highest/slowest (best file size, same quality)
        audio.export(flac_path, format="flac", parameters=["-compression_level", "8"])
        
        # Remove the original WAV file to save space
        os.remove(file_path)
        print(f"Conversion complete: {os.path.basename(flac_path)}")
        return flac_path
    except Exception as e:
        print(f"[!] Conversion failed: {e}")
        return file_path


# --- DOWNLOAD LOOP ---
artist_folder = sanitize_folder_name(ARTIST_NAME) if ARTIST_NAME else "Unknown Artist"
artist_dir = os.path.join(BASE_FOLDER, artist_folder)
os.makedirs(artist_dir, exist_ok=True)

for i, row in filtered.iterrows():
    index = i + 1
    era = sanitize_folder_name(str(row[era_col]))
    link = fix_link(str(row[links_col]).strip())
    raw_title = str(row[name_col])
    clean_title = clean_song_title(raw_title)

    if not link:
        continue

    # --- Create path like "songs/ArtistName/EraName" ---
    target_dir = os.path.join(artist_dir, era)
    os.makedirs(target_dir, exist_ok=True)

    # Imgur page links require scraping for the actual signed/download URL first.
    if is_imgur_page_link(link):
        title_hint = clean_filename(clean_title)
        possible_existing = [
            os.path.join(target_dir, f"{title_hint}{ext}")
            for ext in [".flac", ".wav", ".mp3", ".m4a", ".ogg"]
        ]
        existing_path = next((p for p in possible_existing if os.path.exists(p)), None)
        if existing_path:
            print(f"[{index}/{total_files}] Already downloaded: {existing_path}")
            continue

        try:
            print(f"[{index}/{total_files}] Resolving Imgur page: {link}")
            save_path = download_imgur_page_music(link, target_dir=target_dir, filename_hint=title_hint)
            if not save_path:
                print(f"[X] [{index}/{total_files}] Failed to resolve Imgur link: {link}\n")
                continue

            save_path = convert_wav_to_flac(save_path)
            print(f"Saved: {save_path}\n")
            apply_metadata(save_path, clean_title, ARTIST_NAME, era, GENRE)
        except Exception as e:
            print(f"[X] [{index}/{total_files}] Failed to download from {link}: {e}\n")

        continue

    filename = None
    try:
        r_head = requests.head(link, allow_redirects=True, timeout=10)
        disp = r_head.headers.get("Content-Disposition", "")
        
        if "filename*=" in disp:
            filename = disp.split("filename*=")[-1].split("''")[-1]
            filename = unquote(filename)
        elif "filename=" in disp:
            filename = disp.split("filename=")[-1].strip('"\'')
        else:
            filename = os.path.basename(link.rstrip("/"))
    except Exception:
        filename = os.path.basename(link.rstrip("/"))
    
    filename = clean_filename(filename)
    # --- Save inside the new target directory ---
    save_path = os.path.join(target_dir, filename)

    flac_check = os.path.splitext(save_path)[0] + ".flac"
    if os.path.exists(save_path) or os.path.exists(flac_check):
        print(f"[{index}/{total_files}] Already downloaded: {save_path}")
        save_path = flac_check if os.path.exists(flac_check) else save_path
        continue

    try:
        print(f"[{index}/{total_files}] Downloading {link}")
        with requests.get(link, stream=True, timeout=(5, 30)) as r:
            r.raise_for_status()
            with open(save_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)

        # --- TRIGGER CONVERSION ---
        save_path = convert_wav_to_flac(save_path)
        print(f"Saved: {save_path}\n")

    except Exception as e:
        print(f"[X] [{index}/{total_files}] Failed to download from {link}: {e}\n")
        continue

    apply_metadata(save_path, clean_title, ARTIST_NAME, era, GENRE)

print("Script finished.")
