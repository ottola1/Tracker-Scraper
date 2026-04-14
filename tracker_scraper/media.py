"""Audio metadata and format-conversion helpers."""

import os

from mutagen import File
from pydub import AudioSegment


def apply_metadata(file_path: str, title: str, artist: str, album: str, genre: str) -> None:
    """Write basic music metadata tags to an audio file when supported."""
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


def convert_wav_to_flac(file_path: str) -> str:
    """Convert WAV files to FLAC and return the resulting path."""
    if not file_path.lower().endswith(".wav"):
        return file_path

    print(f"Converting {os.path.basename(file_path)} to FLAC...")
    try:
        audio = AudioSegment.from_wav(file_path)
        flac_path = os.path.splitext(file_path)[0] + ".flac"
        audio.export(flac_path, format="flac", parameters=["-compression_level", "8"])
        os.remove(file_path)
        print(f"Conversion complete: {os.path.basename(flac_path)}")
        return flac_path
    except Exception as e:
        print(f"[!] Conversion failed: {e}")
        return file_path
