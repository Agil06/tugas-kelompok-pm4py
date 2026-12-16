"""Core PM4Py event log analysis engine for interactive Process Mining exploration."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from numbers import Number
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd
import pm4py

from bpic17_app.exporting import export_dataframe_csv, export_summary_rows

REQUIRED_COLUMNS = ("case:concept:name", "concept:name", "time:timestamp")
LIFECYCLE_COLUMN = "lifecycle:transition"
INVALID_RESOURCES = {"", "unknown", "none", "nan", "null", "<na>"}


@dataclass
class AnalysisBundle:
    """Container holding the parsed event log and precomputed base tables."""

    file_path: str
    file_name: str
    df: pd.DataFrame
    validation: Dict[str, Any]
    case_stats: pd.DataFrame
    overview: Dict[str, Any]
    ex_11_7: Dict[str, Any]
    ex_11_15: Dict[str, Any]
    ex_11_18: Dict[str, Any]
    ex_11_22: Dict[str, Any]
    fast_slow: Dict[str, Any]
    case_offsets: Optional[Dict[str, slice]] = None
    duration_histogram: Optional[Tuple[np.ndarray, np.ndarray]] = None


def get_environment_info() -> Dict[str, str]:
    """Return runtime and library versions for reproducibility."""
    info = {
        "Python": platform.python_version(),
        "PM4Py": getattr(pm4py, "__version__", "unknown"),
        "pandas": getattr(pd, "__version__", "unknown"),
        "numpy": getattr(np, "__version__", "unknown"),
        "Platform": platform.platform(),
    }
    try:
        import PySide6

        info["PySide6"] = PySide6.__version__
    except Exception:
        pass
    return info


def prepare_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize event timestamps and keep only cases with valid required fields."""
    normalized, _ = _prepare_dataframe(df)
    return normalized


def normalize_timestamps(source: pd.Series) -> pd.Series:
    """Parse event dates as UTC and support mixed formats across pandas versions."""
    if not pd.api.types.is_datetime64_any_dtype(source):
        # Numeric log attributes do not establish an epoch or time unit.
        source = source.mask(source.map(lambda value: isinstance(value, Number))).astype("string")
    timestamps = pd.to_datetime(source, utc=True, errors="coerce")
    retry = timestamps.isna() & source.notna()
    if not retry.any():
        return timestamps

    # A column-wide format can reject valid values. Combine scalar retries as
    # objects so pandas can choose a compatible timezone and subsecond unit.
    recovered = source.loc[retry].map(
        lambda value: pd.to_datetime(value, utc=True, errors="coerce")
    )
    combined = timestamps.astype(object)
    combined.iloc[np.flatnonzero(retry.to_numpy())] = recovered.to_numpy(dtype=object)
    return pd.to_datetime(combined, utc=True, errors="coerce")


def _prepare_dataframe(df: pd.DataFrame) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    if not isinstance(df, pd.DataFrame) or df.empty:
        raise ValueError("Event log is empty or not a valid DataFrame.")

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required XES attributes: {', '.join(missing)}")

    case_key, activity_key, timestamp_key = REQUIRED_COLUMNS
    case_values = df[case_key].astype("string")
    activity_values = df[activity_key].astype("string")
    invalid_case = case_values.isna() | case_values.str.strip().eq("").fillna(False)
    invalid_activity = activity_values.isna() | activity_values.str.strip().eq("").fillna(False)

    timestamps = normalize_timestamps(df[timestamp_key])
    invalid_time = timestamps.isna()
    rejected_cases = case_values[~invalid_case & (invalid_activity | invalid_time)].unique()
    rejected = invalid_case | case_values.isin(rejected_cases)
    quality = {
        "input_events": len(df),
        "rejected_events": int(rejected.sum()),
        "rejected_cases": len(rejected_cases),
        "unassigned_events": int(invalid_case.sum()),
        "invalid_activity_events": int(invalid_activity.sum()),
        "invalid_timestamp_events": int(invalid_time.sum()),
        "rejected_case_ids": tuple(rejected_cases),
    }
    keep = ~rejected
    if not keep.any():
        raise ValueError(
            f"No valid cases remain. Excluded {quality['rejected_events']:,} events "
            f"({quality['rejected_cases']:,} affected cases, "
            f"{quality['unassigned_events']:,} events without a case ID)."
        )

    if rejected.any():
        normalized = df.loc[keep].copy(deep=False)
        case_values = case_values.loc[keep]
        activity_values = activity_values.loc[keep]
        timestamps = timestamps.loc[keep]
    else:
        normalized = df.copy(deep=False)
    normalized[case_key] = case_values
    normalized[activity_key] = activity_values
    normalized[timestamp_key] = timestamps
    cases = normalized[case_key]
    times = normalized[timestamp_key]
    same_case = cases.eq(cases.shift(1)).fillna(False)
    if (~same_case).sum() == cases.nunique() and (
        times.ge(times.shift(1)) | ~same_case
    ).all():
        return normalized.reset_index(drop=True), quality

    # Stable single-key sorts preserve input order for equal case timestamps.
    normalized = normalized.sort_values(timestamp_key, kind="stable")
    return normalized.sort_values(case_key, kind="stable", ignore_index=True), quality


def load_and_validate_xes(file_path: str) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Import an XES file via PM4Py and inspect available attributes and lifecycles."""
    if not file_path or not os.path.isfile(file_path):
        raise FileNotFoundError(f"XES file not found: {file_path}")

    try:
        raw_df = pm4py.read_xes(file_path)
    except Exception as exc:
        raise RuntimeError(f"Failed to parse XES file with PM4Py: {exc}") from exc

    if not isinstance(raw_df, pd.DataFrame):
        raw_df = pm4py.convert_to_dataframe(raw_df)

    df, quality = _prepare_dataframe(raw_df)
    attributes = sorted(pm4py.get_event_attributes(df))
    has_lifecycle = LIFECYCLE_COLUMN in df.columns
    has_resource = "org:resource" in df.columns

    lifecycle_values: List[str] = []
    if has_lifecycle:
        lifecycle_text = df[LIFECYCLE_COLUMN].dropna().astype(str).str.strip()
        lifecycle_values = sorted(lifecycle_text[lifecycle_text.ne("")].unique().tolist())

    activities = sorted(df["concept:name"].dropna().astype(str).unique().tolist())

    validation = {
        "file_path": os.path.abspath(file_path),
        "file_name": os.path.basename(file_path),
        "status": "Valid XES Event Log" if not quality["rejected_events"] else "XES loaded with exclusions",
        "quality": quality,
        "total_cases": int(df["case:concept:name"].nunique()),
        "total_events": int(len(df)),
        "has_case_id": "case:concept:name" in df.columns,
        "has_activity": "concept:name" in df.columns,
        "has_timestamp": "time:timestamp" in df.columns,
        "has_lifecycle": has_lifecycle,
        "has_resource": has_resource,
        "lifecycle_values": lifecycle_values,
        "activities": activities,
        "attributes": attributes,
    }
    return df, validation


def compute_case_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Compute per-case start, end, duration (days), event count, and start/end activities on unfiltered traces."""
    grouped = df.groupby("case:concept:name", sort=False)
    first_ts = grouped["time:timestamp"].first()
    last_ts = grouped["time:timestamp"].last()
    event_counts = grouped.size()
    start_act = grouped["concept:name"].first()
    end_act = grouped["concept:name"].last()

    duration_seconds = (last_ts - first_ts).dt.total_seconds()
    duration_days = duration_seconds / 86400.0

    case_stats = pd.DataFrame(
        {
            "case_id": first_ts.index.astype(str),
            "event_count": event_counts.to_numpy(dtype=np.int64),
            "start_time": first_ts.to_numpy(),
            "end_time": last_ts.to_numpy(),
            "duration_days": duration_days.to_numpy(dtype=np.float64),
            "start_activity": start_act.to_numpy(dtype=str),
            "end_activity": end_act.to_numpy(dtype=str),
        }
    ).reset_index(drop=True)
    return case_stats


def compute_overview(df: pd.DataFrame, case_stats: pd.DataFrame) -> Dict[str, Any]:
    """Compute log-level overview metrics and activity summary table."""
    total_cases = int(len(case_stats))
    total_events = int(len(df))
    min_ts = df["time:timestamp"].min()
    max_ts = df["time:timestamp"].max()

    mean_days = float(case_stats["duration_days"].mean()) if total_cases else 0.0
    median_days = float(case_stats["duration_days"].median()) if total_cases else 0.0
    min_days = float(case_stats["duration_days"].min()) if total_cases else 0.0
    max_days = float(case_stats["duration_days"].max()) if total_cases else 0.0

    act_events = df.groupby("concept:name").size().rename("event_count")
    act_cases = (
        df.groupby("concept:name")["case:concept:name"]
        .nunique()
        .rename("case_count")
    )
    act_df = pd.concat([act_events, act_cases], axis=1).reset_index()
    act_df = act_df.rename(columns={"concept:name": "activity"})
    act_df["case_pct"] = (
        (act_df["case_count"] / total_cases * 100.0).round(2) if total_cases else 0.0
    )

    if "lifecycle:transition" in df.columns:
        is_complete = (
            df["lifecycle:transition"].astype(str).str.strip().str.lower() == "complete"
        )
        comp_counts = (
            df[is_complete]
            .groupby("concept:name")
            .size()
            .rename("complete_event_count")
        )
        act_df = act_df.merge(
            comp_counts, left_on="activity", right_index=True, how="left"
        )
        act_df["complete_event_count"] = (
            act_df["complete_event_count"].fillna(0).astype(np.int64)
        )

    act_df = act_df.sort_values("event_count", ascending=False).reset_index(drop=True)

    return {
        "total_cases": total_cases,
        "total_events": total_events,
        "min_timestamp": str(min_ts),
        "max_timestamp": str(max_ts),
        "mean_cycle_time_days": mean_days,
        "median_cycle_time_days": median_days,
        "min_cycle_time_days": min_days,
        "max_cycle_time_days": max_days,
        "activity_table": act_df,
    }


def act_res_res_invalid(series: pd.Series) -> pd.Series:
    """Return boolean mask for empty/unknown resource strings."""
    return series.isna() | series.str.lower().isin(INVALID_RESOURCES)


def _normalized_resources(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().replace("", pd.NA)


def lifecycle_mask(
    df: pd.DataFrame, lifecycle: str
) -> Tuple[Optional[pd.Series], Optional[str]]:
    """Return the selection mask, or an explanation when the lifecycle cannot be used."""
    selection = (lifecycle or "All").strip()
    if not selection or selection.lower() == "all":
        return None, None
    if LIFECYCLE_COLUMN not in df.columns:
        return None, f"Lifecycle '{selection}' unavailable (attribute missing)."
    mask = df[LIFECYCLE_COLUMN].astype("string").str.strip().str.lower().eq(
        selection.lower()
    ).fillna(False)
    if not mask.any():
        return mask, f"No events match lifecycle '{selection}'."
    return mask, None


# ======================================================================
# General User-Parameterized Filter Functions
# ======================================================================


def filter_by_activity_rule(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    activity: str,
    mode: str = "contains",
    lifecycle: str = "All",
) -> Dict[str, Any]:
    """General case filter by activity presence or endpoint rule.

    Modes:
      - 'contains': trace contains >= 1 occurrence of `activity`
      - 'not_contains': trace contains 0 occurrences of `activity`
      - 'ends_with': last event of trace is `activity`
      - 'starts_with': first event of trace is `activity`
    Cycle time is always computed from the full unfiltered trace in `case_stats`.
    """
    total_cases = int(len(case_stats))
    labels = {
        "contains": "Contains",
        "not_contains": "Does Not Contain",
        "ends_with": "Ends With",
        "starts_with": "Starts With",
    }
    if mode not in labels:
        raise ValueError(f"Unsupported filter mode: {mode}")
    lc_mask, lifecycle_notice = lifecycle_mask(df, lifecycle)
    lc_label = (lifecycle or "").strip() if lc_mask is not None or lifecycle_notice else "All"
    rule_label = f"{labels[mode]} '{activity}'"
    if lifecycle_notice:
        matched_cases = case_stats.iloc[:0].reset_index(drop=True)
    elif mode == "ends_with" and lc_mask is None:
        matched_cases = case_stats[case_stats["end_activity"] == activity].reset_index(
            drop=True
        )
    elif mode == "starts_with" and lc_mask is None:
        matched_cases = case_stats[
            case_stats["start_activity"] == activity
        ].reset_index(drop=True)
    elif mode in ("starts_with", "ends_with"):
        grouped = df[["case:concept:name", "concept:name"]].groupby(
            "case:concept:name", sort=False
        )
        endpoint = grouped.head(1) if mode == "starts_with" else grouped.tail(1)
        selected = endpoint.loc[lc_mask.loc[endpoint.index]]
        ids = selected.loc[selected["concept:name"].eq(activity), "case:concept:name"].unique()
        matched_cases = case_stats[case_stats["case_id"].isin(ids)].reset_index(drop=True)
    else:
        eligible = df["concept:name"].eq(activity)
        if lc_mask is not None:
            eligible &= lc_mask
        ids = df.loc[eligible, "case:concept:name"].unique()
        matches = case_stats["case_id"].isin(ids)
        if mode == "not_contains":
            matches = ~matches
        matched_cases = case_stats[matches].reset_index(drop=True)

    if lc_label != "All":
        rule_label += f" ({lc_label})"

    count = int(len(matched_cases))
    pct = (count / total_cases * 100.0) if total_cases else 0.0
    mean_d = float(matched_cases["duration_days"].mean()) if count else 0.0
    med_d = float(matched_cases["duration_days"].median()) if count else 0.0
    min_d = float(matched_cases["duration_days"].min()) if count else 0.0
    max_d = float(matched_cases["duration_days"].max()) if count else 0.0

    return {
        "rule_label": rule_label,
        "mode": mode,
        "activity": activity,
        "lifecycle": lc_label,
        "lifecycle_notice": lifecycle_notice,
        "case_count": count,
        "total_cases": total_cases,
        "case_pct": pct,
        "mean_cycle_time_days": mean_d,
        "median_cycle_time_days": med_d,
        "min_cycle_time_days": min_d,
        "max_cycle_time_days": max_d,
        "cases_table": matched_cases,
    }


def filter_rework_and_resource(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    activity: str,
    lifecycle: str = "complete",
    min_count: int = 2,
    same_resource: bool = False,
    exclude_empty_resource: bool = True,
) -> Dict[str, Any]:
    """General filter for repeated activity occurrences and resource constraints."""
    return _analyze_rework_selection(
        _select_rework_events(df, activity, lifecycle), case_stats, min_count,
        same_resource=same_resource, exclude_empty_resource=exclude_empty_resource,
    )


@dataclass(frozen=True)
class _ReworkSelection:
    activity: str
    lifecycle: str
    lifecycle_notice: Optional[str]
    activity_events: pd.DataFrame
    matching_events: pd.DataFrame


def _select_rework_events(df: pd.DataFrame, activity: str, lifecycle: str) -> _ReworkSelection:
    act_norm = df["concept:name"].astype(str).str.strip().str.lower()
    target_norm = activity.strip().lower()
    act_df = df[act_norm == target_norm]

    lc_mask, lifecycle_notice = lifecycle_mask(act_df, lifecycle)
    if lc_mask is not None:
        filtered_events = act_df[lc_mask]
    elif lifecycle_notice:
        filtered_events = act_df.iloc[:0]
    else:
        filtered_events = act_df
    lc_label = (lifecycle or "").strip() if lc_mask is not None or lifecycle_notice else "All"
    return _ReworkSelection(activity, lc_label, lifecycle_notice, act_df, filtered_events)


def _analyze_rework_selection(
    selection: _ReworkSelection,
    case_stats: pd.DataFrame,
    min_count: int,
    *,
    same_resource: bool,
    exclude_empty_resource: bool,
) -> Dict[str, Any]:
    total_cases = int(len(case_stats))
    duration_map = dict(zip(case_stats["case_id"], case_stats["duration_days"]))
    min_count = max(1, int(min_count))
    act_df, filtered_events = selection.activity_events, selection.matching_events
    has_resource = "org:resource" in filtered_events.columns
    exclusion_applied = same_resource and has_resource and exclude_empty_resource

    if not same_resource:
        groups = filtered_events.groupby("case:concept:name", sort=True)
        counts = groups.size()
        qualifying_ids = counts[counts >= min_count].index
        all_lc_counts = (
            counts if filtered_events is act_df else act_df.groupby("case:concept:name").size()
        )
        positions = groups.indices
        columns = ["time:timestamp", "org:resource"] if has_resource else ["time:timestamp"]
        details = filtered_events[columns]

        rows = []
        for cid in qualifying_ids:
            c_ev = details.iloc[positions[cid]]
            case_id = str(cid)
            res_list = (
                c_ev["org:resource"].astype("string").fillna("MISSING").tolist()
                if has_resource
                else []
            )
            ts_list = [ts.isoformat(sep=" ") for ts in c_ev["time:timestamp"]]
            rows.append(
                {
                    "case_id": case_id,
                    "matching_occurrences": int(len(c_ev)),
                    "all_lifecycle_events": int(all_lc_counts.get(cid, len(c_ev))),
                    "resources_involved": ", ".join(res_list),
                    "timestamps": " | ".join(ts_list),
                    "duration_days": round(float(duration_map.get(case_id, 0.0)), 2),
                }
            )
        cases_df = pd.DataFrame(
            rows,
            columns=[
                "case_id",
                "matching_occurrences",
                "all_lifecycle_events",
                "resources_involved",
                "timestamps",
                "duration_days",
            ],
        )
        evidence_df = filtered_events[
            filtered_events["case:concept:name"].isin(qualifying_ids)
        ].copy()
        unique_cases = int(len(cases_df))
    else:
        rows = []
        evidence_indices: List[int] = []
        case_total_matches = filtered_events.groupby("case:concept:name").size()

        if has_resource:
            res_series = _normalized_resources(filtered_events["org:resource"])
            work_df = filtered_events[["case:concept:name", "time:timestamp"]].assign(
                **{"@@clean_resource": res_series}
            )
            if exclusion_applied:
                valid_mask = ~act_res_res_invalid(res_series)
                work_df = work_df[valid_mask]

            if not work_df.empty:
                grouped_res = work_df.groupby(
                    ["case:concept:name", "@@clean_resource"], sort=False, dropna=False
                )
                for (cid, res_id), grp in grouped_res:
                    if len(grp) >= min_count:
                        evidence_indices.extend(grp.index.tolist())
                        ts_list = [ts.isoformat(sep=" ") for ts in grp["time:timestamp"]]
                        rows.append(
                            {
                                "case_id": str(cid),
                                "resource": str(res_id) if pd.notna(res_id) else "MISSING",
                                "same_resource_occurrences": int(len(grp)),
                                "total_case_occurrences": int(
                                    case_total_matches.get(cid, len(grp))
                                ),
                                "timestamps": " | ".join(ts_list),
                                "duration_days": round(
                                    float(duration_map.get(str(cid), 0.0)), 2
                                ),
                            }
                        )

        cases_df = pd.DataFrame(
            rows,
            columns=[
                "case_id",
                "resource",
                "same_resource_occurrences",
                "total_case_occurrences",
                "timestamps",
                "duration_days",
            ],
        )
        unique_cases = (
            int(cases_df["case_id"].nunique()) if not cases_df.empty else 0
        )
        evidence_df = (
            filtered_events.loc[sorted(set(evidence_indices))].copy()
            if evidence_indices
            else filtered_events.iloc[0:0].copy()
        )

    distinct_resources = 0
    if has_resource:
        resources = _normalized_resources(evidence_df["org:resource"])
        if same_resource and not exclusion_applied:
            distinct_resources = int(resources.nunique(dropna=False))
        else:
            distinct_resources = int(resources[~act_res_res_invalid(resources)].nunique())

    return {
        "activity": selection.activity,
        "lifecycle": selection.lifecycle,
        "lifecycle_notice": selection.lifecycle_notice,
        "min_count": min_count,
        "same_resource": same_resource,
        "exclude_empty_resource": exclude_empty_resource,
        "resource_exclusion_applied": exclusion_applied,
        "has_resource": has_resource,
        "case_count": unique_cases,
        "total_cases": total_cases,
        "case_pct": round(unique_cases / total_cases * 100.0, 4)
        if total_cases
        else 0.0,
        "evidence_event_count": int(len(evidence_df)),
        "distinct_resources": distinct_resources,
        "cases_table": cases_df,
        "evidence_events": evidence_df,
    }


def filter_sequence_relation(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    first_activity: str,
    second_activity: str,
    relation: str = "eventually_follows",
    lifecycle: str = "All",
) -> Dict[str, Any]:
    """General sequence filter checking if `first_activity` is followed by `second_activity`.

    Relations and activity counts use the lifecycle-selected events. Witness
    steps and events_between refer to the full normalized trace.
    """
    if relation not in ("eventually_follows", "directly_follows"):
        raise ValueError(f"Unsupported sequence relation: {relation}")
    total_cases = int(len(case_stats))
    case_column, activity_column, timestamp_column = REQUIRED_COLUMNS
    lc_mask, lifecycle_notice = lifecycle_mask(df, lifecycle)
    witness_rows = []
    if not lifecycle_notice:
        first = df[activity_column].eq(first_activity)
        second = df[activity_column].eq(second_activity)
        if lc_mask is not None:
            first &= lc_mask
            second &= lc_mask
        first_counts = df.loc[first, case_column].value_counts(sort=False)
        second_counts = df.loc[second, case_column].value_counts(sort=False)
        candidate_ids = first_counts.index.intersection(second_counts.index)

        if len(candidate_ids):
            candidates = df[case_column].isin(candidate_ids)
            projected = df.loc[candidates, list(REQUIRED_COLUMNS)]
            projected["step"] = projected.groupby(case_column, sort=False).cumcount() + 1
            if lc_mask is not None:
                projected = projected.loc[lc_mask.loc[candidates].to_numpy(dtype=bool)]
            projected = projected.reset_index(drop=True)

            witness_fields = [case_column, "step", timestamp_column]
            is_first = projected[activity_column].eq(first_activity)
            if relation == "eventually_follows":
                is_second = projected[activity_column].eq(second_activity)
                first_events = projected.loc[is_first, witness_fields].drop_duplicates(case_column)
                last_events = projected.loc[is_second, witness_fields].drop_duplicates(
                    case_column, keep="last"
                )
                pairs = first_events.merge(
                    last_events, on=case_column, suffixes=("_first", "_second")
                )
                pairs = pairs[pairs["step_first"] < pairs["step_second"]]
            else:
                following = projected.groupby(case_column, sort=False)[
                    [activity_column, "step", timestamp_column]
                ].shift(-1)
                matches = is_first & following[activity_column].eq(second_activity)
                pairs = projected.loc[matches, witness_fields].assign(
                    step_second=following.loc[matches, "step"],
                    time_second=following.loc[matches, timestamp_column],
                ).drop_duplicates(case_column)

            if not pairs.empty:
                duration_map = dict(zip(case_stats["case_id"], case_stats["duration_days"]))
                end_act_map = dict(zip(case_stats["case_id"], case_stats["end_activity"]))
                for cid, step_a, time_a, step_b, time_b in pairs.itertuples(index=False, name=None):
                    case_id = str(cid)
                    witness_rows.append({
                        "case_id": case_id,
                        "first_step": int(step_a),
                        "first_timestamp": time_a.isoformat(sep=" "),
                        "second_step": int(step_b),
                        "second_timestamp": time_b.isoformat(sep=" "),
                        "events_between": int(step_b - step_a - 1),
                        "first_activity_count": int(first_counts[cid]),
                        "second_activity_count": int(second_counts[cid]),
                        "end_activity": str(end_act_map.get(case_id, "")),
                        "duration_days": round(float(duration_map.get(case_id, 0.0)), 2),
                    })

    witness_df = pd.DataFrame(
        witness_rows,
        columns=[
            "case_id",
            "first_step",
            "first_timestamp",
            "second_step",
            "second_timestamp",
            "events_between",
            "first_activity_count",
            "second_activity_count",
            "end_activity",
            "duration_days",
        ],
    )
    matched_count = int(len(witness_df))
    pct = (matched_count / total_cases * 100.0) if total_cases else 0.0

    return {
        "first_activity": first_activity,
        "second_activity": second_activity,
        "relation": relation,
        "lifecycle": lifecycle,
        "lifecycle_notice": lifecycle_notice,
        "case_count": matched_count,
        "denominator_total_cases": total_cases,
        "percentage": pct,
        "answer_yes_no": "Yes" if matched_count > 0 else "No",
        "witness_table": witness_df,
    }


# ======================================================================
# Preset / Compatibility Wrappers
# ======================================================================


def analyze_11_7(df: pd.DataFrame, case_stats: pd.DataFrame) -> Dict[str, Any]:
    """Compute default outcome & endpoint comparison rows."""
    total_cases = int(len(case_stats))
    mean_cycle_days = float(case_stats["duration_days"].mean()) if total_cases else 0.0

    res_c = filter_by_activity_rule(df, case_stats, "O_Accepted", mode="contains")
    res_d = filter_by_activity_rule(df, case_stats, "O_Refused", mode="contains")
    res_e = filter_by_activity_rule(df, case_stats, "O_Cancelled", mode="ends_with")

    accepted_ids = set(res_c["cases_table"]["case_id"])
    refused_ids = set(res_d["cases_table"]["case_id"])
    both_accept_refuse_count = int(len(accepted_ids.intersection(refused_ids)))

    summary_df = pd.DataFrame(
        [
            {
                "filter_rule": "All Cases (Unfiltered Log)",
                "activity": "All",
                "lifecycle": "All",
                "case_count": total_cases,
                "total_cases": total_cases,
                "case_pct": 100.0 if total_cases else 0.0,
                "mean_cycle_time_days": round(mean_cycle_days, 2),
                "median_cycle_time_days": round(
                    float(case_stats["duration_days"].median()) if total_cases else 0.0,
                    2,
                ),
                "max_cycle_time_days": round(
                    float(case_stats["duration_days"].max()) if total_cases else 0.0,
                    2,
                ),
            },
            {
                "filter_rule": res_c["rule_label"],
                "activity": "O_Accepted",
                "lifecycle": "All",
                "case_count": res_c["case_count"],
                "total_cases": total_cases,
                "case_pct": round(res_c["case_pct"], 2),
                "mean_cycle_time_days": round(res_c["mean_cycle_time_days"], 2),
                "median_cycle_time_days": round(res_c["median_cycle_time_days"], 2),
                "max_cycle_time_days": round(res_c["max_cycle_time_days"], 2),
            },
            {
                "filter_rule": res_d["rule_label"],
                "activity": "O_Refused",
                "lifecycle": "All",
                "case_count": res_d["case_count"],
                "total_cases": total_cases,
                "case_pct": round(res_d["case_pct"], 2),
                "mean_cycle_time_days": round(res_d["mean_cycle_time_days"], 2),
                "median_cycle_time_days": round(res_d["median_cycle_time_days"], 2),
                "max_cycle_time_days": round(res_d["max_cycle_time_days"], 2),
            },
            {
                "filter_rule": res_e["rule_label"],
                "activity": "O_Cancelled",
                "lifecycle": "All",
                "case_count": res_e["case_count"],
                "total_cases": total_cases,
                "case_pct": round(res_e["case_pct"], 2),
                "mean_cycle_time_days": round(res_e["mean_cycle_time_days"], 2),
                "median_cycle_time_days": round(res_e["median_cycle_time_days"], 2),
                "max_cycle_time_days": round(res_e["max_cycle_time_days"], 2),
            },
        ]
    )

    return {
        "total_cases": total_cases,
        "mean_cycle_days": mean_cycle_days,
        "accepted_count": res_c["case_count"],
        "accepted_mean_days": res_c["mean_cycle_time_days"],
        "refused_count": res_d["case_count"],
        "refused_mean_days": res_d["mean_cycle_time_days"],
        "canceled_count": res_e["case_count"],
        "canceled_mean_days": res_e["mean_cycle_time_days"],
        "overlap_accepted_and_refused": both_accept_refuse_count,
        "summary_table": summary_df,
        "accepted_filter": res_c,
        "outcome_filters": (res_c, res_d, res_e),
        "cases_11_7_c": res_c["cases_table"],
        "cases_11_7_d": res_d["cases_table"],
        "cases_11_7_e": res_e["cases_table"],
    }


def analyze_11_15_and_11_18(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    target_activity: str = "W_Assess Potential Fraud",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Wrapper returning case-level and same-resource repetition results."""
    selection = _select_rework_events(df, target_activity, "complete")
    res_15 = _analyze_rework_selection(
        selection, case_stats, 2, same_resource=False, exclude_empty_resource=True,
    )
    res_18 = _analyze_rework_selection(
        selection, case_stats, 2, same_resource=True, exclude_empty_resource=True,
    )

    # Keep backwards-compatible column aliases for unit tests
    c15 = res_15["cases_table"].rename(
        columns={
            "matching_occurrences": "complete_count",
            "timestamps": "complete_timestamps",
        }
    )
    c18 = res_18["cases_table"].rename(
        columns={
            "same_resource_occurrences": "same_resource_complete_count",
            "total_case_occurrences": "total_case_completes",
            "timestamps": "complete_timestamps",
        }
    )
    res_15["cases_table"] = c15
    res_15["filter_rule"] = (
        f"activity == '{target_activity}' AND lifecycle == 'complete' (>= 2)"
    )
    res_18["cases_table"] = c18
    res_18["filter_rule"] = (
        f"activity == '{target_activity}' AND lifecycle == 'complete' (>= 2 by same resource)"
    )
    for result in (res_15, res_18):
        notice = result["lifecycle_notice"]
        if notice:
            result["filter_rule"] += f" | {notice}"
    if not res_18["has_resource"]:
        res_18["filter_rule"] += " | Resource attribute missing"
    return res_15, res_18


def analyze_11_22(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    first_activity: str = "O_Cancelled",
    second_activity: str = "O_Accepted",
) -> Dict[str, Any]:
    """Wrapper for sequence relation O_Cancelled -> O_Accepted."""
    res = filter_sequence_relation(
        df,
        case_stats,
        first_activity=first_activity,
        second_activity=second_activity,
        relation="eventually_follows",
    )
    res["filter_rule"] = (
        f"'{first_activity}' eventually followed by '{second_activity}' (i < j)"
    )
    return res


def analyze_fast_slow(
    df: pd.DataFrame,
    case_stats: pd.DataFrame,
    threshold_days: float = 45.0,
) -> Dict[str, Any]:
    """Split cases by cycle time threshold (< threshold_days vs >= threshold_days)."""
    total_cases = int(len(case_stats))
    fast_cases = case_stats[case_stats["duration_days"] < threshold_days].reset_index(
        drop=True
    )
    slow_cases = case_stats[case_stats["duration_days"] >= threshold_days].reset_index(
        drop=True
    )

    fast_count = int(len(fast_cases))
    slow_count = int(len(slow_cases))
    fast_pct = (fast_count / total_cases * 100.0) if total_cases else 0.0
    slow_pct = (slow_count / total_cases * 100.0) if total_cases else 0.0

    slow_end_o_cancelled = int((slow_cases["end_activity"] == "O_Cancelled").sum())
    fast_end_o_cancelled = int((fast_cases["end_activity"] == "O_Cancelled").sum())

    slow_ids = set(slow_cases["case_id"])
    df_is_slow = df["case:concept:name"].isin(slow_ids)

    slow_df = df[df_is_slow]
    fast_df = df[~df_is_slow]

    slow_act_events = slow_df.groupby("concept:name").size().rename("slow_events")
    slow_act_cases = (
        slow_df.groupby("concept:name")["case:concept:name"]
        .nunique()
        .rename("slow_cases")
    )
    fast_act_events = fast_df.groupby("concept:name").size().rename("fast_events")
    fast_act_cases = (
        fast_df.groupby("concept:name")["case:concept:name"]
        .nunique()
        .rename("fast_cases")
    )

    comp_df = (
        pd.concat(
            [slow_act_cases, slow_act_events, fast_act_cases, fast_act_events], axis=1
        )
        .fillna(0)
        .astype(np.int64)
        .reset_index()
        .rename(columns={"concept:name": "activity"})
    )

    comp_df["slow_case_pct"] = (
        (comp_df["slow_cases"] / slow_count * 100.0).round(2) if slow_count else 0.0
    )
    comp_df["fast_case_pct"] = (
        (comp_df["fast_cases"] / fast_count * 100.0).round(2) if fast_count else 0.0
    )
    comp_df["slow_events_per_case"] = np.where(
        comp_df["slow_cases"] > 0,
        (comp_df["slow_events"] / comp_df["slow_cases"]).round(2),
        0.0,
    )
    comp_df["fast_events_per_case"] = np.where(
        comp_df["fast_cases"] > 0,
        (comp_df["fast_events"] / comp_df["fast_cases"]).round(2),
        0.0,
    )
    comp_df["case_pct_diff"] = (
        comp_df["slow_case_pct"] - comp_df["fast_case_pct"]
    ).round(2)
    comp_df = comp_df.sort_values("case_pct_diff", ascending=False).reset_index(
        drop=True
    )

    return {
        "threshold_days": threshold_days,
        "total_cases": total_cases,
        "fast_count": fast_count,
        "fast_pct": fast_pct,
        "fast_mean_days": float(fast_cases["duration_days"].mean())
        if fast_count
        else 0.0,
        "slow_count": slow_count,
        "slow_pct": slow_pct,
        "slow_mean_days": float(slow_cases["duration_days"].mean())
        if slow_count
        else 0.0,
        "slow_max_days": float(slow_cases["duration_days"].max())
        if slow_count
        else 0.0,
        "slow_end_o_cancelled": slow_end_o_cancelled,
        "slow_end_o_cancelled_pct": (slow_end_o_cancelled / slow_count * 100.0)
        if slow_count
        else 0.0,
        "fast_end_o_cancelled": fast_end_o_cancelled,
        "comparison_table": comp_df,
        "slow_cases_table": slow_cases.sort_values(
            "duration_days", ascending=False
        ).reset_index(drop=True),
        "fast_cases_table": fast_cases,
    }


def get_case_trace(
    df: pd.DataFrame,
    case_id: str,
    *,
    case_index: Optional[Mapping[str, slice | np.ndarray]] = None,
) -> pd.DataFrame:
    """Extract ordered event timeline for a single case ID."""
    if case_index is None:
        sub = df[df["case:concept:name"] == str(case_id)]
    else:
        sub = df.iloc[case_index.get(str(case_id), slice(0, 0))]
    if sub.empty:
        return pd.DataFrame(
            columns=["step", "timestamp", "activity", "lifecycle", "resource"]
        )

    out = pd.DataFrame()
    out["step"] = np.arange(1, len(sub) + 1, dtype=np.int64)
    out["timestamp"] = sub["time:timestamp"].map(lambda ts: ts.isoformat(sep=" ")).to_numpy()
    out["activity"] = sub["concept:name"].astype(str).to_numpy()
    out["lifecycle"] = (
        sub["lifecycle:transition"].fillna("").astype(str).to_numpy()
        if "lifecycle:transition" in sub.columns
        else ""
    )
    out["resource"] = (
        sub["org:resource"].fillna("").astype(str).to_numpy()
        if "org:resource" in sub.columns
        else ""
    )
    standard = {*REQUIRED_COLUMNS, LIFECYCLE_COLUMN, "org:resource", *out.columns}
    for extra_col in sub.columns:
        if extra_col not in standard and not extra_col.startswith("case:"):
            out[extra_col] = sub[extra_col].astype("string").fillna("").to_numpy()
    return out


def run_full_analysis(
    file_path: str,
    progress_cb: Optional[Callable[[str, int], None]] = None,
    *, include_legacy_examples: bool = True,
) -> AnalysisBundle:
    """Load XES log and compute base tables & initial filter states."""

    def report(msg: str, pct: int) -> None:
        if progress_cb is not None:
            progress_cb(msg, pct)

    report("Reading and validating XES event log via PM4Py...", 15)
    df, validation = load_and_validate_xes(file_path)

    report("Computing per-case durations and log overview metrics...", 45)
    case_stats = compute_case_stats(df)
    case_offsets = {}
    start = 0
    # Normalization makes each case contiguous in the same order as case_stats.
    for case_id, event_count in zip(case_stats["case_id"], case_stats["event_count"]):
        stop = start + event_count
        case_offsets[case_id] = slice(start, stop)
        start = stop
    overview = compute_overview(df, case_stats)

    report("Computing duration and activity prevalence...", 80)
    ex_11_7, ex_11_15, ex_11_18, ex_11_22 = {}, {}, {}, {}
    if include_legacy_examples:
        ex_11_7 = analyze_11_7(df, case_stats)
        ex_11_15, ex_11_18 = analyze_11_15_and_11_18(df, case_stats)
        ex_11_22 = analyze_11_22(df, case_stats)
    fast_slow = analyze_fast_slow(df, case_stats)
    duration_histogram = np.histogram(case_stats["duration_days"], bins=50)

    report("Ready.", 100)
    return AnalysisBundle(
        file_path=validation["file_path"],
        file_name=validation["file_name"],
        df=df,
        validation=validation,
        case_stats=case_stats,
        overview=overview,
        ex_11_7=ex_11_7,
        ex_11_15=ex_11_15,
        ex_11_18=ex_11_18,
        ex_11_22=ex_11_22,
        fast_slow=fast_slow,
        case_offsets=case_offsets,
        duration_histogram=duration_histogram,
    )


def analyze_event_log(
    file_path: str, progress_cb: Optional[Callable[[str, int], None]] = None,
) -> AnalysisBundle:
    return run_full_analysis(file_path, progress_cb, include_legacy_examples=False)


def build_overall_summary_rows(
    bundle: AnalysisBundle, *, include_legacy_examples: bool = True,
) -> List[Dict[str, Any]]:
    """Build consolidated summary table for CSV export."""
    total_cases = bundle.overview["total_cases"]
    rows: List[Dict[str, Any]] = []
    if include_legacy_examples and bundle.ex_11_7:
        for _, r in bundle.ex_11_7["summary_table"].iterrows():
            rows.append(
                {
                    "analysis_category": "Activity & Endpoint Filter",
                    "filter_rule": r["filter_rule"],
                    "case_count": r["case_count"],
                    "denominator_cases": total_cases,
                    "percentage": f"{r['case_pct']:.2f}%",
                    "mean_cycle_time_days": f"{r['mean_cycle_time_days']:.2f}",
                }
            )

        rows.append(
            {
                "analysis_category": "Rework Filter (Any Resource)",
                "filter_rule": bundle.ex_11_15["filter_rule"],
                "case_count": bundle.ex_11_15["case_count"],
                "denominator_cases": total_cases,
                "percentage": f"{bundle.ex_11_15['case_pct']:.4f}%",
                "mean_cycle_time_days": "-",
            }
        )
        rows.append(
            {
                "analysis_category": "Rework Filter (Same Resource)",
                "filter_rule": bundle.ex_11_18["filter_rule"],
                "case_count": bundle.ex_11_18["case_count"],
                "denominator_cases": total_cases,
                "percentage": f"{bundle.ex_11_18['case_pct']:.4f}%",
                "mean_cycle_time_days": "-",
            }
        )
        rows.append(
            {
                "analysis_category": "Sequence Filter (Eventually Follows)",
                "filter_rule": bundle.ex_11_22["filter_rule"],
                "case_count": bundle.ex_11_22["case_count"],
                "denominator_cases": bundle.ex_11_22["denominator_total_cases"],
                "percentage": f"{bundle.ex_11_22['percentage']:.2f}%",
                "mean_cycle_time_days": "-",
            }
        )
    rows.append(
        {
            "analysis_category": "Duration Split (Fast Cases)",
            "filter_rule": f"Case duration < {bundle.fast_slow['threshold_days']} days",
            "case_count": bundle.fast_slow["fast_count"],
            "denominator_cases": total_cases,
            "percentage": f"{bundle.fast_slow['fast_pct']:.2f}%",
            "mean_cycle_time_days": f"{bundle.fast_slow['fast_mean_days']:.2f}",
        }
    )
    rows.append(
        {
            "analysis_category": "Duration Split (Slow Cases)",
            "filter_rule": f"Case duration >= {bundle.fast_slow['threshold_days']} days",
            "case_count": bundle.fast_slow["slow_count"],
            "denominator_cases": total_cases,
            "percentage": f"{bundle.fast_slow['slow_pct']:.2f}%",
            "mean_cycle_time_days": f"{bundle.fast_slow['slow_mean_days']:.2f}",
        }
    )
    return rows


def export_summary_csv(bundle: AnalysisBundle, output_path: str) -> None:
    """Save the exercise summary with the original CSV fields."""
    export_summary_rows(build_overall_summary_rows(bundle), output_path)
