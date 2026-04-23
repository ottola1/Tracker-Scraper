"""Audio metadata and format-conversion helpers."""

import os

from mutagen import File
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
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


def _export_mp3_at_target_rate(source_path: str, target_rate: int, output_path: str) -> str:
    """Encode audio to a high-quality MP3 at the requested sample rate."""
    temp_path = os.path.splitext(output_path)[0] + ".tmp.mp3"
    audio = AudioSegment.from_file(source_path)
    audio.export(
        temp_path,
        format="mp3",
        codec="libmp3lame",
        parameters=[
            "-q:a",
            "0",
            "-ar",
            str(target_rate),
            "-af",
            "aresample=resampler=soxr:precision=28",
        ],
    )
    os.replace(temp_path, output_path)
    return output_path


def _normalize_mp3(file_path: str, target_rate: int) -> str:
    try:
        current_rate = int(MP3(file_path).info.sample_rate)
    except Exception as e:
        print(f"[!] Could not inspect MP3 sample rate for {os.path.basename(file_path)}: {e}")
        return file_path

    if current_rate == target_rate:
        return file_path

    print(
        f"Resampling {os.path.basename(file_path)} from {current_rate} Hz to {target_rate} Hz..."
    )

    try:
        _export_mp3_at_target_rate(file_path, target_rate, file_path)
        print(f"Resample complete: {os.path.basename(file_path)}")
    except Exception as e:
        temp_path = os.path.splitext(file_path)[0] + ".tmp.mp3"
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        print(f"[!] MP3 resample failed: {e}")

    return file_path


def _convert_lossy_m4a_to_mp3(file_path: str, target_rate: int) -> str:
    try:
        info = MP4(file_path).info
    except Exception as e:
        print(f"[!] Could not inspect M4A codec for {os.path.basename(file_path)}: {e}")
        return file_path

    codec = str(getattr(info, "codec", "")).lower()
    codec_description = str(getattr(info, "codec_description", "")).lower()

    if codec == "alac" or codec_description.startswith("alac"):
        return file_path

    if not (codec.startswith("mp4a") or codec_description.startswith("aac")):
        return file_path

    final_path = os.path.splitext(file_path)[0] + ".mp3"
    print(
        f"Converting {os.path.basename(file_path)} ({info.codec_description or info.codec}) to MP3..."
    )

    try:
        _export_mp3_at_target_rate(file_path, target_rate, final_path)
        os.remove(file_path)
        print(f"Conversion complete: {os.path.basename(final_path)}")
        return final_path
    except Exception as e:
        temp_path = os.path.splitext(final_path)[0] + ".tmp.mp3"
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        print(f"[!] M4A to MP3 conversion failed: {e}")
        return file_path


def normalize_mp3_sample_rate(file_path: str, target_rate: int = 44100) -> str:
    """Normalize MP3 files and convert lossy AAC M4A files to MP3 at the requested rate."""
    lower_path = file_path.lower()
    if lower_path.endswith(".mp3"):
        return _normalize_mp3(file_path, target_rate)

    if lower_path.endswith(".m4a"):
        return _convert_lossy_m4a_to_mp3(file_path, target_rate)

    return file_path
