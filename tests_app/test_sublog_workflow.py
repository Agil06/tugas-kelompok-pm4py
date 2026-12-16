"""Regression tests for independent sublogs, source time zones, and XES export."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from bpic17_app.analyzer import compute_case_stats, load_and_validate_xes
from bpic17_app.exporting import export_sublog_xes
from bpic17_app.sublogs import ACTIVITY, CASE, TIMESTAMP, SublogFilter, activity_matches, filter_sublog


class TestSublogWorkflow(unittest.TestCase):
    def test_activity_matching_modes(self):
        labels = pd.Series(["A_CREATED", "X_A", "X_A_CREATED", "A_CANCELLED"], dtype="string")
        for mode, pattern, chosen, expected in (
            ("selection", "", ("A_CREATED", "A_CANCELLED"), [0, 3]),
            ("exact", "A_CREATED", (), [0]),
            ("starts", "A_", (), [0, 3]),
            ("ends", "_CREATED", (), [0, 2]),
            ("contains", "X_A", (), [1, 2]),
            ("regex", r"^(A_CANCELLED|X_A)$", (), [1, 3]),
        ):
            with self.subTest(mode=mode):
                match = activity_matches(labels, SublogFilter("activity", mode, pattern, chosen))
                self.assertEqual(labels.index[match].tolist(), expected)
        with self.assertRaisesRegex(ValueError, "Invalid regular expression"):
            activity_matches(labels, SublogFilter("activity", "regex", "["))

    def test_endpoint_and_variant_filters_keep_the_selected_traces(self):
        events = pd.DataFrame({
            CASE: ["1", "1", "2", "2", "3", "3", "4", "4"],
            ACTIVITY: ["B", "C", "A", "C", "B", "C", "A", "C"],
            TIMESTAMP: pd.date_range("2024-01-01", periods=8, tz="UTC"),
            "case:amount": [10, 10, 20, 20, 11, 11, 25, 25],
        })
        cases = compute_case_stats(events)
        endpoints = filter_sublog(events, cases, SublogFilter("endpoints", start="B", end="C"), "example.xes")
        self.assertEqual(endpoints["summary"], (2, 4, 2, 1))
        self.assertEqual(endpoints["events"][CASE].unique().tolist(), ["1", "3"])
        ranking = filter_sublog(events, cases, SublogFilter("variants", top_k=1, evidence="C"), "example.xes")
        self.assertEqual(ranking["events"][CASE].unique().tolist(), ["2", "4"])
        self.assertIn("2 of 2 cases contain C", ranking["message"])
        amount = filter_sublog(events, cases, SublogFilter("attribute", case_attribute="case:amount",
                                                         minimum="10", maximum="20"), "example.xes")
        self.assertEqual(amount["events"][CASE].unique().tolist(), ["1", "2", "3"])

    def test_month_uses_the_source_offset_and_export_preserves_the_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.xes"
            source.write_text('''<?xml version="1.0" encoding="UTF-8"?>
<log xmlns="http://www.xes-standard.org/">
  <trace><string key="concept:name" value="old"/>
    <event><string key="concept:name" value="S"/><date key="time:timestamp" value="2011-10-31T23:55:00-02:00"/></event>
  </trace>
  <trace><string key="concept:name" value="eligible"/>
    <event><string key="concept:name" value="S"/><date key="time:timestamp" value="2011-11-30T23:45:00-02:00"/></event>
    <event><string key="concept:name" value="E"/><date key="time:timestamp" value="2011-12-01T00:15:00-02:00"/></event>
  </trace>
  <trace><string key="concept:name" value="within"/>
    <event><string key="concept:name" value="S"/><date key="time:timestamp" value="2011-11-01T00:05:00+02:00"/></event>
    <event><string key="concept:name" value="E"/><date key="time:timestamp" value="2011-11-30T23:50:00-02:00"/></event>
  </trace>
</log>''', encoding="utf-8")
            original = source.read_bytes()
            events, _ = load_and_validate_xes(str(source))
            result = filter_sublog(events, compute_case_stats(events),
                                   SublogFilter("start_month", month="2011-11"), str(source))
            self.assertEqual(result["summary"], (2, 4, 2, 1))
            self.assertEqual(result["evidence"]["case_id"].tolist(), ["eligible"])
            with self.assertRaisesRegex(ValueError, "preserve the source log"):
                export_sublog_xes(result["events"], str(source), protected=(str(source),))
            self.assertEqual(source.read_bytes(), original)
            destination = root / "sublog.xes"
            export_sublog_xes(result["events"], str(destination), protected=(str(source),))
            reopened, _ = load_and_validate_xes(str(destination))
            self.assertEqual(set(reopened[CASE]), {"eligible", "within"})
            self.assertEqual(len(reopened), 4)
