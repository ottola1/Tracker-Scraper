import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock

from tracker_scraper.download import download_imgur_page_music


class ImgurDownloadTests(unittest.TestCase):
    def test_embedded_audio(self):
        page = "https://imgur.gg/f/88rK67I"
        for url in (
            "https://b.imgur.gg/88rK67I-CHE_-_GET_RICH.mp3",
            "https://i.imgur.gg/song.MP3?key=one&token=two",
            "https://i.temp.imgur.gg/song.mp3",
        ):
            with self.subTest(url=url), TemporaryDirectory() as folder:
                src = url.replace("&", "&amp;")
                audio = MagicMock(url=url, headers={"Content-Type": "audio/mpeg"})
                audio.__enter__.return_value = audio
                audio.iter_content.return_value = [b"music"]
                session = MagicMock()
                session.get.side_effect = [MagicMock(text=f'<audio src="{src}"></audio>'), audio]

                path, saved = download_imgur_page_music(
                    page, folder, filename_hint="Get Rich", session=session
                )

                self.assertEqual(session.get.call_args.args[0], url)
                self.assertTrue(saved)
                self.assertEqual(Path(path).name.lower(), "get rich.mp3")
                self.assertEqual(Path(path).read_bytes(), b"music")
