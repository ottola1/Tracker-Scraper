import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

import pandas as pd

from mutagen import File
from PIL import Image

from tracker_scraper.covers import list_covers, match_cover
from tracker_scraper.media import apply_cover, apply_metadata
from tracker_scraper import engine


class CoverTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        root = patch("tracker_scraper.covers.COVERS_ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_artist_and_era_matching(self):
        folder = self.root / "uzi_covers_final"
        folder.mkdir()
        for name in ("ea_v1.png", "pink_tape_v2.webp", "forever_young.png", "Forever Young.jpg"):
            (folder / name).touch()
        (self.root / "ea_v1.jpg").touch()
        self.assertFalse(list_covers("Playboi Carti"))
        files = list_covers("Lil Uzi Vert")
        self.assertIsNone(match_cover("Eternal Atake (V1)", files))
        self.assertIsNone(match_cover("Forever Young", files))
        self.assertIsNone(match_cover("Pink Tape", files))
        self.assertEqual(match_cover("EA V1", files), folder / "ea_v1.png")
        self.assertEqual(match_cover("Pink Tape [V2]", files), folder / "pink_tape_v2.webp")

    def test_accent_insensitive_cover_matching(self):
        image = self.root / "alive.jpg"
        accented = self.root / "Alivë.png"
        self.assertEqual(match_cover("Alivë", [image]), image)
        self.assertEqual(match_cover("ALIVE\u0308", [image]), image)
        self.assertEqual(match_cover("Alive", [accented]), accented)
        self.assertIsNone(match_cover("Alivë", [image, accented]))
        self.assertIsNone(match_cover("Alivë [V2]", [image]))

    def test_cover_toggle(self):
        (self.root / "sayso_says.jpg").touch()
        (self.root / ".trackers").mkdir()
        (self.root / ".trackers" / "sayso_says.jpg").touch()
        self.assertFalse(list_covers("Che"))
        folder = self.root / "che_covers"
        folder.mkdir()
        image = folder / "sayso_says.png"
        image.touch()
        rows = pd.DataFrame([dict(name="Song", era="Sayso Says", links="")])
        for enabled in (False, True):
            settings = SimpleNamespace(artist_name="Che", use_covers=enabled)
            with patch.object(engine, "_run") as run:
                engine.download_rows(rows, {c: c for c in rows}, settings)
                self.assertEqual(run.call_args.args[0][0].track.cover, image if enabled else None)

    def test_carti_versions(self):
        folder = self.root / "carti_covers"
        folder.mkdir()
        names = {"Whole Lotta Red [V1]": "whole_lotta_red_v1.jpg",
                 "Whole Lotta Red [V2]": "whole_lotta_red_v2.png",
                 "MUSIC [V1]": "music_v1.webp", "MUSIC [V3]": "music_v3.jpeg"}
        for name in [*names.values(), "music.jpg"]:
            (folder / name).touch()
        files = list_covers("Playboi Carti")
        for era, name in names.items():
            self.assertEqual(match_cover(era, files), folder / name)
        self.assertIsNone(match_cover("MUSIC [V2]", files))
        self.assertIsNone(match_cover("Whole Lotta Red", files))

    @unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg")
    def test_embedded_art_and_safe_failure(self):
        cover = self.root / "cover.webp"
        for extension, codec in (("mp3", "libmp3lame"), ("flac", "flac"),
                                 ("m4a", "aac"), ("ogg", "libvorbis")):
            with self.subTest(extension=extension):
                path = self.root / ("song." + extension)
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.1",
                                "-c:a", codec, str(path)], check=True)
                self.assertEqual(apply_metadata(str(path), "Song", "Artist", "Era", "Genre").status,
                                 "completed")
                original = path.read_bytes()
                cover.write_bytes(b"bad")
                self.assertEqual(apply_cover(str(path), cover).status, "failed")
                self.assertEqual(path.read_bytes(), original)
                Image.new("RGB", (20, 20)).save(cover)
                self.assertEqual(apply_cover(str(path), cover).status, "completed")
                self.assertEqual(File(path, easy=True)["album"], ["Era"])
                self.assertEqual(apply_cover(str(path), cover).status, "unnecessary")
                audio = File(path)
                if extension == "mp3":
                    self.assertEqual(audio.tags.getall("APIC")[0].mime, "image/png")
                elif extension == "flac":
                    self.assertEqual(audio.pictures[0].width, 20)
                elif extension == "m4a":
                    self.assertTrue(audio["covr"][0].startswith(b"\x89PNG"))
                else:
                    self.assertTrue(audio["metadata_block_picture"])
