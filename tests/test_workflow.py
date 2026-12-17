"""Exercise the CLI and Streamlit against the same offline tracker."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

import Tracker_Scraper as cli
import streamlit_app as ui
from tracker_scraper import sheet


class WorkflowTests(unittest.TestCase):
    selectors = dict(era=0, name="Title", portion=2, quality="Quality", links=-1)

    def setUp(self):
        rows = pd.DataFrame([
            (" Era ", "Keep", "Full", "Lossless", "https://example.org/song.mp3"),
            ("Other", "Placeholder", "Full", "Lossless", " tBd "),
            ("Other", "Filtered", "Full", "Lossless", "https://example.org/other"),
            ("Era", "Low", "Full", "Low", "TBD"),
            ("Era", "Missing", "Full", "Lossless", None),
            ("Era", "Blank", "Full", "Lossless", "   "),
            ("Era", "Wrong portion", "Snippet", "Lossless", "TBD"),
            (None, "No era", "Full", "Lossless", "TBD"),
        ], columns=["Era", "Title", "Portion", "Quality", "URL"])
        source = patch.object(sheet, "fetch_sheet_data", return_value=rows)
        source.start()
        self.addCleanup(source.stop)

    def test_cli_preview_and_cancel(self):
        with (
            patch.multiple(cli, COLUMN_SELECTORS=self.selectors, SELECTED_ERAS="era",
                           ALLOWED_PORTIONS=["Full"], ALLOWED_QUALITIES=["Lossless"],
                           INVALID_LINK_PLACEHOLDERS={"TBD"}),
            patch("sys.argv", ["Tracker_Scraper.py", "--no-covers"]),
            patch("builtins.input", return_value="n"),
            patch("builtins.print") as output,
            patch.object(cli, "download_rows") as download,
            self.assertRaises(SystemExit),
        ):
            cli.main()
        output.assert_any_call("Skipping 1 rows with placeholder links: TBD")
        output.assert_any_call("Found 1 matching songs to download.")
        output.assert_any_call("Local album covers: off")
        download.assert_not_called()

    def test_streamlit_preview_and_profile(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(ui, "PROFILE_FILE", str(Path(folder) / "settings.json")),
            patch.multiple(ui, COLUMN_SELECTORS=self.selectors, SELECTED_ERAS="ERA",
                           ALLOWED_PORTIONS=["Full"], ALLOWED_QUALITIES=["Lossless"],
                           INVALID_LINK_PLACEHOLDERS={"TBD"}, NORMALIZE_MP3_SAMPLE_RATE=True),
            patch.object(ui, "_save_profile", wraps=ui._save_profile) as save,
        ):
            app = AppTest.from_string("import streamlit_app as ui\nui.main()").run()
            app.checkbox(key="normalize_mp3_sample_rate").uncheck().run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["preview_rows"]["Title"].tolist(), ["Keep"])
            self.assertEqual(app.session_state["preview_stats"],
                             dict(loaded_rows=8, filtered_rows=1, placeholder_skipped=1))
            self.assertEqual(save.call_count, 2)
            profile = ui._load_profile()
            self.assertFalse(profile["normalize_mp3_sample_rate"])
            self.assertEqual(profile["selected_eras"], ["ERA"])
            self.assertEqual(profile["column_links"], -1)
