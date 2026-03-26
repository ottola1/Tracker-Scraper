import os
import re
import requests
import pandas as pd
from urllib.parse import quote_plus, unquote
from mutagen import File
from pydub import AudioSegment  # for wav to flac conversion

# --- CONFIGURATION ---
SHEET_ID = "1J16EyxHqZD4m0VZ6g6SoY_1GC21TU7P2kk9FeteSKvE"
SHEET_NAME = "✨ Special"

ARTIST_NAME = "Destroy Lonely"  # ← change this anytime
GENRE = "Hip-Hop"      # ← automatic genre for all songs
BASE_FOLDER = "songs"


# Path to where ffmpeg.exe is located
AudioSegment.converter = r"C:\Users\Otto\Documents\.yt-dlp_and_ffmpeg\ffmpeg.exe"
AudioSegment.ffprobe = r"C:\Users\Otto\Documents\.yt-dlp_and_ffmpeg\ffprobe.exe"

# --- FETCH SHEET DATA ---
encoded_sheet_name = quote_plus(SHEET_NAME)
url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&sheet={encoded_sheet_name}"
df = pd.read_csv(url)

# --- DISPLAY PREVIEW FOR REFERENCE ---
print("📋 Sheet preview:")
print(df.head(5))
print("\nColumns:", list(df.columns))
print(f"\nTotal rows loaded: {len(df)}\n")

# --- SELECT COLUMNS BY INDEX (zero-based) ---
# For example: col 1 = index 0, col 8 = index 7, col 9 = index 8
# Adjust these numbers if your columns shift around.
era_col = df.columns[0]   # column 1
portion_col = df.columns[7]
quality_col = df.columns[8]
links_col = df.columns[-1]   # last column (for Links)
name_col = df.columns[1]   # column 2 (Name)

# --- CLEAN AND FILTER DATA ---
df = df.dropna(subset=[era_col, links_col, portion_col, quality_col])

allowed_portions = ['OG File', 'Full']
allowed_qualities = ['CD Quality', 'High Quality', 'Lossless', 'Low Quality']

print(f"\n\n\n\n\nEra column: {era_col}, \nPortion column: {portion_col}, \nQuality column: {quality_col}, \nLinks column: {links_col}, \nName column: {name_col}")

filtered = df[
    df[portion_col].isin(allowed_portions) &
    df[quality_col].isin(allowed_qualities)
]

filtered = filtered[
    (df[era_col].astype(str).str.strip() != '') &
    (df[links_col].astype(str).str.strip() != '')
].reset_index(drop=True)

# --- REPORT MATCH COUNT ---
total_files = len(filtered)
print(f"🎵 Found {total_files} matching high-quality full songs to download.\n")

if total_files == 0:
    print("No matching songs found — check your column indexes or filters.")
    raise SystemExit

# --- FUNCTION TO FIX LINKS ---
from urllib.parse import urlparse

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


# --- SANITIZE FOLDER NAMES ---
def sanitize_folder_name(name):
    name = re.sub(r'[\\/*?:"<>|]', "_", name.strip())
    return name[:150]

# --- CLEAN FILE NAMES ---
def clean_filename(name):
    name = re.sub(r'[\\/*?:"<>|]', "_", name.strip())
    return name[:200]



def clean_song_title(raw_title):
    if not isinstance(raw_title, str):
        return "Unknown Title"

    title = raw_title.strip()

    # Remove leading emojis / symbols like ✨
    title = re.sub(r'^[^\wA-Za-z0-9]+', '', title)

    # Remove trailing *
    title = title.rstrip('*').strip()

    # Remove ALL (prod. ...)
    title = re.sub(r'\(prod\.[^)]+\)', '', title, flags=re.IGNORECASE)

    # Split into lines
    lines = title.splitlines()

    cleaned_lines = []
    for line in lines:
        line = line.strip()

        # Keep lines with (feat. ...) or (with ...)
        if re.search(r'\((feat\.|with)\s', line, re.IGNORECASE):
            cleaned_lines.append(line)
            continue

        # Remove full parenthesis lines that aren't feat/with
        if re.fullmatch(r'\(.*\)', line):
            continue

        cleaned_lines.append(line)

    final_title = " ".join(cleaned_lines)
    final_title = re.sub(r'\s+', ' ', final_title).strip()

    return final_title


# --- CONVERSION FUNCTION FOR WAV TO FLAC---
def convert_wav_to_flac(file_path):
    """
    Converts a .wav file to .flac with maximum lossless compression (level 8).
    Returns the new file path.
    """
    if not file_path.lower().endswith('.wav'):
        return file_path

    print(f"📦 Converting {os.path.basename(file_path)} to FLAC...")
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
        print(f"✨ Conversion complete: {os.path.basename(flac_path)}")
        return flac_path
    except Exception as e:
        print(f"⚠️ Conversion failed: {e}")
        return file_path


# --- DOWNLOAD LOOP ---
artist_folder = sanitize_folder_name(ARTIST_NAME) if ARTIST_NAME else "Unknown Artist"
artist_dir = os.path.join(BASE_FOLDER, artist_folder)
os.makedirs(artist_dir, exist_ok=True)

for i, row in filtered.iterrows():
    index = i + 1
    era = sanitize_folder_name(str(row[era_col]))
    link = fix_link(str(row[links_col]).strip())

    if not link:
        continue

    # --- Create path like "songs/ArtistName/EraName" ---
    target_dir = os.path.join(artist_dir, era)
    os.makedirs(target_dir, exist_ok=True)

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
        print(f"[{index}/{total_files}] ⏩ Already downloaded: {save_path}")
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
        print(f"✅ Saved: {save_path}\n")

    except Exception as e:
        print(f"❌ [{index}/{total_files}] Failed to download from {link}: {e}\n")
        continue


    try:
        raw_title = str(row[name_col])
        clean_title = clean_song_title(raw_title)

        audio = File(save_path, easy=True)
        if audio is not None:
            audio["title"] = clean_title
            audio["artist"] = ARTIST_NAME
            audio["album"] = era
            audio["genre"] = GENRE
            audio.save()

            print(f"🎵 Metadata set:")
            print(f"   Title  : {clean_title}")
            print(f"   Artist : {ARTIST_NAME}")
            print(f"   Genre  : {GENRE}")
            print(f"   Album  : {era}\n")

    except Exception as e:
        print(f"⚠️ Metadata update failed: {e}\n")
