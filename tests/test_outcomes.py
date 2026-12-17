import shutil
import subprocess
import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import requests
from mutagen import File

from tracker_scraper import engine, media
from tests.test_file_safety import response


class OutcomeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.settings = SimpleNamespace(artist_name="Original", genre="Jazz", base_folder=temp.name,
                                        normalize_mp3_sample_rate=True, download_workers=1)
        self.job = SimpleNamespace(queue=Queue(), cancel_event=Event())

    def run_links(self, *links):
        rows = pd.DataFrame([dict(name="Song", era="Era", links=url) for url in links])
        return engine.download_rows(rows, {c: c for c in rows}, self.settings, self.job)

    def sample(self, extension, codec):
        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            self.skipTest("Requires FFmpeg and ffprobe")
        path = self.root / ("sample." + extension)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=48000:duration=0.25",
                        "-c:a", codec, str(path)], check=True)
        return response(path.name, path.read_bytes())

    def test_tag_failure_after_conversion_retries_only_tags(self):
        res = self.sample("wav", "pcm_s16le")
        with patch("requests.Session.get", return_value=res) as get:
            with patch("mutagen.flac.FLAC.save", side_effect=OSError("tag write failed")):
                first = self.run_links(res.url + "\nhttps://other.test/mirror")
            self.assertEqual((first["saved"], first["partial"], first["failed"]), (0, 1, 0))
            item = first["retry_items"][0]
            self.assertEqual(Path(item.path).suffix, ".flac")
            self.assertIn("tag write failed", item.error)
            self.assertEqual([s.status for s in item.steps],
                             ["completed", "completed", "unnecessary", "failed"])
            self.settings.artist_name = "Different"
            self.settings.base_folder = str(self.root / "changed")
            self.settings.genre = "Rock"
            with patch.object(engine, "convert_wav_to_flac") as convert, patch.object(
                    engine, "normalize_mp3_sample_rate") as normalize:
                retried = engine.retry_rows(first)
            convert.assert_not_called()
            normalize.assert_not_called()
            get.assert_called_once()
        self.assertEqual(retried["saved"], 1)
        self.assertEqual(retried["retry_items"], [])
        track = File(item.path, easy=True)
        self.assertEqual(track["artist"], ["Original"])
        self.assertEqual(track["genre"], ["Jazz"])
        self.assertFalse((self.root / "changed").exists())

    def test_conversion_retry_then_tag_retry(self):
        res = self.sample("wav", "pcm_s16le")
        with patch("requests.Session.get", return_value=res) as get:
            with patch.object(media, "_export_audio", side_effect=OSError("encoder unavailable")):
                first = self.run_links(res.url)
            wav = Path(first["retry_items"][0].path)
            self.assertTrue(wav.exists())
            with patch.object(engine, "apply_metadata", side_effect=OSError("read only")):
                second = engine.retry_rows(first)
            self.assertFalse(wav.exists())
            self.assertEqual(second["retry_items"][0].steps[-1].step, "tagging")
            self.assertEqual(engine.retry_rows(second)["saved"], 1)
            get.assert_called_once()
        self.assertEqual(File(wav.with_suffix(".flac"), easy=True)["title"], ["Song"])

    def test_normalization_retry(self):
        for extension, codec in [("mp3", "libmp3lame"), ("m4a", "aac")]:
            with self.subTest(extension=extension):
                self.settings.artist_name = extension
                res = self.sample(extension, codec)
                with patch("requests.Session.get", return_value=res) as get:
                    with patch.object(media, "_export_audio", side_effect=OSError("encoding failed")):
                        first = self.run_links(res.url)
                    self.assertEqual(first["retry_items"][0].steps[-1].step, "normalization")
                    result = engine.retry_rows(first)
                    get.assert_called_once()
                self.assertEqual(result["saved"], 1)
                path = Path(result["results"][0].path)
                self.assertEqual(path.suffix, ".mp3")
                self.assertEqual(File(path).info.sample_rate, 44100)
                self.assertEqual(list(path.parent.glob("sample.*")), [path])

    def test_alac_preserved(self):
        res = self.sample("m4a", "alac")
        with patch("requests.Session.get", return_value=res):
            result = self.run_links(res.url)
        item = result["results"][0]
        self.assertEqual(item.status, "saved")
        self.assertEqual(item.steps[2].status, "unnecessary")
        self.assertEqual(File(item.path).info.codec, "alac")

    def test_changed_or_missing_file_never_falls_back_to_network(self):
        res = response("song.ogg")
        with patch("requests.Session.get", return_value=res) as get:
            first = self.run_links(res.url)
            path = Path(first["retry_items"][0].path)
            path.write_bytes(b"edited")
            second = engine.retry_rows(first)
            self.assertIn("changed", second["retry_items"][0].error)
            self.assertEqual(path.read_bytes(), b"edited")
            path.unlink()
            third = engine.retry_rows(second)
            self.assertIn("missing", third["retry_items"][0].error)
            get.assert_called_once()

    def test_mirrors_and_classification(self):
        res = response("song.ogg")
        failure = requests.Timeout("timeout")
        with patch("requests.Session.get", side_effect=[failure, res, failure, res, res]) as get, patch.object(
                engine, "apply_metadata", side_effect=lambda path, *args: media.StepResult("tagging", "completed", path)):
            result = self.run_links("https://mirror.test/a\n" + res.url, "https://mirror.test/b",
                                    "https://discord.gg/example", "", res.url)
            self.assertEqual([r.status for r in result["results"]],
                             ["saved", "failed", "unsupported", "empty", "existing"])
            self.assertEqual(len(result["retry_items"]), 1)
            self.assertEqual(engine.retry_rows(result)["existing"], 1)
            self.assertEqual(get.call_count, 5)

    def test_cancel_finishes_active_files(self):
        self.settings.download_workers = 2
        barrier = Barrier(2, action=self.job.cancel_event.set, timeout=5)

        def get(url, **kwargs):
            res = response(url.rsplit("/", 1)[1])
            def chunks(**kwargs):
                yield b"start"
                barrier.wait()
                yield b"end"
            res.iter_content.side_effect = chunks
            return res

        with patch("requests.Session.get", side_effect=get) as request, patch.object(
                engine, "apply_metadata", side_effect=lambda path, *args: media.StepResult("tagging", "completed", path)) as tag:
            result = self.run_links(*(f"https://example.test/{n}.ogg" for n in range(10)))
        self.assertTrue(result["cancelled"])
        self.assertEqual((request.call_count, tag.call_count), (2, 2))
        self.assertEqual((result["saved"], result["untouched"]), (2, 8))
        for item in result["results"][:2]:
            self.assertEqual(Path(item.path).read_bytes(), b"startend")
        progress = [e["current"] for e in self.job.queue.queue if e["type"] == "progress"]
        self.assertEqual(progress, [0, 1, 2])

    def test_cli_retry_prompt(self):
        import Tracker_Scraper as cli
        res = response("song.ogg")
        rows = pd.DataFrame([dict(name="Song", era="Era", links=res.url)])
        with (
            patch.object(cli, "BASE_FOLDER", str(self.root)),
            patch("requests.Session.get", return_value=res) as get,
            patch("builtins.input", side_effect=["y", "n"]) as prompt,
            patch.object(engine, "apply_metadata") as tag,
        ):
            def tag_once(path, *args):
                if tag.call_count == 1:
                    raise OSError("tag failure")
                return media.StepResult("tagging", "completed", path)

            tag.side_effect = tag_once
            cli.process_downloads(rows, {c: c for c in rows})
            prompt.assert_called_once()
            get.assert_called_once()
            self.assertEqual(tag.call_count, 2)

    def test_streamlit_retry_button(self):
        import streamlit_app as ui
        from streamlit.testing.v1 import AppTest
        res = response("song.ogg")
        profile = dict(ui._default_profile(), base_folder=str(self.root), artist_name="Original")
        rows = pd.DataFrame([dict(name="Song", era="Era", links=res.url,
                                  portion="Full", quality="Lossless")])
        stats = dict(loaded_rows=1, filtered_rows=1, placeholder_skipped=0)

        def successful_tag(path, title, artist, *args):
            self.assertEqual(artist, "Original")
            return media.StepResult("tagging", "completed", path)

        with (
            patch.object(ui, "_load_profile", return_value=profile),
            patch.object(ui, "_save_profile"),
            patch.object(ui, "_build_filtered_rows", return_value=(rows, {c: c for c in rows}, stats)) as sheet,
            patch("requests.Session.get", return_value=res) as get,
        ):
            app = AppTest.from_string("import streamlit_app as ui\nui.main()", default_timeout=10).run()
            self.assertFalse(app.exception)
            with patch.object(engine, "apply_metadata", side_effect=OSError("tag failure")):
                app.button[1].click().run()
                app.run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["last_run_result"]["partial"], 1)
            self.assertFalse(app.button[2].disabled)
            app.text_input(key="artist_name").set_value("Changed").run()
            with patch.object(engine, "apply_metadata", side_effect=successful_tag):
                app.button[2].click().run()
                app.run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["last_run_result"]["saved"], 1)
            self.assertTrue(app.button[2].disabled)
            sheet.assert_called_once()
            get.assert_called_once()

    def test_retry_respects_new_library_file(self):
        res = self.sample("wav", "pcm_s16le")
        with patch("requests.Session.get", return_value=res) as get:
            with patch.object(media, "_export_audio", side_effect=OSError("encoder unavailable")):
                first = self.run_links(res.url)
            source = Path(first["retry_items"][0].path)
            original = source.read_bytes()
            for folder in (source.parent, self.root / "Original" / "Era"):
                folder.mkdir(parents=True, exist_ok=True)
                existing = folder / "sample.flac"
                existing.write_bytes(b"keep")
                retry = engine.retry_rows(first)
                self.assertEqual(retry["partial"], 1)
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(existing.read_bytes(), b"keep")
                existing.unlink()
            get.assert_called_once()

    def test_cancelled_retry_retains_pending_work(self):
        with patch("requests.Session.get", return_value=response("song.ogg")) as get:
            first = self.run_links("https://example.test/song.ogg")
            self.job.cancel_event.set()
            retry = engine.retry_rows(first, self.job)
            self.assertEqual(retry["untouched"], 1)
            self.assertEqual(retry["retry_items"], first["retry_items"])
            get.assert_called_once()
