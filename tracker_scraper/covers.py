"""Local artwork selection and format-specific front cover tags."""

import base64
import re
import unicodedata
from io import BytesIO
from pathlib import Path

from mutagen import File
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, PictureType
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from PIL import Image


def _key(name: str) -> str:
    decomposed = unicodedata.normalize("NFD", name.casefold())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[\W_]+", " ", plain).strip()


COVERS_ROOT = Path(__file__).resolve().parents[1] / "covers"


def list_covers(artist: str) -> list[Path]:
    """Only search a single matching artist directory in the project."""
    if not COVERS_ROOT.is_dir():
        return []
    name = _key(artist)
    aliases = {"lil uzi vert": "uzi", "lil uzi": "uzi", "destroy lonely": "lone",
               "playboi carti": "carti"}
    names = {name, aliases.get(name, name)}
    folders = [p for p in COVERS_ROOT.iterdir()
               if p.is_dir() and not p.name.startswith(".") and not p.is_symlink()
               and re.sub(r" covers( final)?$", "", _key(p.name)) in names]
    if len(folders) != 1:
        return []
    return [p for p in folders[0].iterdir()
            if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
            and p.is_file() and not p.is_symlink()]


def match_cover(era: str, files: list[Path]) -> Path | None:
    key = _key(era)
    matches = [p for p in files if key and _key(p.stem) == key]
    return matches[0] if len(matches) == 1 else None


def embed_cover(path: str, cover: Path) -> bool:
    """Write to a staged audio file. Keep any existing front cover."""
    audio = File(path)
    if isinstance(audio, MP3):
        if any(frame.type == PictureType.COVER_FRONT for frame in audio.tags.getall("APIC")):
            return False
    elif isinstance(audio, FLAC):
        if any(pic.type == PictureType.COVER_FRONT for pic in audio.pictures):
            return False
    elif isinstance(audio, MP4):
        if audio.get("covr"):
            return False
    elif isinstance(audio, (OggVorbis, OggOpus)):
        if audio.get("metadata_block_picture") or audio.get("coverart"):
            return False
    else:
        raise ValueError("Unsupported artwork format")

    data = cover.read_bytes()
    with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
        image.load()
        if image.format == "WEBP":
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            data = buffer.getvalue()
        png = image.format != "JPEG"
        mime = "image/png" if png else "image/jpeg"
        width, height = image.size
        depth = 8 * len(image.getbands())

    if isinstance(audio, MP3):
        frame = APIC(encoding=3, mime=mime, type=PictureType.COVER_FRONT, desc="Front", data=data)
        while frame.HashKey in audio.tags:
            frame.desc += " "
        audio.tags.add(frame)
    elif isinstance(audio, MP4):
        fmt = MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG
        audio["covr"] = [MP4Cover(data, imageformat=fmt)]
    else:
        pic = Picture()
        pic.type, pic.mime, pic.data = PictureType.COVER_FRONT, mime, data
        pic.width, pic.height, pic.depth = width, height, depth
        if isinstance(audio, FLAC):
            audio.add_picture(pic)
        else:
            audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    audio.save()
    return True
