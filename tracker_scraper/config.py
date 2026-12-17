"""Central configuration for the tracker scraper workflow."""

SHEET_ID = "1FUzAZyTCgFTVxQ--qbCAS2bUk4dsAw6ASxwjURPHbyI"
SHEET_NAME = "Best Of" # often ✨ Special or ⭐ Best Of

ARTIST_NAME = "Yeat"
GENRE = "Hip-Hop"
BASE_FOLDER = "songs"
USE_COVERS = True  # Match era filenames in covers/<artist>_covers/
NEW_FOLDER = "_new"

# When enabled, MP3 files are re-encoded to 44.1 kHz only if they are not already at that sample rate.
# Lossy AAC M4A files are also converted to 44.1 kHz MP3s; ALAC M4A files are left unchanged.
NORMALIZE_MP3_SAMPLE_RATE = True

# Number of concurrent downloads to use when running in parallel mode.
DOWNLOAD_WORKERS = 4

# Set to None for all eras, a single era name for one album, or a list/tuple/set for multiple eras.
SELECTED_ERAS = None

INVALID_LINK_PLACEHOLDERS = {"LINK NEEDED", "TBD", "N/A"}

ALLOWED_PORTIONS = ["Cut", "OG File", "Full", "Self-Bounce", "Partial", "Tagged"] # Also "Available Length" in some sheets. Adjust as needed.
# tmp ["OG File", "Full", "Self-Bounce", "Partial"]

ALLOWED_QUALITIES = ["CD Quality", "High Quality", "Lossless"]

# Use either a zero-based index (including -1) or an exact header name.
COLUMN_SELECTORS = {
    "era": 0,
    "name": 1,
    "portion": 9, # Portion or Available Length in some sheets
    "quality": 10,
    "links": -1,
}
