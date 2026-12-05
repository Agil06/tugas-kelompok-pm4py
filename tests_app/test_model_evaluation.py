"""Regression coverage for discovery input, marking, and independent evaluation."""

import os
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pm4py
from pm4py.objects.petri_net.obj import Marking, PetriNet
from pm4py.objects.petri_net.utils.petri_utils import add_arc_from_to
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QComboBox

from bpic17_app.analyzer import run_full_analysis
from bpic17_app.discovery import _petri_net_to_graph, discover_process_model
from bpic17_app.evaluation import DiscoveredPetriNet, EvaluationResult, bounded_soundness, evaluate_petri_net
from bpic17_app.gui import MainWindow


class TestModelEvaluation(unittest.TestCase):
    def setUp(self):
        self.log = pd.DataFrame({
            "case:concept:name": ["1", "1"],
            "concept:name": ["A", "B"],
            "time:timestamp": pd.to_datetime(["2020-01-01", "2020-01-02"], utc=True),
        })

    def test_both_discovered_models_retain_the_input_and_evaluate(self):
        for algorithm in ("alpha", "inductive_petri"):
            with self.subTest(algorithm=algorithm):
                result = discover_process_model(
                    self.log, algorithm=algorithm, lifecycle="All", top_k_variants=0,
                    noise_threshold=0,
                )
                model = result.petri_net
                self.assertEqual((model.cases, model.events, model.activities), (1, 2, 2))
                pd.testing.assert_frame_equal(model.log, self.log)
                self.assertGreaterEqual(model.discovery_seconds, 0)
                evaluation = evaluate_petri_net(model)
                self.assertIs(evaluation.model, model)
                self.assertEqual(evaluation.metrics["Soundness"].status, "Sound")
                for name in ("Fitness", "Precision", "Generalization", "Simplicity"):
                    self.assertEqual(evaluation.metrics[name].status, "OK", name)

    def test_unsound_net_can_still_evaluate_independent_metrics(self):
        net = PetriNet("disconnected")
        start, end = PetriNet.Place("start"), PetriNet.Place("end")
        transition = PetriNet.Transition("a", "A")
        net.places.update((start, end))
        net.transitions.add(transition)
        add_arc_from_to(start, transition, net)
        model = DiscoveredPetriNet(net, Marking({start: 1}), Marking({end: 1}), self.log,
                                   "alpha", "All", 0, None, 1, 2, 2, pm4py.__version__, 0)
        results = evaluate_petri_net(model)
        self.assertEqual(results.metrics["Soundness"].status, "Not Sound")
        self.assertEqual(results.metrics["Simplicity"].status, "OK")

    def test_soundness_process_returns_status_and_recovers_from_a_deadline(self):
        model = discover_process_model(self.log, algorithm="alpha", lifecycle="All").petri_net
        petri = (model.net, model.initial, model.final)
        timed_out = evaluate_petri_net(
            model, soundness=lambda *args: bounded_soundness(*args, timeout=0),
        )
        self.assertEqual(timed_out.metrics["Soundness"].status, "N/A")
        self.assertIn("time limit", timed_out.metrics["Soundness"].detail)
        self.assertEqual(timed_out.metrics["Fitness"].status, "OK")
        completed = bounded_soundness(*petri, timeout=120)
        self.assertEqual(completed.status, "Sound", completed.detail)

    def test_failures_do_not_relabel_zero_or_discard_successful_metrics(self):
        model = discover_process_model(self.log, algorithm="alpha", lifecycle="All").petri_net
        with (
            patch.object(
                pm4py, "check_soundness",
                return_value=(False, {"diagnostic_messages": ["test diagnostic"]}),
            ),
            patch.object(pm4py, "fitness_token_based_replay",
                         return_value={"log_fitness": 0.0, "average_trace_fitness": 1.0}) as fitness,
            patch.object(pm4py, "precision_token_based_replay", side_effect=ValueError("replay failed")),
        ):
            result = evaluate_petri_net(model)
        self.assertEqual(result.metrics["Soundness"].status, "Not Sound")
        self.assertIn("test diagnostic", result.metrics["Soundness"].detail)
        self.assertEqual(result.metrics["Fitness"].value, 0.0)
        self.assertIs(fitness.call_args.args[0], model.log)
        self.assertEqual(result.metrics["Precision"].status, "N/A")
        self.assertIn("replay failed", result.metrics["Precision"].detail)
        self.assertEqual(result.metrics["Simplicity"].status, "OK")

    def test_markings_keep_both_counts_for_the_same_place(self):
        net = PetriNet("multiple tokens")
        place = PetriNet.Place("p")
        net.places.add(place)
        nodes, _, rows = _petri_net_to_graph(
            net, Marking({place: 2}), Marking({place: 3}), include_element_rows=True,
        )
        self.assertEqual((nodes[0].initial_tokens, nodes[0].final_tokens), (2, 3))
        self.assertEqual((rows[0]["initial_tokens"], rows[0]["final_tokens"]), (2, 3))


class TestProjectWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.path = Path(__file__).with_name("synthetic_edge_cases.xes")

    def wait_for(self, predicate):
        deadline = time.monotonic() + 8
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.015)
        self.assertTrue(predicate())

    def test_presets_apply_required_parameters_and_keep_evidence(self):
        win = MainWindow()
        self.addCleanup(win.close)
        win.populate_from_bundle(run_full_analysis(str(self.path)))
        self.assertIn("11.7 A", win.ov_card_cases.title_lbl.text())
        self.assertIn("11.7 B", win.ov_card_mean_ct.title_lbl.text())
        for page, exercise, tab, expected in (
            (1, "11.7 C", "outcome", ("O_Accepted", "contains", "All")),
            (1, "11.7 D", "outcome", ("O_Refused", "contains", "All")),
            (1, "11.7 E", "outcome", ("O_Cancelled", "ends_with", "All")),
            (2, "11.15", "rework", ("W_Assess potential fraud", "complete", 2, False, True)),
            (2, "11.18", "rework", ("W_Assess potential fraud", "complete", 2, True, True)),
            (3, "11.22", "sequence", ("O_Cancelled", "O_Accepted", "eventually_follows", "All")),
        ):
            picker = next(combo for combo in win.tabs.widget(page).findChildren(QComboBox)
                          if combo.accessibleName() == "BPIC17 Exercise")
            index = next(i for i in range(1, picker.count()) if picker.itemText(i).startswith(exercise))
            picker.activated.emit(index)
            self.wait_for(win._workers_idle)
            self.assertEqual(win._applied_filter_settings[tab], expected)
        self.assertGreater(win.seq_witness_table.model.rowCount(), 0)

    def test_new_dataset_discards_evaluation_from_previous_model(self):
        win = MainWindow()
        win.populate_from_bundle(run_full_analysis(str(self.path)))
        win.tabs.setCurrentWidget(win.discovery_tab)
        self.wait_for(win._workers_idle)
        self.assertFalse(win.evaluate_btn.isEnabled())
        win.disc_algo_combo.setCurrentIndex(win.disc_algo_combo.findData("alpha"))
        win.disc_baseline_btn.click()
        win.disc_run_btn.click()
        self.wait_for(win._workers_idle)
        self.assertTrue(win.evaluate_btn.isEnabled())
        model = win._evaluation_model
        release = threading.Event()

        def delayed(model, **kwargs):
            if not release.wait(10):
                raise TimeoutError("Test did not release evaluation")
            return EvaluationResult(model, {}, 0)

        try:
            with patch("bpic17_app.gui.evaluate_petri_net", side_effect=delayed):
                win.evaluate_btn.click()
                self.assertFalse(win.evaluate_btn.isEnabled())
                win.tabs.setCurrentIndex(0)
                win.populate_from_bundle(run_full_analysis(str(self.path)))
                release.set()
                self.wait_for(win._workers_idle)
            self.assertIsNone(win._evaluation_result)
            self.assertIsNot(win._evaluation_model, model)
        finally:
            release.set()
            win.close()
            self.wait_for(win._workers_idle)
