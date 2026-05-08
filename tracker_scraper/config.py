"""Central configuration for the tracker scraper workflow."""

SHEET_ID = "1zqqdIds1iwnx4lh29iF1IlraeuqfGhxH9qLNlWOnryo"
SHEET_NAME = "⭐ Best Of" # often ✨ Special or ⭐ Best Of

ARTIST_NAME = "Lil Uzi Vert"
GENRE = "Hip-Hop"
BASE_FOLDER = "songs"
NEW_FOLDER = "_new"

# When enabled, MP3 files are re-encoded to 44.1 kHz only if they are not already at that sample rate.
# Lossy AAC M4A files are also converted to 44.1 kHz MP3s; ALAC M4A files are left unchanged.
NORMALIZE_MP3_SAMPLE_RATE = True

# Number of concurrent downloads to use when running in parallel mode.
DOWNLOAD_WORKERS = 4

# Set to None for all eras, a single era name for one album, or a list/tuple/set for multiple eras.
SELECTED_ERAS = None

INVALID_LINK_PLACEHOLDERS = {"LINK NEEDED", "TBD", "N/A"}

ALLOWED_PORTIONS = ["Cut", "OG File", "Full", "Self-Bounce", "Partial"] # Also "Available Length" in some sheets. Adjust as needed.
# tmp ["OG File", "Full", "Self-Bounce", "Partial"]

ALLOWED_QUALITIES = ["CD Quality", "High Quality", "Lossless"]

# Use either a zero-based index (including -1) or an exact header name.
COLUMN_SELECTORS = {
    "era": 0,
    "name": 1,
    "portion": 7, # Portion or Available Length in some sheets
    "quality": 8,
    "links": -1,
}
