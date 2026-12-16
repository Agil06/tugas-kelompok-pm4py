"""Export scope, provenance, and failure recovery on small fixtures."""

import csv
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pandas as pd

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from bpic17_app.analyzer import run_full_analysis
from bpic17_app.exporting import export_dataframe_csv, export_summary_rows
from bpic17_app.graph_view import PNG_PROVENANCE_KEY, ProcessGraphView, save_png_image
from bpic17_app.gui import MainWindow


VISIBLE = "Visible rows - Exact CSV (*.csv)"
ALL = "All rows - Exact CSV (*.csv)"


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.reader(stream))


def read_metadata(path):
    return json.loads(path.with_name(f"{path.name}.pm4py.json").read_text(encoding="utf-8"))


class TestExportFiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.csv_path = self.folder / "table.csv"
        self.companion = self.folder / "table.csv.pm4py.json"

    def test_exact_and_protected_csv_preserve_schema_and_numeric_values(self):
        text = ["=1+1", " \u200b＋42", "\tplain", "with, comma\nand newline", "CASE_1", "@text"]
        df = pd.DataFrame({"=label": text, "number": [-1, -2, 3, 4, 5, 6]})
        export_dataframe_csv(df, self.csv_path, provenance={"dataset": {"file_name": "source.xes"}})
        exact = read_csv(self.csv_path)
        exact_record = read_metadata(self.csv_path)
        self.assertEqual(exact[0], ["=label", "number"])
        self.assertEqual([row[0] for row in exact[1:]], text)
        self.assertEqual(exact_record["csv_mode"], "exact")
        self.assertEqual(exact_record["csv_sha256"], hashlib.sha256(self.csv_path.read_bytes()).hexdigest())

        with patch("bpic17_app.exporting.CSV_BATCH_ROWS", 2):
            export_dataframe_csv(df, self.csv_path, provenance={}, spreadsheet_protected=True)
        protected = read_csv(self.csv_path)
        self.assertEqual(protected[0], ["Text: =label", "number"])
        self.assertEqual(
            [row[0] for row in protected[1:]],
            [f"Text: {text[i]}" if i in (0, 1, 2, 5) else text[i] for i in range(len(text))],
        )
        self.assertEqual([row[1] for row in exact[1:]], [row[1] for row in protected[1:]])
        self.assertEqual(df.columns.tolist(), ["=label", "number"])
        self.assertEqual(df.iloc[:, 0].tolist(), text)
        self.assertEqual(read_metadata(self.csv_path)["protected_text_prefix"], "Text: ")

    def test_serialization_failure_preserves_both_previous_files(self):
        df = pd.DataFrame({"case_id": ["before"]})
        export_dataframe_csv(df, self.csv_path, provenance={"settings": "before"})
        before = self.csv_path.read_bytes(), self.companion.read_bytes()

        def fail(stream, **kwargs):
            stream.write("incomplete")
            raise OSError("write interrupted")

        with patch.object(pd.DataFrame, "to_csv", side_effect=fail):
            with self.assertRaisesRegex(OSError, "write interrupted"):
                export_dataframe_csv(df, self.csv_path, provenance={"settings": "new"})
        self.assertEqual((self.csv_path.read_bytes(), self.companion.read_bytes()), before)
        self.assertEqual(set(self.folder.iterdir()), {self.csv_path, self.companion})

    def test_csv_commit_failure_restores_previous_companion_or_removes_new_one(self):
        replace_file = os.replace

        def fail_csv_commit(source, destination):
            if destination == self.csv_path:
                raise PermissionError("CSV is locked")
            replace_file(source, destination)

        df = pd.DataFrame({"case_id": ["before"]})
        export_dataframe_csv(df, self.csv_path, provenance={"settings": "before"})
        before_csv = self.csv_path.read_bytes()
        before_metadata = self.companion.read_bytes()
        for existing in (True, False):
            with self.subTest(existing_companion=existing):
                if not existing:
                    self.companion.unlink()
                with (
                    patch("bpic17_app.exporting.os.replace", side_effect=fail_csv_commit),
                    self.assertRaisesRegex(PermissionError, "CSV is locked"),
                ):
                    export_dataframe_csv(
                        pd.DataFrame({"case_id": ["new"]}), self.csv_path,
                        provenance={"settings": "new"},
                    )
                self.assertEqual(self.csv_path.read_bytes(), before_csv)
                if existing:
                    self.assertEqual(self.companion.read_bytes(), before_metadata)
                    self.assertEqual(set(self.folder.iterdir()), {self.csv_path, self.companion})
                else:
                    self.assertEqual(set(self.folder.iterdir()), {self.csv_path})

    def test_invalid_empty_and_unrelated_companion_exports_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "No table rows"):
            export_dataframe_csv(pd.DataFrame(columns=["case_id"]), self.csv_path)
        with self.assertRaisesRegex(ValueError, "No summary rows"):
            export_summary_rows([], self.csv_path)
        self.assertEqual(list(self.folder.iterdir()), [])
        with self.assertRaises(OSError):
            export_dataframe_csv(pd.DataFrame({"case_id": ["a"]}), self.folder / "absent" / "a.csv")

        self.companion.write_text('{"unrelated":true}', encoding="utf-8")
        with self.assertRaisesRegex(FileExistsError, "unrelated file"):
            export_dataframe_csv(pd.DataFrame({"case_id": ["a"]}), self.csv_path, provenance={})
        self.assertFalse(self.csv_path.exists())
        self.assertEqual(self.companion.read_text(encoding="utf-8"), '{"unrelated":true}')


class TestGuiExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.fixture = run_full_analysis(str(Path(__file__).with_name("synthetic_edge_cases.xes")))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.window = MainWindow()
        self.window.populate_from_bundle(replace(self.fixture))
        for method in ("information", "critical"):
            dialog = patch.object(QMessageBox, method)
            setattr(self, method, dialog.start())
            self.addCleanup(dialog.stop)

    def tearDown(self):
        self.window.close()
        self.until(self.window._workers_idle)

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(predicate(), "Timed out waiting for an export or model")

    def test_table_exports_visible_and_all_rows_in_qt_sort_order(self):
        table = self.window.ov_cases_table
        table.set_dataframe(pd.DataFrame({
            "case_id": ["a", "b", "c", "d", "e"],
            "value": [11, 2, 11, -1, 100],
            "group": ["show", "hide", "show", "hide", "show"],
        }))
        table.table.sortByColumn(0, Qt.DescendingOrder)
        table.table.sortByColumn(1, Qt.DescendingOrder)
        table.search_input.setText("show")
        for filename, option, expected, scope in (
            ("visible.csv", VISIBLE, ["e", "c", "a"], "visible_rows"),
            ("all.csv", ALL, ["e", "c", "a", "b", "d"], "all_rows"),
        ):
            with self.subTest(scope=scope):
                path = self.folder / filename
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), option)) as dialog:
                    table.export_btn.click()
                    self.until(self.window._workers_idle)
                self.assertEqual(dialog.call_args.args[-1], VISIBLE)
                self.assertEqual([row[0] for row in read_csv(path)[1:]], expected)
                metadata = read_metadata(path)
                self.assertEqual(metadata["row_scope"], scope)
                self.assertEqual(metadata["search"], "show")
                self.assertEqual(metadata["sort"], {"column": "value", "order": "descending"})
                self.assertEqual(metadata["rows_exported"], len(expected))

    def test_table_export_uses_applied_rules_and_rejects_empty_visible_scope(self):
        win = self.window
        table = win.out_cases_table
        win.out_activity_combo.setCurrentText("O_Refused")
        path = self.folder / "cases.csv"
        table.set_search("CASE_04")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), VISIBLE)):
            table.export_btn.click()
            self.until(win._workers_idle)
        meta = read_metadata(path)
        self.assertEqual(meta["settings"]["activity"], "O_Accepted")
        self.assertEqual(meta["dataset"]["file_name"], win.bundle.file_name)
        self.assertEqual(meta["rows_exported"], 1)

        table.set_search("missing")
        empty = self.folder / "empty.csv"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(empty), VISIBLE)):
            table.export_btn.click()
        self.assertFalse(empty.exists())
        self.assertIsNone(win.export_worker)
        self.assertIn("No visible rows", self.information.call_args.args[-1])

    def test_summary_preserves_applied_threshold_and_writes_in_background(self):
        win = self.window
        win.threshold_spin.setValue(8.25)
        win.recalc_fs_btn.click()
        self.until(win._workers_idle)
        win.threshold_spin.setValue(9.75)
        win.out_activity_combo.setCurrentText("O_Refused")
        win.apply_outcome_filter()
        output = self.folder / "summary.csv"
        started, release = threading.Event(), threading.Event()
        worker_threads = []

        def write(*args, **kwargs):
            worker_threads.append(threading.get_ident())
            started.set()
            if not release.wait(4):
                raise TimeoutError("Export test did not release writer")
            return export_summary_rows(*args, **kwargs)

        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(output), "Exact CSV (*.csv)")),
            patch("bpic17_app.gui.export_summary_rows", side_effect=write),
        ):
            try:
                win.export_summary_btn.click()
                self.until(started.is_set)
                self.information.assert_not_called()
                self.assertFalse(win.export_all_act.isEnabled())
                win.reset_filters()
                self.assertEqual(win.bundle.fast_slow["threshold_days"], 45.0)
            finally:
                release.set()
            self.until(win._workers_idle)
        self.assertNotEqual(worker_threads, [threading.get_ident()])
        self.assertEqual(read_metadata(output)["sections"]["duration"]["threshold_days"], 8.25)
        self.assertEqual(read_metadata(output)["sections"]["activity_endpoint"], "pinned_filters")
        self.assertEqual(read_csv(output)[-1][1], "Case duration >= 8.25 days")
        self.information.assert_called_once()

    def test_export_failure_never_announces_success_and_enables_retry(self):
        win = self.window
        path = self.folder / "missing" / "table.csv"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), VISIBLE)):
            win.ov_cases_table.export_btn.click()
            self.until(win._workers_idle)
        self.assertFalse(path.exists())
        self.critical.assert_called_once()
        self.information.assert_not_called()
        self.assertTrue(win.ov_cases_table.export_btn.isEnabled())

    def test_png_uses_displayed_model_and_rejects_writing_without_one(self):
        win = self.window
        self.assertFalse(win.disc_export_btn.isEnabled())
        with patch.object(QFileDialog, "getSaveFileName") as dialog:
            win._export_discovery_png()
        dialog.assert_not_called()

        win.tabs.setCurrentWidget(win.discovery_tab)
        self.until(win._workers_idle)
        applied = win._applied_discovery.parameters
        win.disc_algo_combo.setCurrentIndex(win.disc_algo_combo.findData("alpha"))
        self.assertTrue(win.disc_export_btn.isEnabled())
        path = self.folder / "model.png"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "PNG Image (*.png)")) as dialog:
            win.disc_export_btn.click()
            self.until(win._workers_idle)
        self.assertEqual(dialog.call_args.args[2], f"{applied.algorithm}.png")
        image = QImage(str(path))
        self.assertFalse(image.isNull())
        provenance = json.loads(image.text(PNG_PROVENANCE_KEY))
        self.assertEqual(provenance["settings"]["algorithm"], applied.algorithm)
        self.assertEqual(provenance["settings"]["top_k_variants"], applied.top_k_variants)
        self.assertEqual(provenance["dataset"]["file_name"], win.bundle.file_name)
        self.critical.assert_not_called()

    def test_empty_graph_and_failed_png_encoding_keep_existing_file(self):
        path = self.folder / "existing.png"
        path.write_bytes(b"previous data")
        view = ProcessGraphView()
        self.addCleanup(view.close)
        with self.assertRaisesRegex(ValueError, "complete process model"):
            view.export_png(str(path))

        class FailingImage:
            def isNull(self):
                return False

            def save(self, destination, format):
                destination.write(b"incomplete encode")
                return False

        with self.assertRaisesRegex(OSError, "Could not encode"):
            save_png_image(FailingImage(), str(path))
        self.assertEqual(path.read_bytes(), b"previous data")
        self.assertEqual(list(self.folder.iterdir()), [path])
