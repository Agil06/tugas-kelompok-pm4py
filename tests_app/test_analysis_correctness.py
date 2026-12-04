"""Regression checks for validated cases, witnesses, and discovery output."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd
from pandas.testing import assert_frame_equal
from pm4py.objects.process_tree.obj import Operator, ProcessTree

from bpic17_app.analyzer import (
    analyze_11_15_and_11_18,
    compute_case_stats,
    filter_by_activity_rule,
    filter_rework_and_resource,
    filter_sequence_relation,
    get_case_trace,
    load_and_validate_xes,
    prepare_dataframe,
)
from bpic17_app.discovery import (
    GraphEdge,
    GraphNode,
    compute_sugiyama_layout,
    discover_process_model,
    prepare_discovery_log,
)


CASE = "case:concept:name"
ACTIVITY = "concept:name"
TIME = "time:timestamp"
LIFECYCLE = "lifecycle:transition"
RESOURCE = "org:resource"


def trace(activities):
    return prepare_dataframe(pd.DataFrame({
        CASE: ["case-1"] * len(activities),
        ACTIVITY: activities,
        TIME: pd.date_range("2024-01-01", periods=len(activities), freq="h", tz="UTC"),
    }))


class TestAnalysisCorrectness(unittest.TestCase):
    def test_grouped_rework_preserves_case_and_event_order(self):
        df = prepare_dataframe(pd.DataFrame({
            CASE: ["b", "b", "b", "a", "a", "c"],
            ACTIVITY: ["A"] * 6,
            TIME: pd.date_range("2024-01-01", periods=6, freq="h", tz="UTC"),
            RESOURCE: [" Z ", "X", "Y", "Q", None, "S"],
            LIFECYCLE: ["start", "complete", "complete", "complete", "complete", "complete"],
        }))
        result = filter_rework_and_resource(df, compute_case_stats(df), "A")
        cases = result["cases_table"]
        self.assertEqual(cases["case_id"].tolist(), ["a", "b"])
        self.assertEqual(cases["all_lifecycle_events"].tolist(), [2, 3])
        self.assertEqual(cases["matching_occurrences"].tolist(), [2, 2])
        self.assertEqual(cases["resources_involved"].tolist(), ["Q, MISSING", "X, Y"])
        self.assertEqual(
            cases.iloc[0]["timestamps"],
            "2024-01-01 03:00:00+00:00 | 2024-01-01 04:00:00+00:00",
        )
        assert_frame_equal(result["evidence_events"], df.iloc[[1, 2, 3, 4]])

    def test_outcome_membership_uses_only_eligible_event_ids(self):
        df = prepare_dataframe(pd.DataFrame({
            CASE: ["case-2", "case-2", "case-1", "case-1"],
            ACTIVITY: ["A", "B", "A", "A"],
            TIME: pd.date_range("2024-01-01", periods=4, freq="h", tz="UTC"),
            LIFECYCLE: ["start", "complete", "start", "complete"],
        }))
        stats = compute_case_stats(df)
        with patch("bpic17_app.analyzer.pm4py.filter_event_attribute_values") as old_filter:
            all_cases = filter_by_activity_rule(df, stats, "A")
            eligible = filter_by_activity_rule(df, stats, "A", lifecycle="complete")
            absent = filter_by_activity_rule(df, stats, "A", "not_contains", "complete")
        old_filter.assert_not_called()
        self.assertEqual(all_cases["cases_table"]["case_id"].tolist(), ["case-2", "case-1"])
        self.assertEqual(eligible["cases_table"]["case_id"].tolist(), ["case-1"])
        self.assertEqual(absent["cases_table"]["case_id"].tolist(), ["case-2"])

    def test_sequence_with_identical_activities_preserves_witness_rules(self):
        df = trace(["A", "X", "A", "A"])
        df[LIFECYCLE] = ["complete", "start", "complete", "complete"]
        stats = compute_case_stats(df)
        direct = filter_sequence_relation(df, stats, "A", "A", "directly_follows", "complete")
        eventual = filter_sequence_relation(df, stats, "A", "A", "eventually_follows", "complete")
        pair = direct["witness_table"].iloc[0]
        self.assertEqual((pair["first_step"], pair["second_step"], pair["events_between"]), (1, 3, 1))
        self.assertEqual((pair["first_activity_count"], pair["second_activity_count"]), (3, 3))
        self.assertEqual(eventual["witness_table"].iloc[0]["second_step"], 4)

    def test_import_excludes_invalid_cases_and_reports_counts(self):
        raw = pd.DataFrame({
            CASE: ["good", "bad-time", "bad-time", "bad-activity", "bad-activity", None, " "],
            ACTIVITY: ["A", "A", "B", "A", "  ", "A", "B"],
            TIME: ["2024-01-01"] * 2 + ["invalid"] + ["2024-01-02"] * 4,
        })
        original = raw.copy()
        fixture_path = Path(__file__).with_name("synthetic_edge_cases.xes")
        with patch("bpic17_app.analyzer.pm4py.read_xes", return_value=raw):
            df, report = load_and_validate_xes(str(fixture_path))

        self.assertEqual(df[CASE].tolist(), ["good"])
        self.assertEqual(report["total_cases"], 1)
        self.assertEqual(report["total_events"], 1)
        self.assertEqual(report["status"], "XES loaded with exclusions")
        self.assertEqual(report["quality"], {
            "input_events": 7,
            "rejected_events": 6,
            "rejected_cases": 2,
            "unassigned_events": 2,
            "invalid_activity_events": 1,
            "invalid_timestamp_events": 1,
            "rejected_case_ids": ("bad-time", "bad-activity"),
        })
        assert_frame_equal(raw, original)

    def test_mixed_timestamps_use_utc_and_keep_source_order_for_ties(self):
        df = prepare_dataframe(pd.DataFrame({
            CASE: ["c", "c", "c", "c"],
            ACTIVITY: ["later", "tie-first", "tie-second", "tie-second"],
            TIME: ["2024-01-01T01:00:00Z", "2024-01-01T07:00:00+07:00",
                   "2024-01-01 00:00:00", "2024-01-01T00:00:00Z"],
        }))
        self.assertEqual(df[ACTIVITY].tolist(), ["tie-first", "tie-second", "tie-second", "later"])
        self.assertEqual(df[TIME].iloc[0], pd.Timestamp("2024-01-01", tz="UTC"))
        self.assertEqual(compute_case_stats(df).iloc[0]["event_count"], 4)
        self.assertEqual(get_case_trace(df, "c").iloc[0]["timestamp"], "2024-01-01 00:00:00+00:00")

    def test_xes_with_missing_event_timestamp_excludes_only_its_case(self):
        xes = """<?xml version="1.0" encoding="UTF-8"?>
<log xes.version="1.0" xmlns="http://www.xes-standard.org/">
  <trace>
    <string key="concept:name" value="keep"/>
    <event><string key="concept:name" value="A"/>
      <date key="time:timestamp" value="2024-01-01T00:00:00Z"/></event>
  </trace>
  <trace>
    <string key="concept:name" value="exclude"/>
    <event><string key="concept:name" value="A"/>
      <date key="time:timestamp" value="2024-01-01T00:00:00Z"/></event>
    <event><string key="concept:name" value="B"/></event>
  </trace>
</log>"""
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "missing_timestamp.xes")
            path.write_text(xes, encoding="utf-8")
            df, report = load_and_validate_xes(str(path))
        self.assertEqual(df[CASE].tolist(), ["keep"])
        self.assertEqual(report["quality"]["rejected_events"], 2)
        self.assertEqual(report["quality"]["rejected_case_ids"], ("exclude",))

    def test_no_valid_cases_raises_with_exclusion_counts(self):
        raw = pd.DataFrame({CASE: ["bad", "bad", None], ACTIVITY: ["A", "", "B"],
                            TIME: ["2024-01-01"] * 3})
        with self.assertRaisesRegex(ValueError, "Excluded 3 events"):
            prepare_dataframe(raw)

    def test_projected_direct_follows_keeps_full_witness_steps_and_valid_counts(self):
        df = trace(["X", "A", "X", "B", "A", "B", "B"])
        df[LIFECYCLE] = ["start", "complete", "start", "complete",
                         "complete", "complete", "start"]
        stats = compute_case_stats(df)
        direct = filter_sequence_relation(df, stats, "A", "B", "directly_follows", "complete")
        full_direct = filter_sequence_relation(df, stats, "A", "B", "directly_follows", "All")
        eventual = filter_sequence_relation(df, stats, "A", "B", "eventually_follows", "complete")

        witness = direct["witness_table"].iloc[0]
        self.assertEqual((witness["first_step"], witness["second_step"], witness["events_between"]),
                         (2, 4, 1))
        self.assertEqual((witness["first_activity_count"], witness["second_activity_count"]), (2, 2))
        full_witness = full_direct["witness_table"].iloc[0]
        self.assertEqual((full_witness["first_step"], full_witness["second_step"]), (5, 6))
        self.assertEqual(eventual["witness_table"].iloc[0]["second_step"], 6)
        self.assertEqual(witness["second_timestamp"], get_case_trace(df, "case-1").iloc[3]["timestamp"])

    def test_resource_exclusion_changes_only_same_resource_scope(self):
        df = prepare_dataframe(pd.DataFrame({
            CASE: ["known"] * 2 + ["blank"] * 2 + ["unknown"] * 2 + ["mixed"] * 2,
            ACTIVITY: ["A"] * 8,
            TIME: pd.date_range("2024-01-01", periods=8, freq="h", tz="UTC"),
            RESOURCE: [" R ", "R", "", None, "UNKNOWN", "UNKNOWN", "R", "S"],
        }))
        stats = compute_case_stats(df)
        any_resource = filter_rework_and_resource(df, stats, "A", lifecycle="All")
        same = filter_rework_and_resource(df, stats, "A", lifecycle="All", same_resource=True)
        including = filter_rework_and_resource(
            df, stats, "A", lifecycle="All", same_resource=True, exclude_empty_resource=False
        )
        absent = filter_rework_and_resource(
            df.drop(columns=RESOURCE), stats, "A", lifecycle="All", same_resource=True
        )

        self.assertEqual((any_resource["case_count"], any_resource["evidence_event_count"]), (4, 8))
        self.assertEqual(any_resource["distinct_resources"], 2)
        self.assertFalse(any_resource["resource_exclusion_applied"])
        self.assertEqual(same["cases_table"]["resource"].tolist(), ["R"])
        self.assertEqual(same["distinct_resources"], 1)
        self.assertEqual(set(including["cases_table"]["case_id"]), {"known", "blank", "unknown"})
        self.assertEqual(including["distinct_resources"], 3)
        self.assertFalse(absent["has_resource"])
        self.assertEqual(absent["case_count"], 0)

    def test_missing_and_unmatched_lifecycle_do_not_fall_back(self):
        activity = "W_Assess Potential Fraud"
        df = trace([activity, activity, "Done"])
        stats = compute_case_stats(df)
        preset, _ = analyze_11_15_and_11_18(df, stats)
        outcome = filter_by_activity_rule(df, stats, "Other", "not_contains", "complete")
        sequence = filter_sequence_relation(df, stats, activity, "Done", lifecycle="complete")
        missing = discover_process_model(df, lifecycle="complete", top_k_variants=0)
        all_events = filter_rework_and_resource(df, stats, activity, lifecycle="All")
        df[LIFECYCLE] = "start"
        unmatched = discover_process_model(df, lifecycle="complete", top_k_variants=0)
        all_model = discover_process_model(df, lifecycle="All", top_k_variants=0)

        self.assertEqual(preset["case_count"], 0)
        self.assertIn("attribute missing", preset["filter_rule"])
        self.assertEqual(outcome["case_count"], 0)
        self.assertEqual(sequence["case_count"], 0)
        self.assertIn("attribute missing", missing.notice)
        self.assertIn("No events match", unmatched.notice)
        self.assertEqual(missing.nodes, [])
        self.assertEqual(unmatched.nodes, [])
        self.assertEqual(all_events["case_count"], 1)
        self.assertTrue(all_model.edges)

    def test_discovery_owns_projection_and_preserves_start_timestamps(self):
        df = trace(["A", "B"])
        df["start_timestamp"] = [
            pd.Timestamp("2024-01-01T00:00:00Z"), pd.Timestamp("2024-01-01T00:30:00Z")
        ]
        df[RESOURCE] = "unused"
        original = df.copy()
        projected, kept, total = prepare_discovery_log(df, lifecycle="All", top_k_variants=0)
        result = discover_process_model(df, "dfg_performance", "All", 0)

        self.assertEqual((kept, total), (1, 1))
        self.assertEqual(projected.columns.tolist(), [CASE, ACTIVITY, TIME, "start_timestamp"])
        self.assertEqual(result.table_df.iloc[0]["mean_hours"], 0.5)
        self.assertIn("next event's start timestamp", result.notice)
        assert_frame_equal(df, original)
        no_start = df.drop(columns="start_timestamp")
        discover_process_model(no_start, "dfg_frequency", "All", 0)
        self.assertNotIn("start_timestamp", no_start.columns)

    def test_dfg_absent_missing_and_zero_metrics_are_distinct(self):
        singleton = discover_process_model(trace(["A"]), "dfg_frequency", "All", 0)
        df = trace(["A", "B"])
        df[TIME] = df[TIME].iloc[0]
        zero = discover_process_model(df, "dfg_performance", "All", 0)
        pruned = discover_process_model(df, "dfg_frequency", "All", 0, min_edge_freq=2)
        with patch("bpic17_app.discovery.pm4py.discover_performance_dfg", return_value=({}, {}, {})):
            missing = discover_process_model(df, "dfg_performance", "All", 0)

        self.assertEqual(singleton.kpis[-1][1], "—")
        self.assertEqual(zero.kpis[-1][1], "0 s")
        self.assertEqual(zero.table_df.iloc[0]["mean_hours"], 0)
        self.assertEqual(missing.kpis[-1][1], "Unavailable")
        self.assertTrue(pd.isna(missing.table_df.iloc[0]["mean_hours"]))
        self.assertIn("0 of 1 activity pairs", pruned.notice)

    def test_boundary_ids_do_not_collide_with_activity_labels(self):
        names = ["__START__", "boundary::start", "boundary::end", "__END__"]
        for algorithm in ("dfg_frequency", "heuristics"):
            with self.subTest(algorithm=algorithm):
                result = discover_process_model(
                    trace(names), algorithm, "All", 0, dependency_threshold=0.1
                )
                node_ids = {node.id for node in result.nodes}
                self.assertEqual(len(node_ids), len(result.nodes))
                self.assertEqual({node.label for node in result.nodes if node.kind == "activity"},
                                 set(names))
                for edge in result.edges:
                    self.assertIn(edge.source, node_ids)
                    self.assertIn(edge.target, node_ids)

    def test_ordered_process_tree_keeps_sibling_ordinals_and_visual_order(self):
        root = ProcessTree(operator=Operator.SEQUENCE)
        loop = ProcessTree(operator=Operator.LOOP, parent=root)
        loop.children = [ProcessTree(label="body", parent=loop), ProcessTree(label="redo", parent=loop)]
        root.children = [ProcessTree(label=f"leaf-{i}", parent=root) for i in range(10)] + [loop]
        with patch("bpic17_app.discovery.pm4py.discover_process_tree_inductive", return_value=root):
            result = discover_process_model(trace(["A", "B"]), "inductive_tree", "All", 0)

        node_map = {node.id: node for node in result.nodes}
        rows = result.table_df
        root_children = rows[rows["parent"] == rows.iloc[0]["node_id"]]
        self.assertEqual(root_children["child_order"].tolist(), list(range(1, 12)))
        self.assertEqual(root_children["label"].tolist()[:10], [f"leaf-{i}" for i in range(10)])
        positions = [node_map[node_id].x for node_id in root_children["node_id"]]
        self.assertEqual(positions, sorted(positions))
        loop_children = rows[rows["parent"] == root_children.iloc[-1]["node_id"]]
        self.assertEqual(loop_children["child_order"].tolist(), [1, 2])
        self.assertEqual(loop_children["label"].tolist(), ["body", "redo"])
        self.assertLess(node_map[loop_children.iloc[0]["node_id"]].x,
                        node_map[loop_children.iloc[1]["node_id"]].x)

    def test_layout_handles_deep_chain_with_back_edge(self):
        nodes = [GraphNode(str(i), str(i), "activity") for i in range(1_100)]
        nodes[0].kind = "start"
        edges = [GraphEdge(a.id, b.id) for a, b in zip(nodes, nodes[1:])]
        edges.append(GraphEdge(nodes[-1].id, nodes[0].id))
        compute_sugiyama_layout(nodes, edges)
        self.assertEqual([node.x for node in nodes], [i * 250.0 for i in range(len(nodes))])
        self.assertTrue(all(node.y == 0.0 for node in nodes))

    def test_process_tree_layout_handles_deep_ordered_tree(self):
        tree = ProcessTree(label="first")
        for _ in range(1_100):
            parent = ProcessTree(operator=Operator.SEQUENCE)
            tree.parent = parent
            parent.children = [tree, ProcessTree(label="second", parent=parent)]
            tree = parent
        with patch("bpic17_app.discovery.pm4py.discover_process_tree_inductive", return_value=tree):
            result = discover_process_model(trace(["A", "B"]), "inductive_tree", "All", 0)
        self.assertEqual(result.table_df["depth"].max(), 1_100)
        leaves = [node for node in result.nodes if node.kind == "activity"]
        self.assertEqual(leaves[0].label, "first")
        self.assertEqual([node.x for node in leaves], [i * 245.0 for i in range(len(leaves))])
        self.assertEqual(result.table_df.iloc[-1]["child_order"], 2)

    def test_alpha_table_reports_only_observed_nonself_pairs(self):
        dfg = {("A", "B"): 3, ("B", "A"): 1, ("C", "A"): 2, ("D", "D"): 5}
        df = trace(["D", "B", "A", "C"])
        with patch("bpic17_app.discovery.pm4py.discover_dfg", return_value=(dfg, {}, {})):
            result = discover_process_model(df, "alpha", "All", 0)
        self.assertEqual(result.table_df.to_dict("records"), [
            {"activity_a": "A", "activity_b": "B", "count_a_to_b": 3, "count_b_to_a": 1,
             "alpha_relation": "|| (Bidirectional)"},
            {"activity_a": "A", "activity_b": "C", "count_a_to_b": 0, "count_b_to_a": 2,
             "alpha_relation": "← (Causal B → A)"},
        ])
