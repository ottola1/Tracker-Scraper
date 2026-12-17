"""Audio processing steps. Each result identifies the last usable file."""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkstemp
from typing import Literal

from mutagen import File
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4

from .covers import embed_cover


@dataclass(frozen=True)
class StepResult:
    step: str
    status: Literal["completed", "unnecessary", "failed"]
    path: str
    error: str = ""


def _edit_copy(file_path, step, edit) -> StepResult:
    """Tag a copy so a failed save cannot damage the audio needed for retry."""
    try:
        fd, temporary = mkstemp(dir=os.path.dirname(file_path), suffix=os.path.splitext(file_path)[1])
        try:
            os.close(fd)
            shutil.copyfile(file_path, temporary)
            if not edit(temporary):
                return StepResult(step, "unnecessary", file_path)
            os.replace(temporary, file_path)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
        return StepResult(step, "completed", file_path)
    except Exception as exc:
        return StepResult(step, "failed", file_path, str(exc))


def apply_metadata(file_path: str, title: str, artist: str, album: str, genre: str) -> StepResult:
    def tag(temporary):
        audio = File(temporary, easy=True)
        if audio is None:
            raise ValueError("Unrecognized audio format")
        audio["title"] = title
        audio["artist"] = artist
        audio["album"] = album
        audio["genre"] = genre
        audio.save()
        return True

    return _edit_copy(file_path, "tagging", tag)


def apply_cover(file_path: str, cover: Path) -> StepResult:
    return _edit_copy(file_path, "artwork", lambda temp: embed_cover(temp, cover))


def _export_audio(source: str, output: str, *options: str) -> None:
    """Stream through FFmpeg and replace the output only after a successful encode."""
    destination = Path(output)
    fd, temporary = mkstemp(dir=destination.parent, suffix=destination.suffix)
    os.close(fd)
    try:
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-xerror", "-loglevel", "error", "-y", "-i", source,
             "-map", "0:a:0", *options, temporary],
            stderr=subprocess.PIPE, text=True, errors="replace",
        )
        if result.returncode or not os.path.getsize(temporary):
            raise ValueError(result.stderr.strip() or "FFmpeg produced no audio")
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


def convert_wav_to_flac(file_path: str) -> StepResult:
    if not file_path.lower().endswith(".wav"):
        return StepResult("conversion", "unnecessary", file_path)
    try:
        flac_path = os.path.splitext(file_path)[0] + ".flac"
        _export_audio(file_path, flac_path, "-compression_level", "8")
        os.remove(file_path)
        return StepResult("conversion", "completed", flac_path)
    except Exception as exc:
        return StepResult("conversion", "failed", file_path, str(exc))


def normalize_mp3_sample_rate(file_path: str, target_rate: int = 44100) -> StepResult:
    """Resample MP3 or convert AAC, leaving lossless ALAC untouched."""
    unused = StepResult("normalization", "unnecessary", file_path)
    try:
        extension = os.path.splitext(file_path)[1].lower()
        if extension == ".mp3":
            if MP3(file_path).info.sample_rate == target_rate:
                return unused
            output = file_path
        elif extension == ".m4a":
            info = MP4(file_path).info
            codec = str(getattr(info, "codec", "")).lower()
            description = str(getattr(info, "codec_description", "")).lower()
            if codec == "alac" or description.startswith("alac"):
                return unused
            if not (codec.startswith("mp4a") or description.startswith("aac")):
                return unused
            output = os.path.splitext(file_path)[0] + ".mp3"
        else:
            return unused

        _export_audio(
            file_path, output, "-c:a", "libmp3lame", "-q:a", "0", "-ar", str(target_rate),
            "-af", "aresample=resampler=soxr:precision=28",
        )
        if output != file_path:
            os.remove(file_path)
        return StepResult("normalization", "completed", output)
    except Exception as exc:
        return StepResult("normalization", "failed", file_path, str(exc))
