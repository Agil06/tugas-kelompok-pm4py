"""CLI arguments and startup analysis on plain and gzipped XES fixtures."""

import gzip
import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pandas.testing import assert_frame_equal

from bpic17_app.__main__ import main
from bpic17_app.analyzer import run_full_analysis


class TestStartup(unittest.TestCase):
    def test_explicit_missing_file_and_directory_report_argument_error(self):
        with TemporaryDirectory() as directory:
            for path in (Path(directory) / "missing.xes", Path(directory)):
                with self.subTest(path=path):
                    error = io.StringIO()
                    with (
                        patch.object(sys, "argv", ["bpic17_app", "--xes", str(path)]),
                        redirect_stderr(error),
                        self.assertRaises(SystemExit) as stopped,
                    ):
                        main()
                    self.assertEqual(stopped.exception.code, 2)
                    self.assertIn("--xes must point to an existing file", error.getvalue())
                    self.assertIn(repr(str(path)), error.getvalue())

    def test_startup_paths_import_equivalent_plain_and_gzipped_event_logs(self):
        plain = Path(__file__).with_name("synthetic_edge_cases.xes")
        with TemporaryDirectory() as directory:
            compressed = Path(directory) / "synthetic log.xes.gz"
            with gzip.open(compressed, "wb") as stream:
                stream.write(plain.read_bytes())

            bundles = []
            for path in (plain, compressed):
                with (
                    patch.object(sys, "argv", ["bpic17_app", "--xes", str(path)]),
                    patch("bpic17_app.gui.launch_app", return_value=0) as launch,
                ):
                    self.assertEqual(main(), 0)
                    launch.assert_called_once_with(initial_xes=str(path))
                bundles.append(run_full_analysis(str(path)))

        original, gzipped = bundles
        self.assertEqual(gzipped.file_name, compressed.name)
        self.assertEqual(gzipped.overview["total_cases"], 10)
        assert_frame_equal(gzipped.df, original.df)
        assert_frame_equal(gzipped.case_stats, original.case_stats)
