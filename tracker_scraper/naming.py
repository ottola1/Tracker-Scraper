"""Filename, folder, and title normalization utilities."""

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote


AUDIO_EXTENSIONS = (".flac", ".mp3", ".m4a", ".ogg", ".wav")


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


def find_existing_audio_file(target_dir: str, filename: str | None) -> str | None:
    """Return an existing audio file in target_dir that shares the same stem."""
    if not filename:
        return None

    target_path = Path(target_dir)
    if not target_path.exists():
        return None

    exact = target_path / filename
    if exact.is_file():
        return str(exact)

    # Windows resolves mixed-case extensions directly. On case-sensitive
    # systems keep scanning so names like Song.Mp3 are still recognized.
    if os.name == "nt":
        for extension in AUDIO_EXTENSIONS:
            candidate = target_path / (exact.stem + extension)
            if candidate != exact and candidate.is_file():
                # Preserve the spelling stored on disk in conflict reports.
                if candidate.is_symlink():
                    return str(candidate)
                return str(target_path / candidate.resolve().name)
        return None

    filename_stem = exact.stem
    for path in target_path.iterdir():
        if (
            path.suffix.lower() in AUDIO_EXTENSIONS
            and path.stem == filename_stem
            and path.is_file()
        ):
            return str(path)

    return None


def find_existing_audio_file_in_dirs(target_dirs: list[str], filename: str | None) -> str | None:
    """Return an existing audio file from the first directory that matches the same stem."""
    for target_dir in target_dirs:
        existing_path = find_existing_audio_file(target_dir, filename)
        if existing_path:
            return existing_path

    return None
