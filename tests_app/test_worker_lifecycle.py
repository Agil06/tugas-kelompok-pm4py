"""Small offscreen checks of the import and discovery lifecycle."""

import os
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pandas as pd

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bpic17_app.analyzer import (
    filter_by_activity_rule,
    filter_rework_and_resource,
    get_case_trace,
    run_full_analysis,
)
from bpic17_app.discovery import DiscoveryResult, GraphNode, discover_process_model
from bpic17_app.gui import AnalysisWorker, DiscoveryWorker, FilterWorker, MainWindow


def model(name):
    return DiscoveryResult(
        algorithm="dfg_frequency",
        nodes=[GraphNode(name, name, "activity")],
        edges=[],
        table_df=pd.DataFrame({"dataset": [name]}),
        kpis=[(name, "1", "") for _ in range(4)],
    )


class TestWorkerLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        bundle = run_full_analysis(str(Path(__file__).with_name("synthetic_edge_cases.xes")))
        cls.datasets = {}
        for name in ("A.xes", "B.xes"):
            df = bundle.df.copy()
            df.attrs["test_dataset"] = name
            cls.datasets[name] = replace(
                bundle,
                file_path=name,
                file_name=name,
                df=df,
                validation={**bundle.validation, "file_path": name, "file_name": name},
            )

    def setUp(self):
        self.window = MainWindow()
        self.gates = []
        dialog = patch.object(QMessageBox, "critical")
        self.critical = dialog.start()
        self.addCleanup(dialog.stop)

    def tearDown(self):
        for gate in self.gates:
            gate.set()
        self.window.close()
        self.until(self.jobs_idle)
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def jobs_idle(self):
        return self.window._workers_idle()

    def until(self, predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(5)
        self.assertTrue(predicate(), "Timed out waiting for a Qt state transition")

    def gate(self):
        event = threading.Event()
        self.gates.append(event)
        return event

    def dataset_a(self):
        self.window.populate_from_bundle(self.datasets["A.xes"])

    def open_discovery(self):
        self.window.tabs.setCurrentWidget(self.window.discovery_tab)

    def assert_workers_released(self):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual(self.window.findChildren(AnalysisWorker), [])
        self.assertEqual(self.window.findChildren(DiscoveryWorker), [])
        self.assertEqual(self.window.findChildren(FilterWorker), [])

    def test_fixture_import_and_initial_discovery_use_real_workers(self):
        path = Path(__file__).with_name("synthetic_edge_cases.xes")
        self.window.start_analysis(str(path))
        self.until(self.jobs_idle)
        self.assertEqual(self.window.bundle.overview["total_cases"], 10)
        self.assertIsNone(self.window._applied_discovery)
        self.open_discovery()
        self.until(self.jobs_idle)
        self.assertEqual(self.window._applied_discovery.file_path, str(path.resolve()))
        self.assertFalse(self.window.disc_table.model.dataframe().empty)
        self.assert_workers_released()

    def test_import_defers_mining_and_reuses_matching_presets(self):
        gui_thread = threading.get_ident()
        worker_threads = []

        def discover(df, *parameters):
            worker_threads.append(threading.get_ident())
            return discover_process_model(df, *parameters)

        def discover_dfg(df):
            df["worker_only"] = 1
            return {("A", "B"): 1}, {"A": 1}, {"B": 1}

        with (
            patch("bpic17_app.gui.run_full_analysis", return_value=self.datasets["A.xes"]),
            patch("bpic17_app.gui.discover_process_model", side_effect=discover) as miner,
            patch("bpic17_app.discovery.pm4py.discover_dfg", side_effect=discover_dfg),
            patch("bpic17_app.gui.filter_by_activity_rule") as outcome,
            patch("bpic17_app.gui.filter_rework_and_resource") as rework,
            patch("bpic17_app.gui.filter_sequence_relation") as sequence,
        ):
            self.window.start_analysis("A.xes")
            self.until(self.jobs_idle)
            self.assertIn("A.xes", self.window.file_lbl.text())
            self.assertEqual(self.window.progress_bar.value(), 100)
            miner.assert_not_called()
            outcome.assert_not_called()
            rework.assert_not_called()
            sequence.assert_not_called()
            self.assertIn(
                "matching_occurrences", self.window.rw_cases_table.model.dataframe().columns
            )
            self.assertEqual(len(self.window.fs_fig.axes), 0)
            self.window.tabs.setCurrentWidget(self.window.duration_tab)
            self.assertEqual(len(self.window.fs_fig.axes), 2)

            self.open_discovery()
            self.until(self.jobs_idle)
            miner.assert_called_once()
            self.assertNotEqual(worker_threads, [gui_thread])
            self.assertNotIn("worker_only", self.window.bundle.df.columns)
            self.assertEqual(self.window._applied_discovery.file_path, "A.xes")
            self.assert_workers_released()

    def test_old_dataset_cannot_replace_new_during_discovery(self):
        started = threading.Event()
        release = self.gate()

        def discover(df, *parameters):
            name = df.attrs["test_dataset"]
            if name == "A.xes":
                started.set()
                if not release.wait(4):
                    raise TimeoutError("A discovery did not receive release signal")
            return model(name)

        with (
            patch("bpic17_app.gui.run_full_analysis", return_value=self.datasets["B.xes"]),
            patch("bpic17_app.gui.discover_process_model", side_effect=discover) as miner,
        ):
            self.dataset_a()
            self.open_discovery()
            self.until(started.is_set)
            self.window.start_analysis("B.xes")
            self.until(lambda: self.window.bundle.file_name == "B.xes")
            self.assertIsNone(self.window._applied_discovery)
            self.assertIsNotNone(self.window._pending_discovery)
            self.assertTrue(self.window.disc_table.model.dataframe().empty)
            release.set()
            self.until(self.jobs_idle)
            self.assertEqual(miner.call_count, 2)
            self.assertEqual(self.window._applied_discovery.file_path, "B.xes")
            self.assertEqual(self.window.disc_table.model.dataframe()["dataset"].tolist(), ["B.xes"])
            self.assert_workers_released()

    def test_settings_edit_supersedes_even_a_queued_completion(self):
        with patch("bpic17_app.gui.discover_process_model", return_value=model("A.xes")):
            self.dataset_a()
            self.open_discovery()
            worker = self.window.discovery_worker
            deadline = time.monotonic() + 4
            # Let the worker finish without delivering its queued GUI callback.
            while not worker.isFinished() and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertTrue(worker.isFinished())
            self.assertIsNotNone(worker.result)
            spin = self.window.disc_variants_spin
            original = spin.value()
            spin.setValue(original + 1)
            spin.setValue(original)
            self.until(self.jobs_idle)
            self.assertIsNone(self.window._applied_discovery)
            self.assertIn("Settings edited", self.window.disc_status_lbl.text())
            self.window.run_discovery_async()
            self.until(self.jobs_idle)
            self.assertEqual(self.window._applied_discovery.parameters.top_k_variants, original)
            spin.setValue(original + 2)
            self.assertIn(f"Top variants {original}", self.window.disc_status_lbl.text())
            self.assertIn("Settings edited", self.window.disc_status_lbl.text())
            self.assert_workers_released()

    def test_failed_import_preserves_active_dataset_and_restores_actions(self):
        self.dataset_a()
        with patch("bpic17_app.gui.run_full_analysis", side_effect=ValueError("invalid XES")):
            self.window.start_analysis("B.xes")
            self.assertFalse(self.window.open_btn.isEnabled())
            self.assertFalse(self.window.open_act.isEnabled())
            self.assertFalse(self.window.export_summary_btn.isEnabled())
            self.assertFalse(self.window.export_all_act.isEnabled())
            self.assertIn("A.xes", self.window.file_lbl.text())
            self.until(self.jobs_idle)
        self.assertIs(self.window.bundle, self.datasets["A.xes"])
        self.assertIn("A.xes", self.window.file_lbl.text())
        self.assertIn("B.xes", self.window.status_lbl.text())
        self.assertTrue(self.window.open_btn.isEnabled())
        self.assertTrue(self.window.open_act.isEnabled())
        self.assertTrue(self.window.export_summary_btn.isEnabled())
        self.assertTrue(self.window.export_all_act.isEnabled())
        self.critical.assert_called_once()
        self.assert_workers_released()

    def test_resource_exclusion_control_applies_only_to_same_resource(self):
        self.dataset_a()
        self.assertFalse(self.window.rw_exclude_empty_chk.isEnabled())
        self.assertIn("Case counts include unidentified", self.window.rw_card_resources.sub_lbl.text())
        self.window.rw_scope_combo.setCurrentIndex(1)
        self.assertTrue(self.window.rw_exclude_empty_chk.isEnabled())
        self.window.apply_rework_filter()
        self.assertIn("Excluding unidentified", self.window.rw_card_resources.sub_lbl.text())
        self.window.rw_scope_combo.setCurrentIndex(0)
        self.assertFalse(self.window.rw_exclude_empty_chk.isEnabled())

    def test_empty_discovery_clears_all_previous_metrics_and_graph(self):
        empty = DiscoveryResult(
            "dfg_frequency", [], [], pd.DataFrame(), [("Cases Used", "0", "")]
        )
        with patch(
            "bpic17_app.gui.discover_process_model", side_effect=[model("A.xes"), empty]
        ):
            self.dataset_a()
            self.open_discovery()
            self.until(self.jobs_idle)
            self.assertFalse(self.window.disc_table.model.dataframe().empty)
            self.window.run_discovery_async()
            self.until(self.jobs_idle)
        self.assertEqual(
            [card.value_lbl.text() for card in self.window.disc_kpis], ["0", "—", "—", "—"]
        )
        self.assertTrue(self.window.disc_table.model.dataframe().empty)
        self.assertEqual(self.window.disc_graph_view.scene().items(), [])
        self.assertIn("No model", self.window.disc_status_lbl.text())
        self.assert_workers_released()

    def test_close_waits_for_both_workers_without_publishing_results(self):
        mining_started = threading.Event()
        import_started = threading.Event()
        release_mining, release_import = self.gate(), self.gate()

        def discover(df, *parameters):
            mining_started.set()
            if not release_mining.wait(4):
                raise TimeoutError("Discovery did not receive release signal")
            return model("A.xes")

        def load(file_path, progress_cb):
            import_started.set()
            if not release_import.wait(4):
                raise TimeoutError("Import did not receive release signal")
            progress_cb("Reading XES…", 45)
            return self.datasets[file_path]

        with (
            patch("bpic17_app.gui.discover_process_model", side_effect=discover),
            patch("bpic17_app.gui.run_full_analysis", side_effect=load),
        ):
            self.window.show()
            self.dataset_a()
            self.open_discovery()
            self.until(mining_started.is_set)
            self.window.start_analysis("B.xes")
            self.until(import_started.is_set)
            self.assertFalse(self.window.close())
            self.assertTrue(self.window.isVisible())
            self.assertTrue(self.window.worker.isInterruptionRequested())
            self.assertTrue(self.window.discovery_worker.isInterruptionRequested())
            release_import.set()
            self.until(lambda: self.window.worker is None)
            self.assertTrue(self.window.isVisible())
            release_mining.set()
            self.until(self.jobs_idle)
        self.assertFalse(self.window.isVisible())
        self.assertIs(self.window.bundle, self.datasets["A.xes"])
        self.assertIsNone(self.window._applied_discovery)
        self.critical.assert_not_called()
        self.assert_workers_released()

    def test_discovery_failure_keeps_previous_result_and_allows_retry(self):
        with patch(
            "bpic17_app.gui.discover_process_model",
            side_effect=[model("A.xes"), ValueError("invalid model"), model("A.xes")],
        ):
            self.dataset_a()
            self.open_discovery()
            self.until(self.jobs_idle)
            applied = self.window._applied_discovery
            self.window.run_discovery_async()
            self.until(self.jobs_idle)
            self.assertIs(self.window._applied_discovery, applied)
            self.assertIn("Discovery failed: invalid model", self.window.disc_status_lbl.text())
            self.assertTrue(self.window.disc_run_btn.isEnabled())
            self.window.run_discovery_async()
            self.until(self.jobs_idle)
        self.assertNotEqual(self.window._applied_discovery.request_id, applied.request_id)
        self.assertNotIn("Discovery failed", self.window.disc_status_lbl.text())
        self.assert_workers_released()

    def test_filter_worker_coalesces_requests_and_applies_only_latest(self):
        started = threading.Event()
        release = self.gate()
        calls = []
        gui_thread = threading.get_ident()

        def compute(df, stats, activity, mode, lifecycle):
            calls.append((activity, threading.get_ident()))
            if len(calls) == 1:
                started.set()
                if not release.wait(4):
                    raise TimeoutError("Filter did not receive release signal")
            return filter_by_activity_rule(df, stats, activity, mode, lifecycle)

        self.dataset_a()
        combo = self.window.out_activity_combo
        with patch("bpic17_app.gui.filter_by_activity_rule", side_effect=compute):
            combo.setCurrentText("A_Create Application")
            self.window.apply_outcome_filter()
            self.until(started.is_set)
            self.assertEqual(self.window.current_outcome_result["activity"], "O_Accepted")
            for activity in ("W_Call after offers", "O_Cancelled"):
                combo.setCurrentText(activity)
                self.window.apply_outcome_filter()
            release.set()
            self.until(self.jobs_idle)
        self.assertEqual([activity for activity, _ in calls], ["A_Create Application", "O_Cancelled"])
        self.assertTrue(all(thread != gui_thread for _, thread in calls))
        self.assertEqual(self.window.current_outcome_result["activity"], "O_Cancelled")
        self.assert_workers_released()

    def test_old_filter_result_cannot_replace_new_dataset(self):
        started = threading.Event()
        release = self.gate()

        def compute(df, stats, *parameters):
            started.set()
            if not release.wait(4):
                raise TimeoutError("Filter did not receive release signal")
            return filter_by_activity_rule(df, stats, *parameters)

        self.dataset_a()
        with (
            patch("bpic17_app.gui.filter_by_activity_rule", side_effect=compute),
            patch("bpic17_app.gui.run_full_analysis", return_value=self.datasets["B.xes"]),
        ):
            self.window.out_activity_combo.setCurrentText("O_Cancelled")
            self.window.apply_outcome_filter()
            self.until(started.is_set)
            self.window.start_analysis("B.xes")
            self.until(lambda: self.window.bundle.file_name == "B.xes")
            release.set()
            self.until(self.jobs_idle)
        self.assertIs(self.window.current_outcome_result, self.datasets["B.xes"].ex_11_7["accepted_filter"])
        self.assert_workers_released()

    def test_filter_failure_restores_action_and_allows_retry(self):
        self.dataset_a()
        self.window.rw_min_spin.setValue(3)
        with patch("bpic17_app.gui.filter_rework_and_resource", side_effect=RuntimeError("filter failed")):
            self.window.apply_rework_filter()
            self.until(self.jobs_idle)
        self.critical.assert_called_once()
        self.assertIn("filter failed", self.critical.call_args.args)
        self.assertEqual(self.window.rw_apply_btn.text(), "Apply Filter")
        self.assertTrue(self.window.rw_apply_btn.isEnabled())
        self.window.apply_rework_filter()
        self.until(self.jobs_idle)
        expected = filter_rework_and_resource(
            self.window.bundle.df, self.window.bundle.case_stats,
            self.window.rw_activity_combo.currentText(), "complete", 3,
        )
        self.assertEqual(len(self.window.rw_cases_table.model.dataframe()), expected["case_count"])
        self.assert_workers_released()

    def test_close_waits_for_active_filter(self):
        started = threading.Event()
        release = self.gate()

        def compute(df, stats, *parameters):
            started.set()
            if not release.wait(4):
                raise TimeoutError("Filter did not receive release signal")
            return filter_by_activity_rule(df, stats, *parameters)

        self.window.show()
        self.dataset_a()
        with patch("bpic17_app.gui.filter_by_activity_rule", side_effect=compute):
            self.window.out_activity_combo.setCurrentText("O_Cancelled")
            self.window.apply_outcome_filter()
            self.until(started.is_set)
            self.assertFalse(self.window.close())
            self.assertTrue(self.window.filter_worker.isInterruptionRequested())
            self.assertTrue(self.window.isVisible())
            release.set()
            self.until(self.jobs_idle)
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.window.current_outcome_result["activity"], "O_Accepted")
        self.assert_workers_released()

    def test_other_outcome_presets_are_reused_with_matching_settings(self):
        self.dataset_a()
        presets = self.window.bundle.ex_11_7["outcome_filters"]
        with patch("bpic17_app.gui.filter_by_activity_rule") as compute:
            self.window.out_activity_combo.setCurrentText("O_Refused")
            self.window.apply_outcome_filter()
            self.assertIs(self.window.current_outcome_result, presets[1])
            self.window.out_activity_combo.setCurrentText("O_Cancelled")
            self.window.out_mode_combo.setCurrentIndex(
                self.window.out_mode_combo.findData("ends_with")
            )
            self.window.apply_outcome_filter()
            self.assertIs(self.window.current_outcome_result, presets[2])
            compute.assert_not_called()

    def test_case_index_and_highlights_are_scoped_to_displayed_dataset(self):
        self.dataset_a()
        a = self.datasets["A.xes"]
        case_id = a.case_stats.iloc[0]["case_id"]
        with patch("bpic17_app.gui.get_case_trace", wraps=get_case_trace) as trace_lookup:
            self.window.open_case_in_explorer(case_id)
            self.window.explorer_highlight_combo.setCurrentText("O_Accepted")
            trace_lookup.assert_not_called()
            pd.testing.assert_frame_equal(
                self.window.explorer_trace_table.model.dataframe(), get_case_trace(a.df, case_id),
            )

            b = self.datasets["B.xes"]
            df = b.df.copy()
            column = df.columns.get_loc("concept:name")
            df.iloc[b.case_offsets[case_id].start, column] = "New dataset marker"
            self.window.populate_from_bundle(replace(b, df=df))
            self.window.open_case_in_explorer(case_id)
            trace_lookup.assert_called_once()
            self.assertIs(trace_lookup.call_args.kwargs["case_index"], b.case_offsets)
            self.assertEqual(
                self.window.explorer_trace_table.model.dataframe().iloc[0]["activity"],
                "New dataset marker",
            )
