"""Filename, folder, and title normalization utilities."""

import re
from typing import Any
from urllib.parse import unquote


def sanitize_name(name: Any, max_len: int = 200) -> str:
    """Sanitize a value into a filesystem-safe name with length limits."""
    if not isinstance(name, str):
        return "downloaded_file"
    name = unquote(name).strip()
    name = re.sub(r'[\\/*?:"<>|]', "_", name)
    return name[:max_len] or "downloaded_file"


def sanitize_folder_name(name: Any) -> str:
    """Sanitize a value for folder-name use."""
    return sanitize_name(name, max_len=150)


def clean_filename(name: Any) -> str:
    """Sanitize a value for filename use."""
    return sanitize_name(name, max_len=200)


def clean_song_title(raw_title: Any) -> str:
    """Normalize song titles while preserving meaningful feature annotations."""
    if not isinstance(raw_title, str):
        return "Unknown Title"

    title = raw_title.strip()
    title = re.sub(r"^[^\\wA-Za-z0-9]+", "", title)
    title = title.rstrip("*").strip()
    title = re.sub(r"\(prod\.[^)]+\)", "", title, flags=re.IGNORECASE)

    cleaned_lines = []
    for line in title.splitlines():
        line = line.strip()
        if re.search(r"\((feat\.|with)\s", line, re.IGNORECASE):
            cleaned_lines.append(line)
            continue
        if re.fullmatch(r"\(.*\)", line):
            continue
        cleaned_lines.append(line)

    final_title = " ".join(cleaned_lines)
    final_title = re.sub(r"\s+", " ", final_title).strip()
    return final_title
