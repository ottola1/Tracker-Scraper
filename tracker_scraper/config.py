"""Central configuration for the tracker scraper workflow."""

SHEET_ID = "1J16EyxHqZD4m0VZ6g6SoY_1GC21TU7P2kk9FeteSKvE"
SHEET_NAME = "✨ Special"

ARTIST_NAME = "Destroy Lonely"
GENRE = "Hip-Hop"
BASE_FOLDER = "songs"

# When enabled, MP3 files are re-encoded to 44.1 kHz only if they are not already at that sample rate.
NORMALIZE_MP3_SAMPLE_RATE = True

# Set to None for all eras, a single era name for one album, or a list/tuple/set for multiple eras.
SELECTED_ERAS = None

INVALID_LINK_PLACEHOLDERS = {"LINK NEEDED", "TBD", "N/A"}

ALLOWED_PORTIONS = ["OG File", "Full", "Self-Bounce", "Partial"] # Also "Available Length" in some sheets. Adjust as needed.
ALLOWED_QUALITIES = ["CD Quality", "High Quality", "Lossless", "Low Quality"]

# Use either a zero-based index (including -1) or an exact header name.
COLUMN_SELECTORS = {
    "era": 0,
    "name": 1,
    "portion": 7, # Portion or Available Length in some sheets
    "quality": 8,
    "links": -1,
}
