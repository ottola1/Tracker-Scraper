import multiprocessing
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from tracker_scraper import download, engine, media


def response(name, data=b"complete"):
    res = MagicMock(url="https://example.test/" + name, headers={"Content-Type": "audio/test"})
    res.__enter__.return_value = res
    res.iter_content.return_value = [data]
    return res


def competing_process(folder, barrier, value):
    res = response("song.mp3", value)
    barrier.wait(timeout=15)
    _, saved = download._download_audio_response(res, folder)
    if saved:
        with Path(folder, "winner").open("xb") as stream:
            stream.write(value)
    elif res.iter_content.called:
        raise AssertionError("Second process streamed the same track")


class FileSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_worker_collisions(self):
        for first, second in [("wav", "flac"), ("m4a", "mp3"), ("mp3", "mp3")]:
            with self.subTest(first=first, second=second):
                era = first + second
                folder = self.root / "Artist" / "_new" / era
                barrier = Barrier(2)
                direct = response("song." + first, b"direct")
                imgur = response("other." + second, b"imgur")

                def get(url, **kwargs):
                    if url == "https://imgur.gg/page":
                        return MagicMock(text=imgur.url.replace("example.test", "i.imgur.gg"))
                    barrier.wait(timeout=5)
                    return direct if url == direct.url else imgur

                def convert(path):
                    output = Path(path).rename(Path(path).with_suffix("." + second))
                    return media.StepResult("conversion", "completed", str(output))

                def tag(path, *args):
                    self.assertFalse(any(folder.glob("song.*")))
                    with open(path, "ab") as stream:
                        stream.write(b"-tagged")
                    return media.StepResult("tagging", "completed", path)

                rows = pd.DataFrame([
                    dict(era=era, name="song", links=url)
                    for url in (direct.url, "https://imgur.gg/page")
                ])
                settings = SimpleNamespace(base_folder=str(self.root), artist_name="Artist",
                                           download_workers=2, normalize_mp3_sample_rate=True)
                with (
                    patch("requests.Session.get", side_effect=get),
                    patch.object(engine, "convert_wav_to_flac", side_effect=convert),
                    patch.object(engine, "normalize_mp3_sample_rate", side_effect=lambda path: media.StepResult("normalization", "unnecessary", path)),
                    patch.object(engine, "apply_metadata", side_effect=tag) as metadata,
                ):
                    result = engine.download_rows(rows, {c: c for c in rows}, settings)

                self.assertEqual((result["saved"], result["skipped"], result["failed"]), (1, 1, 0))
                self.assertTrue(any("Name conflict" in line for line in result["log_lines"]))
                self.assertEqual(direct.iter_content.call_count + imgur.iter_content.call_count, 1)
                metadata.assert_called_once()
                final = folder / ("song." + second)
                self.assertIn(final.read_bytes(), (b"direct-tagged", b"imgur-tagged"))
                self.assertEqual(list(folder.glob("song.*")), [final])
                self.assertFalse(list(folder.glob(".part-*")))

    def test_separate_processes(self):
        context = multiprocessing.get_context("spawn")
        barrier = context.Barrier(2)
        workers = [context.Process(target=competing_process, args=(self.root, barrier, value))
                   for value in (b"first", b"second")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(25)
            self.assertEqual(worker.exitcode, 0)
        self.assertEqual((self.root / "song.mp3").read_bytes(), (self.root / "winner").read_bytes())

    def test_existing_in_both_layouts(self):
        target = self.root / "_new" / "era"
        legacy = self.root / "era"
        for folder in (legacy, target):
            folder.mkdir(parents=True, exist_ok=True)
            existing = folder / ("SONG.flac" if os.name == "nt" else "song.flac")
            existing.write_bytes(b"keep")
            res = response("song.wav")
            self.assertEqual(download._download_audio_response(res, target, [target, legacy]),
                             (str(existing), False))
            res.iter_content.assert_not_called()
            self.assertEqual(existing.read_bytes(), b"keep")

    def test_interruption_and_retry(self):
        def interrupted():
            yield b"partial"
            raise ConnectionError("disconnected")

        stale = self.root / "song.mp3.part"
        stale.write_bytes(b"old")
        res = response("song.mp3")
        res.iter_content.return_value = interrupted()
        with self.assertRaises(ConnectionError):
            download._download_audio_response(res, self.root)
        self.assertFalse(list(self.root.glob(".part-*")))
        self.assertFalse((self.root / "song.mp3").exists())
        path, saved = download._download_audio_response(response("song.mp3"), self.root)
        self.assertTrue(saved)
        self.assertEqual(Path(path).read_bytes(), b"complete")
        self.assertEqual(stale.read_bytes(), b"old")

    def test_file_added_during_transfer(self):
        final = self.root / "song.mp3"

        def external_write(path):
            final.write_bytes(b"keep")
            return path

        result = download._download_audio_response(response("song.mp3"), self.root,
                                                   process_file=external_write)
        self.assertEqual(result, (str(final), False))
        self.assertEqual(final.read_bytes(), b"keep")
        self.assertFalse(list(self.root.glob(".part-*")))

    def test_failed_conversion_keeps_source(self):
        def fail(stream, **kwargs):
            stream.write(b"broken")
            raise OSError("encoder failed")

        with patch.object(media.AudioSegment, "from_wav") as decode:
            decode.return_value.export.side_effect = fail
            path, saved = download._download_audio_response(
                response("song.wav"), self.root, process_file=lambda path: media.convert_wav_to_flac(path).path)
        self.assertTrue(saved)
        self.assertEqual(Path(path).read_bytes(), b"complete")
        self.assertFalse((self.root / "song.flac").exists())
        self.assertFalse(list(self.root.glob(".part-*")))

    def test_real_conversion_and_tags(self):
        import shutil
        import subprocess
        from mutagen import File

        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            self.skipTest("Requires FFmpeg and ffprobe")

        for source, output in [("wav", "flac"), ("m4a", "mp3"), ("mp3", "mp3")]:
            with self.subTest(source=source):
                sample = self.root / ("sample." + source)
                subprocess.run([
                    "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000:duration=0.25", str(sample)
                ], check=True)
                res = response("song." + source, sample.read_bytes())
                rows = pd.DataFrame([dict(name="Test", era=source, links=res.url)])
                settings = SimpleNamespace(base_folder=str(self.root), artist_name="Artist",
                                           normalize_mp3_sample_rate=True)
                with patch("requests.Session.get", return_value=res):
                    result = engine.download_rows(rows, {c: c for c in rows}, settings)

                self.assertEqual(result["saved"], 1)
                folder = self.root / "Artist" / "_new" / source
                final = folder / ("song." + output)
                self.assertEqual([p for p in folder.iterdir() if p.is_file()], [final])
                track = File(final, easy=True)
                self.assertEqual(track["title"], ["Test"])
                self.assertEqual(track.info.sample_rate, 44100 if output == "mp3" else 48000)
