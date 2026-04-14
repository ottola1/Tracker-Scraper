"""Central configuration for the tracker scraper workflow."""

SHEET_ID = "1ivoRJskby8zykhH_szifY4a1HIQCTnVh6c2WfIfMbkM"
SHEET_NAME = "⭐ Best Of"

ARTIST_NAME = "Playboi Carti"
GENRE = "Hip-Hop"
BASE_FOLDER = "songs"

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
