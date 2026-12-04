"""Offscreen regression tests for view state and responsive widgets."""

import os
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
from pandas.testing import assert_frame_equal

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QLabel, QMessageBox, QScrollArea, QWidget

from bpic17_app.analyzer import analyze_fast_slow, run_full_analysis
from bpic17_app.discovery import DiscoveryResult, GraphEdge, GraphNode
from bpic17_app.graph_view import ProcessGraphView
from bpic17_app.gui import KpiCard, MainWindow, MetricLayout, SearchableTableWidget


class TestResponsiveViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        test_log = Path(__file__).with_name("synthetic_edge_cases.xes")
        cls.fixture = run_full_analysis(str(test_log))

    def setUp(self):
        self.window = MainWindow()
        self.window.populate_from_bundle(replace(self.fixture))

    def tearDown(self):
        self.window.close()
        self.until(self.window._workers_idle)

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(predicate(), "Timed out waiting for the view")

    def test_workspace_navigation_and_theme_persist_without_reloading(self):
        with TemporaryDirectory() as folder:
            preferences = QSettings(str(Path(folder) / "view.ini"), QSettings.IniFormat)
            win = MainWindow(settings=preferences)
            try:
                win.populate_from_bundle(replace(self.fixture))
                win.show()
                self.assertEqual(win._theme_name, "dark")
                for index, button in win._nav_buttons.items():
                    button.click()
                    self.assertEqual(win.tabs.currentIndex(), index)
                    self.assertTrue(button.isChecked())
                    self.until(win._workers_idle)
                win._nav_buttons[5].click()
                win.open_case_in_explorer("CASE_04_BOTH_ACCEPT_REFUSE")
                bundle, trace = win.bundle, win.explorer_trace_table.model.dataframe()
                win.sidebar_btn.click()
                self.assertEqual(win.sidebar.width(), 60)
                win.theme_btn.click()
                self.assertEqual(win._theme_name, "light")
                self.assertIs(win.bundle, bundle)
                self.assertIs(win.explorer_trace_table.model.dataframe(), trace)
                self.assertEqual(win.tabs.currentIndex(), 5)
                self.assertTrue(win._workers_idle())
            finally:
                win.close()
                self.until(win._workers_idle)
            restored = MainWindow(settings=preferences)
            try:
                self.assertEqual(restored._theme_name, "light")
                self.assertTrue(restored._sidebar_collapsed)
                self.assertIsNone(restored.bundle)
            finally:
                restored.close()

    def test_search_coalesces_typing_and_enter_applies_immediately(self):
        table = SearchableTableWidget("Example results")
        self.addCleanup(table.close)
        table.set_dataframe(pd.DataFrame({"case_id": ["a", "b", "c"], "activity": ["A", "B", "B"]}))
        updates = []
        table.search_applied.connect(lambda: updates.append(table.proxy.rowCount()))

        table.search_input.setText("A")
        table.search_input.setText("B")
        self.assertEqual(updates, [])
        self.assertEqual(table.proxy.rowCount(), 3)
        self.until(lambda: updates == [2])
        table.search_input.setText("absent")
        QTest.keyClick(table.search_input, Qt.Key_Return)
        self.assertEqual(updates, [2, 0])
        self.assertEqual(table.count_lbl.text(), "No matching rows")
        table.set_search("")
        self.assertEqual(updates, [2, 0, 3])

    def test_metric_rows_fill_width_and_fit_wrapped_labels(self):
        panel = QWidget()
        self.addCleanup(panel.close)
        layout = MetricLayout(panel)
        cards = [KpiCard("Slow cases ending with O_Cancelled", "31,220",
                         "A long supporting description that needs room to wrap across several lines.")
                 for _ in range(5)]
        for card in cards:
            layout.addWidget(card)
        panel.show()
        for width in (1096, 600):
            panel.resize(width, 500)
            QTest.qWait(15)
            rows = {}
            for card in cards:
                rows.setdefault(card.y(), []).append(card)
                for label in (card.title_lbl, card.value_lbl, card.sub_lbl):
                    self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()))
            self.assertEqual(len(rows), 1 if width > 900 else 2)
            for row in rows.values():
                self.assertEqual(row[0].x(), 0)
                self.assertEqual(row[-1].geometry().right() + 1, width)
                self.assertEqual(len({card.height() for card in row}), 1)
                self.assertLessEqual(max(card.width() for card in row) - min(card.width() for card in row), 1)

    def test_empty_states_and_normal_desktop_height(self):
        win = MainWindow()
        self.addCleanup(win.close)
        win.resize(1366, 768)
        win.show()

        def check_viewport():
            for index in (1, 4):
                win.tabs.setCurrentIndex(index)
                QTest.qWait(20)
                page = win.tabs.currentWidget()
                scroll = page.findChild(QScrollArea, options=Qt.FindDirectChildrenOnly)
                self.assertEqual(scroll.verticalScrollBar().maximum(), 0)

        self.assertEqual(win.ov_cases_table.empty_state.heading.text(), "No event log loaded")
        self.assertFalse(win.ov_cases_table.export_btn.isEnabled())
        self.assertFalse(win.disc_fit_btn.isEnabled())
        check_viewport()
        win.populate_from_bundle(replace(self.fixture))
        check_viewport()
        table = win.ov_cases_table
        self.assertIs(table._body.currentWidget(), table.table)
        self.assertFalse(table.inspect_btn.isEnabled())
        table.table.selectRow(0)
        self.assertTrue(table.inspect_btn.isEnabled())
        table.set_search("no result for this text")
        self.assertIs(table._body.currentWidget(), table.empty_state)
        self.assertEqual(table.empty_state.heading.text(), "No matching rows")
        self.assertFalse(table.inspect_btn.isEnabled())
        table.set_search("")
        self.assertIs(table._body.currentWidget(), table.table)

    def test_compact_timestamp_keeps_precise_sort_search_and_tooltip(self):
        table = SearchableTableWidget("Trace")
        self.addCleanup(table.close)
        values = ["2016-01-01 09:51:15.304000+00:00", "2016-01-01 09:51:15.104000+00:00"]
        table.set_dataframe(pd.DataFrame({"timestamp": values}))
        table.table.sortByColumn(0, Qt.AscendingOrder)
        first = table.proxy.index(0, 0)
        self.assertEqual(first.data(), "01 Jan 2016, 09:51:15")
        self.assertEqual(first.data(Qt.ToolTipRole), values[1])
        table.set_search(".304000")
        self.assertEqual(table.proxy.rowCount(), 1)
        self.assertEqual(table.model.dataframe()["timestamp"].tolist(), values)

    def test_explorer_search_checks_case_ids_and_inspect_selects_exact_row(self):
        win = self.window
        cases = win.explorer_cases_table
        win.tabs.setCurrentIndex(5)
        cases.set_search("O_Accepted")
        self.assertEqual(cases.proxy.rowCount(), 0)
        self.assertIsNone(win._displayed_case_id)
        self.assertTrue(win.explorer_trace_table.model.dataframe().empty)

        cases.set_search("CASE_0")
        case_id = "CASE_04_BOTH_ACCEPT_REFUSE"
        win.open_case_in_explorer(case_id)
        self.assertEqual(cases.search_input.text(), "CASE_0")
        self.assertEqual(cases.get_selected_case_id(allow_first=False), case_id)
        self.assertEqual(win._displayed_case_id, case_id)
        trace = win.explorer_trace_table.model.dataframe()
        win.explorer_highlight_combo.setCurrentText("O_Accepted")
        self.assertIs(win.explorer_trace_table.model.dataframe(), trace)

        cases.set_search("CASE_02")
        win.open_case_in_explorer(case_id)
        self.assertEqual(cases.search_input.text(), "")
        self.assertEqual(cases.get_selected_case_id(allow_first=False), case_id)
        cases.table.clearSelection()
        self.assertTrue(win.explorer_trace_table.model.dataframe().empty)
        self.assertIsNone(win._displayed_case_id)

    def test_inspect_rework_renders_green_trace_rows_in_both_themes(self):
        win = self.window
        win.resize(1380, 860)
        win.show()
        win.tabs.setCurrentIndex(2)
        source = win.rw_cases_table
        source.set_search("CASE_07_FRAUD_SAME_RES")
        source.table.selectRow(0)
        self.assertTrue(source.inspect_btn.isEnabled())
        source.inspect_btn.click()
        QTest.qWait(20)

        trace = win.explorer_trace_table
        self.assertEqual(win._displayed_case_id, "CASE_07_FRAUD_SAME_RES")
        frame = trace.model.dataframe()
        matching_rows = frame.index[frame["activity"].str.contains("fraud", case=False)]
        self.assertTrue(len(matching_rows))
        index = trace.proxy.mapFromSource(trace.model.index(int(matching_rows[0]), 0))
        trace.table.scrollTo(index, QAbstractItemView.PositionAtCenter)
        for theme, expected in (("dark", "#064e3b"), ("light", "#d1fae5")):
            with self.subTest(theme=theme):
                if win._theme_name != theme:
                    win.theme_btn.click()
                trace.table.clearSelection()
                for selected in (False, True):
                    if selected:
                        trace.table.selectRow(index.row())
                    QTest.qWait(15)
                    cell = trace.table.visualRect(index)
                    snapshot = trace.table.viewport().grab()
                    scale = snapshot.devicePixelRatio()
                    point = (round((cell.left() + 8) * scale), round(cell.center().y() * scale))
                    self.assertEqual(snapshot.toImage().pixelColor(*point).name(), expected)

    def test_duration_job_reuses_histogram_and_artists(self):
        win = self.window
        gui_thread = threading.get_ident()
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        worker_threads = []
        win.tabs.setCurrentWidget(win.duration_tab)
        threshold_line = win._threshold_line
        histogram = win._duration_histogram
        bar = win._prevalence_bars["slow_case_pct"][0]

        def compute(df, case_stats, threshold):
            worker_threads.append(threading.get_ident())
            started.set()
            if not release.wait(4):
                raise TimeoutError("Test did not release duration worker")
            return analyze_fast_slow(df, case_stats, threshold)

        with patch("bpic17_app.gui.analyze_fast_slow", side_effect=compute):
            try:
                win.threshold_spin.setValue(8.25)
                win.recalc_fs_btn.click()
                self.until(started.is_set)
                self.assertEqual(win.bundle.fast_slow["threshold_days"], 45.0)
                self.assertIn("Calculating", win._filter_status_labels["duration"].text())
            finally:
                release.set()
            self.until(win._workers_idle)
        self.assertNotEqual(worker_threads[0], gui_thread)
        self.assertIs(win._duration_histogram, histogram)
        self.assertIs(win._threshold_line, threshold_line)
        self.assertIs(win._prevalence_bars["slow_case_pct"][0], bar)
        self.assertEqual(list(threshold_line.get_xdata()), [8.25, 8.25])
        self.assertIn("8.25", win.cfs_slow.sub_lbl.text())
        self.assertIn("8.25", win._threshold_legend.get_text())
        self.assertEqual(win.bundle.fast_slow["threshold_days"], 8.25)
        assert_frame_equal(
            win.fs_slow_cases_table.model.dataframe(),
            win.bundle.fast_slow["slow_cases_table"].reset_index(drop=True),
        )

    def test_reload_preserves_drafts_applied_results_and_searches_then_reset_restores_defaults(self):
        win = self.window
        refreshed = replace(self.fixture)
        win.out_mode_combo.setCurrentIndex(win.out_mode_combo.findData("ends_with"))
        win.out_activity_combo.setCurrentText("O_Cancelled")
        win.apply_outcome_filter()
        win.out_activity_combo.setCurrentText("O_Refused")
        win.rw_scope_combo.setCurrentIndex(1)
        win.rw_exclude_empty_chk.setChecked(False)
        win.seq_rel_combo.setCurrentIndex(win.seq_rel_combo.findData("directly_follows"))
        win.disc_algo_combo.setCurrentIndex(win.disc_algo_combo.findData("dfg_performance"))
        win.disc_variants_spin.setValue(5)
        win.explorer_cases_table.set_search("CASE_02")
        selected_case = win._displayed_case_id
        win.out_cases_table.set_search("CASE_03")
        win.tabs.setCurrentWidget(win.duration_tab)
        win.threshold_spin.setValue(8.25)
        win.recalc_fs_btn.click()
        self.until(win._workers_idle)
        win.threshold_spin.setValue(10.75)

        with patch("bpic17_app.gui.run_full_analysis", return_value=refreshed) as import_log:
            win.rerun_btn.click()
            self.until(win._workers_idle)
            self.assertIs(win.bundle, refreshed)
            self.assertEqual(win.out_activity_combo.currentText(), "O_Refused")
            self.assertEqual(win.current_outcome_result["activity"], "O_Cancelled")
            self.assertIn("Settings edited", win._filter_status_labels["outcome"].text())
            self.assertEqual(win.rw_scope_combo.currentIndex(), 1)
            self.assertFalse(win.rw_exclude_empty_chk.isChecked())
            self.assertEqual(win.seq_rel_combo.currentData(), "directly_follows")
            self.assertEqual(win.disc_algo_combo.currentData(), "dfg_performance")
            self.assertEqual(win.disc_variants_spin.value(), 5)
            self.assertEqual(win.explorer_cases_table.search_input.text(), "CASE_02")
            self.assertEqual(win.out_cases_table.search_input.text(), "CASE_03")
            self.assertEqual(win._displayed_case_id, selected_case)
            self.assertEqual(win.threshold_spin.value(), 10.75)
            self.assertEqual(win.bundle.fast_slow["threshold_days"], 8.25)
            self.assertIn("Settings edited", win._filter_status_labels["duration"].text())
            histogram = win._duration_histogram
            win.reset_filters_btn.click()
            self.until(win._workers_idle)
            import_log.assert_called_once()

        self.assertIs(win.bundle, refreshed)
        self.assertIs(win._duration_histogram, histogram)
        self.assertEqual(win.out_activity_combo.currentText(), "O_Accepted")
        self.assertEqual(win.out_mode_combo.currentData(), "contains")
        self.assertEqual(win.current_outcome_result["activity"], "O_Accepted")
        self.assertEqual(win.rw_scope_combo.currentIndex(), 0)
        self.assertTrue(win.rw_exclude_empty_chk.isChecked())
        self.assertEqual(win.seq_rel_combo.currentData(), "eventually_follows")
        self.assertEqual(win.disc_algo_combo.currentData(), "dfg_frequency")
        self.assertEqual(win.disc_variants_spin.value(), 20)
        self.assertTrue(all(not table.search_input.text() for table in win._search_tables))
        self.assertEqual(win.threshold_spin.value(), 45.0)
        self.assertEqual(list(win._threshold_line.get_xdata()), [45.0, 45.0])
        self.assertEqual(win.bundle.fast_slow["threshold_days"], 45.0)

    def test_failed_reload_keeps_current_view(self):
        win = self.window
        win.explorer_cases_table.set_search("CASE_06")
        selected_case = win._displayed_case_id
        old = win.bundle
        win.threshold_spin.setValue(12.5)
        with (
            patch("bpic17_app.gui.run_full_analysis", side_effect=ValueError("invalid XES")),
            patch.object(QMessageBox, "critical") as error,
        ):
            win.rerun_btn.click()
            self.until(win._workers_idle)
        error.assert_called_once()
        self.assertIs(win.bundle, old)
        self.assertEqual(win.threshold_spin.value(), 12.5)
        self.assertEqual(win.explorer_cases_table.search_input.text(), "CASE_06")
        self.assertEqual(win._displayed_case_id, selected_case)
        self.assertTrue(win.reset_filters_btn.isEnabled())

    def test_reload_prepares_last_discovery_while_preserving_edited_controls(self):
        win = self.window
        win.tabs.setCurrentWidget(win.discovery_tab)
        self.until(win._workers_idle)
        win.disc_algo_combo.setCurrentIndex(win.disc_algo_combo.findData("dfg_performance"))
        win.disc_variants_spin.setValue(4)
        win.disc_run_btn.click()
        self.until(win._workers_idle)
        applied = win._applied_discovery.parameters
        win.disc_algo_combo.setCurrentIndex(win.disc_algo_combo.findData("alpha"))
        win.disc_variants_spin.setValue(6)
        refreshed = replace(self.fixture)
        with patch("bpic17_app.gui.run_full_analysis", return_value=refreshed):
            win.rerun_btn.click()
            self.until(win._workers_idle)
        self.assertIs(win.bundle, refreshed)
        self.assertEqual(win.disc_algo_combo.currentData(), "alpha")
        self.assertEqual(win.disc_variants_spin.value(), 6)
        self.assertEqual(win._applied_discovery.parameters, applied)
        self.assertIn("Settings edited", win.disc_status_lbl.text())

    def test_large_graph_build_is_staged_and_keyboard_inspect_and_fit_work(self):
        view = ProcessGraphView()
        view.resize(720, 500)
        view.show()
        self.addCleanup(view.close)
        nodes = [
            GraphNode(str(i), f"Node {i}", "activity", x=(i % 32) * 150, y=(i // 32) * 90)
            for i in range(660)
        ]
        edges = [GraphEdge(str(i), str(i + 1), label="1") for i in range(len(nodes) - 1)]
        result = DiscoveryResult("dfg_frequency", nodes, edges, pd.DataFrame())

        view.render_discovery(result)
        self.assertTrue(view.is_building)
        self.assertEqual(view.scene().items(), [])
        view._build_batch()
        self.assertEqual(len(view.scene().items()), view.BATCH_SIZE)
        replacement = DiscoveryResult("dfg_frequency", [nodes[0]], [], pd.DataFrame())
        view.render_discovery(replacement)
        QTest.qWait(10)
        self.assertFalse(view.is_building)
        self.assertEqual(len(view.scene().items()), 1)

        view.render_discovery(result)
        self.until(lambda: not view.is_building)
        self.assertEqual(len(view.scene().items()), len(nodes) + len(edges))
        inspected = []
        view.item_inspected.connect(inspected.append)
        QTest.keyClick(view, Qt.Key_N)
        self.assertEqual(inspected[-1], "Node 0")
        zoom = view.transform().m11()
        QTest.keyClick(view, Qt.Key_Plus)
        self.assertGreater(view.transform().m11(), zoom)
        item = next(item for item in view.scene().selectedItems() if item.toolTip() == "Node 0")
        moved = QPointF(-600, -600)
        item.setPos(moved)
        QTest.keyClick(view, Qt.Key_0)
        self.assertTrue(view.sceneRect().contains(moved))

    def test_narrow_window_wraps_controls_and_switches_splitters(self):
        win = self.window
        win.resize(760, 900)
        win.show()
        win.tabs.setCurrentIndex(3)
        self.until(lambda: all(s.orientation() == Qt.Vertical for s in win._adaptive_splitters))
        self.assertLessEqual(win.width(), 800)
        self.assertEqual(win.seq_rel_combo.accessibleName(), "Relation")
        self.assertTrue(any(label.buddy() is win.seq_rel_combo for label in win.findChildren(QLabel)))
        win.seq_first_combo.setFocus()
        QTest.keyClick(win.seq_first_combo, Qt.Key_Tab)
        self.assertIs(win.focusWidget(), win.seq_swap_btn)
        controls = win.seq_first_combo.parentWidget().parentWidget()
        self.assertLessEqual(win.seq_apply_btn.geometry().right(), controls.width())
        win.resize(1380, 900)
        self.until(lambda: all(s.orientation() == Qt.Horizontal for s in win._adaptive_splitters))
