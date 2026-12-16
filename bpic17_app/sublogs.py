"""Independent event and case filters over the active or a saved XES log."""

from __future__ import annotations

import gzip
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path
from xml.etree.ElementTree import iterparse

import pandas as pd

from bpic17_app.analyzer import LIFECYCLE_COLUMN, compute_case_stats, load_and_validate_xes


CASE = "case:concept:name"
ACTIVITY = "concept:name"
TIMESTAMP = "time:timestamp"


@dataclass(frozen=True)
class SublogFilter:
    mode: str
    match: str = "exact"
    pattern: str = ""
    activities: tuple[str, ...] = ()
    lifecycle: str = ""
    case_attribute: str = ""
    minimum: str = ""
    maximum: str = ""
    contains: str = ""
    missing: str = ""
    start: str = ""
    end: str = ""
    month: str = ""
    top_k: int = 5
    evidence: str = ""


def activity_matches(activities: pd.Series, rule: SublogFilter) -> pd.Series:
    if rule.match == "selection":
        if not rule.activities:
            raise ValueError("Select at least one activity.")
        return activities.isin(rule.activities)
    if not rule.pattern:
        raise ValueError("Enter an activity name or pattern.")
    if rule.match == "exact":
        return activities.eq(rule.pattern)
    if rule.match == "starts":
        return activities.str.startswith(rule.pattern, na=False)
    if rule.match == "ends":
        return activities.str.endswith(rule.pattern, na=False)
    if rule.match == "contains":
        return activities.str.contains(rule.pattern, regex=False, na=False)
    if rule.match == "regex":
        try:
            pattern = re.compile(rule.pattern)
        except re.error as error:
            raise ValueError(f"Invalid regular expression: {error}") from error
        matched = [name for name in activities.unique() if pattern.search(name)]
        return activities.isin(matched)
    raise ValueError(f"Unknown activity match: {rule.match}")


def _local_months(source: str) -> dict[str, tuple[datetime, tuple[int, int]]]:
    """Read source timestamps before XES import normalizes their offsets to UTC."""
    months: dict[str, tuple[datetime, tuple[int, int]]] = {}
    open_xes = gzip.open if source.lower().endswith(".gz") else open
    with open_xes(source, "rb") as stream:
        for _, trace in iterparse(stream, events=("end",)):
            if trace.tag.rsplit("}", 1)[-1] != "trace":
                continue
            case_id = next((
                item.get("value") for item in trace.findall("{*}string")
                if item.get("key") == "concept:name"
            ), None)
            timestamps = []
            for event in trace.findall("{*}event"):
                for item in event.findall("{*}date"):
                    if item.get("key") == TIMESTAMP and item.get("value"):
                        try:
                            value = datetime.fromisoformat(item.attrib["value"])
                        except ValueError:
                            continue
                        timestamps.append(value if value.tzinfo else value.replace(tzinfo=timezone.utc))
                        break
            if case_id is not None and timestamps:
                first = min(timestamps)
                last_month = max((value.year, value.month) for value in timestamps)
                if case_id in months:
                    prior_first, prior_last_month = months[case_id]
                    first = min(prior_first, first)
                    last_month = max(prior_last_month, last_month)
                months[case_id] = (first, last_month)
            trace.clear()
    return months


def _variants(events: pd.DataFrame) -> pd.Series:
    return events.groupby(CASE, sort=False, observed=True)[ACTIVITY].agg(tuple)


def _rank_variants(traces: pd.Series) -> list[tuple[tuple[str, ...], int]]:
    return sorted(traces.value_counts().items(), key=lambda item: (-item[1], item[0]))


def filter_sublog(
    events: pd.DataFrame, cases: pd.DataFrame, rule: SublogFilter,
    source: str, use_saved_source: bool = False,
) -> dict:
    """Return the selected events, summaries, and evidence from one input log."""
    if use_saved_source:
        events, _ = load_and_validate_xes(source)
        cases = compute_case_stats(events)

    activities = events[ACTIVITY]
    case_ids = events[CASE]
    evidence = pd.DataFrame()
    message = ""
    ranked_variants = None
    if rule.mode == "activity":
        selected = events.loc[activity_matches(activities, rule)]
    elif rule.mode == "lifecycle":
        if not rule.lifecycle:
            raise ValueError("Select a lifecycle value.")
        if LIFECYCLE_COLUMN not in events:
            raise ValueError("The source log has no lifecycle attribute.")
        lifecycles = events[LIFECYCLE_COLUMN].astype("string").str.strip().str.casefold()
        selected = events.loc[lifecycles.eq(rule.lifecycle.strip().casefold()).fillna(False)]
        remaining = set(selected[ACTIVITY].unique())
        removed = sorted(set(activities.unique()) - remaining)
        evidence = pd.DataFrame({"Activity removed": removed})
        message = f"{len(removed):,} activities removed"
    elif rule.mode == "attribute":
        if rule.case_attribute not in events.columns or not rule.case_attribute.startswith("case:"):
            raise ValueError("Select a case attribute present in the source log.")
        try:
            low, high = float(rule.minimum), float(rule.maximum)
        except ValueError as error:
            raise ValueError("Enter a numeric minimum and maximum.") from error
        if not isfinite(low) or not isfinite(high) or low > high:
            raise ValueError("Enter finite bounds with the minimum at or below the maximum.")
        values = pd.to_numeric(events[rule.case_attribute], errors="coerce").groupby(case_ids, sort=False).first()
        if not values.notna().any():
            raise ValueError("The selected case attribute has no numeric values.")
        selected = events.loc[case_ids.isin(values.index[values.between(low, high)])]
    elif rule.mode == "case_activity":
        if not rule.contains:
            raise ValueError("Enter the activity that qualifying cases must contain.")
        included = case_ids.loc[activities.eq(rule.contains)].unique()
        selected = events.loc[case_ids.isin(included)]
        if rule.missing:
            has_activity = set(case_ids.loc[activities.eq(rule.missing)].unique())
            missing = sorted(set(included) - has_activity)
            evidence = pd.DataFrame({"case_id": missing})
            message = f"{len(missing):,} qualifying cases lack {rule.missing}"
    elif rule.mode == "endpoints":
        if not rule.start or not rule.end:
            raise ValueError("Enter both the first and last activity.")
        valid = cases.loc[cases["start_activity"].eq(rule.start) & cases["end_activity"].eq(rule.end), "case_id"]
        selected = events.loc[case_ids.isin(valid)]
    elif rule.mode == "start_month":
        if not re.fullmatch(r"\d{4}-\d{2}", rule.month):
            raise ValueError("Enter the month as YYYY-MM.")
        try:
            month = date.fromisoformat(f"{rule.month}-01")
        except ValueError as error:
            raise ValueError("Enter a valid month as YYYY-MM.") from error
        target_month = (month.year, month.month)
        active_cases = set(cases["case_id"])
        matching = {
            case_id: (first, last_month) for case_id, (first, last_month) in _local_months(source).items()
            if case_id in active_cases and (first.year, first.month) == target_month
        }
        selected = events.loc[case_ids.isin(matching)]
        after = [(case_id, first.isoformat()) for case_id, (first, last_month) in matching.items()
                 if last_month > target_month]
        evidence = pd.DataFrame(after, columns=["case_id", "Original start timestamp"])
        message = f"{len(after):,} qualifying cases have an event after {rule.month}"
    elif rule.mode == "variants":
        if rule.top_k < 1:
            raise ValueError("Select at least one variant.")
        traces = _variants(events)
        ranked_variants = _rank_variants(traces)[:rule.top_k]
        top_traces = {trace for trace, _ in ranked_variants}
        selected = events.loc[case_ids.isin(traces.index[traces.isin(top_traces)])]
    else:
        raise ValueError(f"Unknown log filter: {rule.mode}")

    if ranked_variants is None:
        ranked_variants = _rank_variants(_variants(selected))
    case_count = selected[CASE].nunique()
    variants = pd.DataFrame([
        {"Rank": rank, "Variant": " → ".join(trace), "Cases": count,
         "Share of result (%)": round(100 * count / case_count, 4)}
        for rank, (trace, count) in enumerate(ranked_variants, 1)
    ], columns=["Rank", "Variant", "Cases", "Share of result (%)"])
    if rule.evidence:
        ids = selected.loc[selected[ACTIVITY].eq(rule.evidence), CASE].unique()
        count = len(ids)
        share = 100 * count / case_count if case_count else None
        outcome = f"{count:,} of {case_count:,} cases contain {rule.evidence}"
        if share is not None:
            outcome += f" ({share:.2f}%)"
        message = f"{message} · {outcome}" if message else outcome
        if evidence.empty and not len(evidence.columns):
            evidence = pd.DataFrame({"case_id": ids})

    return {
        "source": str(Path(source)),
        "rule": asdict(rule),
        "events": selected,
        "summary": (case_count, len(selected), selected[ACTIVITY].nunique(), len(ranked_variants)),
        "variants": variants,
        "evidence": evidence,
        "message": message,
    }
