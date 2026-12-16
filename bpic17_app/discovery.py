"""PM4Py Process Discovery (DFG, Alpha, Heuristics, Inductive) & Sugiyama hierarchical layout."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from math import isfinite
from time import perf_counter
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd
import pm4py

from bpic17_app.evaluation import DiscoveredPetriNet

from bpic17_app.analyzer import (
    LIFECYCLE_COLUMN,
    REQUIRED_COLUMNS,
    lifecycle_mask,
    normalize_timestamps,
)

START_NODE_ID = "boundary::start"
END_NODE_ID = "boundary::end"
PM4PY_START_TIMESTAMP = "start_timestamp"


@dataclass
class GraphNode:
    id: str
    label: str
    kind: str  # start, end, activity, place, transition, tau, operator
    x: float = 0.0
    y: float = 0.0
    subtitle: str = ""
    heat: float = 0.0
    detail: str = ""
    initial_tokens: int = 0
    final_tokens: int = 0


@dataclass
class GraphEdge:
    source: str
    target: str
    label: str = ""
    weight: float = 1.0
    heat: float = 0.0
    detail: str = ""


@dataclass
class DiscoveryResult:
    algorithm: str
    nodes: List[GraphNode]
    edges: List[GraphEdge]
    table_df: pd.DataFrame
    kpis: List[Tuple[str, str, str]] = field(default_factory=list)
    direction: str = "LR"
    notice: str = ""
    petri_net: DiscoveredPetriNet | None = None


def _activity_node_id(activity: str) -> str:
    return f"activity::{activity}"


def _format_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "Unavailable"
    if seconds == 0:
        return "0 s"
    sign = "−" if seconds < 0 else ""
    seconds = abs(seconds)
    if seconds >= 86400:
        return f"{sign}{seconds / 86400.0:.1f} d"
    if seconds >= 3600:
        return f"{sign}{seconds / 3600.0:.1f} h"
    if seconds >= 60:
        return f"{sign}{seconds / 60.0:.1f} m"
    return f"{sign}{seconds:.1f} s"


def _performance_mean(value: Any) -> Optional[float]:
    if isinstance(value, dict):
        value = value.get("mean")
    if value is None or pd.isna(value):
        return None
    seconds = float(value)
    return seconds if isfinite(seconds) else None


def prepare_discovery_log(
    df: pd.DataFrame,
    lifecycle: str = "complete",
    top_k_variants: int = 20,
) -> Tuple[pd.DataFrame, int, int]:
    """Give PM4Py an owned projection with only discovery and ordering attributes."""
    total_cases = int(df["case:concept:name"].nunique())
    columns = list(REQUIRED_COLUMNS)
    columns.extend(
        column for column in (LIFECYCLE_COLUMN, PM4PY_START_TIMESTAMP, "@@index")
        if column in df.columns
    )
    mask, notice = lifecycle_mask(df, lifecycle)
    if notice:
        return df.iloc[:0].loc[:, columns].copy(), 0, total_cases
    sub = df.loc[:, columns].copy() if mask is None else df.loc[mask, columns].copy()
    if PM4PY_START_TIMESTAMP in sub:
        sub[PM4PY_START_TIMESTAMP] = normalize_timestamps(sub[PM4PY_START_TIMESTAMP])
    if top_k_variants and top_k_variants > 0 and not sub.empty:
        sub = pm4py.filter_variants_top_k(sub, int(top_k_variants))

    kept_cases = int(sub["case:concept:name"].nunique()) if not sub.empty else 0
    return sub, kept_cases, total_cases


def compute_sugiyama_layout(
    nodes: List[GraphNode],
    edges: List[GraphEdge],
    direction: str = "LR",
) -> None:
    """Assign hierarchical (x, y) coordinates via cycle-breaking + longest-path layering + barycenter ordering."""
    if not nodes:
        return

    node_map = {n.id: n for n in nodes}
    adj: Dict[str, List[str]] = defaultdict(list)
    for e in edges:
        if e.source != e.target and e.source in node_map and e.target in node_map:
            adj[e.source].append(e.target)

    # 1. Cycle breaking via DFS to collect DAG edges
    visited: Set[str] = set()
    in_stack: Set[str] = set()
    dag_adj: Dict[str, List[str]] = defaultdict(list)
    dag_rev: Dict[str, List[str]] = defaultdict(list)

    # Start DFS from start/source nodes first
    in_deg = defaultdict(int)
    for u, vs in adj.items():
        for v in vs:
            in_deg[v] += 1

    start_order = sorted(
        [n.id for n in nodes],
        key=lambda nid: (
            0 if node_map[nid].kind == "start" else (2 if node_map[nid].kind == "end" else 1),
            in_deg[nid],
            nid,
        ),
    )

    for nid in start_order:
        if nid in visited:
            continue
        visited.add(nid)
        in_stack.add(nid)
        stack = [(nid, iter(adj[nid]))]
        while stack:
            source, children = stack[-1]
            target = next(children, None)
            if target is None:
                in_stack.remove(source)
                stack.pop()
                continue
            if target in in_stack:
                continue  # back-edge skipped for layering
            dag_adj[source].append(target)
            dag_rev[target].append(source)
            if target not in visited:
                visited.add(target)
                in_stack.add(target)
                stack.append((target, iter(adj[target])))

    # 2. Longest-path layer assignment (Kahn topological order)
    dag_in = {n.id: 0 for n in nodes}
    for u, vs in dag_adj.items():
        for v in vs:
            dag_in[v] += 1

    queue = [nid for nid in start_order if dag_in[nid] == 0]
    layer: Dict[str, int] = {nid: 0 for nid in queue}
    idx = 0
    while idx < len(queue):
        u = queue[idx]
        idx += 1
        for v in dag_adj.get(u, []):
            layer[v] = max(layer.get(v, 0), layer[u] + 1)
            dag_in[v] -= 1
            if dag_in[v] == 0:
                queue.append(v)

    for n in nodes:
        if n.id not in layer:
            layer[n.id] = 0

    max_layer = max(layer.values()) if layer else 0
    for n in nodes:
        if n.kind == "start":
            layer[n.id] = 0
        elif n.kind == "end" and max_layer > 0:
            layer[n.id] = max_layer

    layers: Dict[int, List[str]] = defaultdict(list)
    for nid, lv in layer.items():
        layers[lv].append(nid)
    for lv in layers:
        layers[lv].sort()

    # 3. Barycenter crossing minimization (4 sweeps)
    sorted_lvs = sorted(layers.keys())
    pos_in_layer = {
        nid: i for lv in sorted_lvs for i, nid in enumerate(layers[lv])
    }

    def order_layer(lv: int, neighbors: Dict[str, List[str]]) -> None:
        def barycenter(nid: str) -> float:
            connected = neighbors.get(nid)
            if not connected:
                return pos_in_layer[nid]
            return sum(pos_in_layer[other] for other in connected) / len(connected)

        layer_nodes = layers[lv]
        layer_nodes.sort(key=barycenter)
        pos_in_layer.update((nid, i) for i, nid in enumerate(layer_nodes))

    for _ in range(4):
        for lv in sorted_lvs[1:]:
            order_layer(lv, dag_rev)
        for lv in reversed(sorted_lvs[:-1]):
            order_layer(lv, dag_adj)

    # 4. Coordinate assignment
    if direction == "TB":
        x_gap, y_gap = 200.0, 125.0
        for lv in sorted_lvs:
            row = layers[lv]
            width = (len(row) - 1) * x_gap
            for i, nid in enumerate(row):
                node_map[nid].x = i * x_gap - width / 2.0
                node_map[nid].y = lv * y_gap
    else:
        x_gap, y_gap = 250.0, 105.0
        for lv in sorted_lvs:
            col = layers[lv]
            height = (len(col) - 1) * y_gap
            for i, nid in enumerate(col):
                node_map[nid].x = lv * x_gap
                node_map[nid].y = i * y_gap - height / 2.0


def _petri_net_to_graph(
    net: Any,
    im: Any,
    fm: Any,
    *,
    include_element_rows: bool = False,
) -> Tuple[List[GraphNode], List[GraphEdge], List[Dict[str, Any]]]:
    nodes: List[GraphNode] = []
    edges: List[GraphEdge] = []
    in_deg = defaultdict(int)
    out_deg = defaultdict(int)

    for arc in net.arcs:
        in_deg[arc.target] += 1
        out_deg[arc.source] += 1

    table_rows = []
    for p in net.places:
        nid = f"p::{p.name}"
        initial, final = int(im.get(p, 0)), int(fm.get(p, 0))
        lbl = " / ".join(label for label, tokens in (("Initial", initial), ("Final", final)) if tokens)
        nodes.append(
            GraphNode(
                id=nid,
                label=lbl,
                kind="place",
                detail=f"Place: {p.name} | Initial tokens: {initial} | Final tokens: {final}",
                initial_tokens=initial,
                final_tokens=final,
            )
        )
        if include_element_rows:
            table_rows.append(
                {
                    "element_type": "Place",
                    "name": p.name,
                    "label": lbl or p.name,
                    "in_degree": in_deg[p],
                    "out_degree": out_deg[p],
                    "initial_tokens": initial,
                    "final_tokens": final,
                }
            )

    for t in net.transitions:
        nid = f"t::{t.name}"
        is_tau = t.label is None
        kind = "tau" if is_tau else "transition"
        lbl = "τ" if is_tau else str(t.label)
        nodes.append(
            GraphNode(
                id=nid,
                label=lbl,
                kind=kind,
                detail=(
                    f"Silent Transition (τ): {t.name}"
                    if is_tau
                    else f"Transition: {lbl} | in={in_deg[t]}, out={out_deg[t]}"
                ),
            )
        )
        if include_element_rows:
            table_rows.append(
                {
                    "element_type": "Silent Transition (tau)" if is_tau else "Transition",
                    "name": t.name,
                    "label": lbl,
                    "in_degree": in_deg[t],
                    "out_degree": out_deg[t],
                }
            )

    for arc in net.arcs:
        src_prefix = "p::" if arc.source in net.places else "t::"
        tgt_prefix = "p::" if arc.target in net.places else "t::"
        edges.append(
            GraphEdge(
                source=f"{src_prefix}{arc.source.name}",
                target=f"{tgt_prefix}{arc.target.name}",
                label=str(arc.weight) if arc.weight != 1 else "",
                weight=float(arc.weight),
                heat=0.25,
                detail=f"{arc.source.name} → {arc.target.name}",
            )
        )

    compute_sugiyama_layout(nodes, edges, direction="LR")
    return nodes, edges, table_rows


def discover_process_model(
    df: pd.DataFrame,
    algorithm: str = "dfg_frequency",
    lifecycle: str = "complete",
    top_k_variants: int = 20,
    min_edge_freq: int = 1,
    dependency_threshold: float = 0.5,
    noise_threshold: float = 0.2,
) -> DiscoveryResult:
    """Run selected PM4Py discovery algorithm and return laid-out graph + table + KPIs."""
    sub_df, kept_cases, total_cases = prepare_discovery_log(
        df, lifecycle=lifecycle, top_k_variants=top_k_variants
    )
    if sub_df.empty:
        _, notice = lifecycle_mask(df, lifecycle)
        return DiscoveryResult(
            algorithm=algorithm,
            nodes=[],
            edges=[],
            table_df=pd.DataFrame(),
            kpis=[("Cases Used", "0", f"of {total_cases:,}")],
            notice=notice or "No events available for discovery.",
        )

    act_counts = sub_df["concept:name"].value_counts().to_dict()
    max_act_count = max(act_counts.values()) if act_counts else 1
    case_coverage = (kept_cases / total_cases * 100.0) if total_cases else 0.0

    # ------------------------------------------------------------------
    # 1. DFG (Frequency or Performance)
    # ------------------------------------------------------------------
    if algorithm in ("dfg_frequency", "dfg_performance"):
        has_start_timestamp = PM4PY_START_TIMESTAMP in sub_df.columns
        if has_start_timestamp:
            # Use the pandas DFG adapter's chronology for endpoint counts as well.
            sub_df = sub_df.sort_values(
                ["case:concept:name", PM4PY_START_TIMESTAMP, "time:timestamp"]
            )
        freq_dfg, start_acts, end_acts = pm4py.discover_dfg(sub_df)
        perf_dfg: Dict[Tuple[str, str], Any] = {}
        is_performance = algorithm == "dfg_performance"
        if is_performance:
            perf_dfg, _, _ = pm4py.discover_performance_dfg(sub_df)

        filtered_edges = [
            (pair, cnt) for pair, cnt in freq_dfg.items() if cnt >= min_edge_freq
        ]
        used_acts: Set[str] = set()
        for (a, b), _ in filtered_edges:
            used_acts.add(a)
            used_acts.add(b)
        for a, cnt in start_acts.items():
            if cnt >= min_edge_freq:
                used_acts.add(a)
        for a, cnt in end_acts.items():
            if cnt >= min_edge_freq:
                used_acts.add(a)
        if not used_acts:
            used_acts = set(act_counts.keys())

        nodes: List[GraphNode] = [
            GraphNode(id=START_NODE_ID, label="Start", kind="start", detail="Process Start"),
            GraphNode(id=END_NODE_ID, label="End", kind="end", detail="Process End"),
        ]
        for act in sorted(used_acts):
            cnt = int(act_counts.get(act, 0))
            nodes.append(
                GraphNode(
                    id=_activity_node_id(act),
                    label=act,
                    kind="activity",
                    subtitle=f"{cnt:,}",
                    heat=min(cnt / max_act_count, 1.0),
                    detail=f"Activity: {act} | Events: {cnt:,}",
                )
            )

        edges: List[GraphEdge] = []
        table_rows = []

        max_freq = max((cnt for _, cnt in filtered_edges), default=None)
        perf_means = {
            pair: _performance_mean(perf_dfg.get(pair)) for pair, _ in filtered_edges
        } if is_performance else {}
        max_perf = max((val for val in perf_means.values() if val is not None), default=None)

        for a, cnt in start_acts.items():
            if a in used_acts and cnt >= min_edge_freq:
                edges.append(
                    GraphEdge(
                        source=START_NODE_ID,
                        target=_activity_node_id(a),
                        label=f"{cnt:,}",
                        weight=float(cnt),
                        heat=0.2,
                        detail=f"Start → {a} ({cnt:,} cases)",
                    )
                )

        for (a, b), cnt in filtered_edges:
            if is_performance:
                mean_sec = perf_means[(a, b)]
                heat = max(0.0, mean_sec / max_perf) if (
                    mean_sec is not None and max_perf is not None and max_perf > 0
                ) else 0.0
                lbl = _format_duration(mean_sec)
                detail = f"{a} → {b} | Mean elapsed gap: {lbl} | Freq: {cnt:,}"
                table_rows.append(
                    {
                        "source": a,
                        "target": b,
                        "frequency": int(cnt),
                        "mean_hours": round(mean_sec / 3600.0, 2) if mean_sec is not None else None,
                        "mean_days": round(mean_sec / 86400.0, 3) if mean_sec is not None else None,
                    }
                )
            else:
                heat = cnt / max_freq if max_freq else 0.0
                lbl = f"{cnt:,}"
                detail = f"{a} → {b} | Freq: {cnt:,}"
                table_rows.append(
                    {
                        "source": a,
                        "target": b,
                        "frequency": int(cnt),
                    }
                )
            edges.append(
                GraphEdge(
                    source=_activity_node_id(a),
                    target=_activity_node_id(b),
                    label=lbl,
                    weight=float(cnt),
                    heat=heat,
                    detail=detail,
                )
            )

        for a, cnt in end_acts.items():
            if a in used_acts and cnt >= min_edge_freq:
                edges.append(
                    GraphEdge(
                        source=_activity_node_id(a),
                        target=END_NODE_ID,
                        label=f"{cnt:,}",
                        weight=float(cnt),
                        heat=0.2,
                        detail=f"{a} → End ({cnt:,} cases)",
                    )
                )

        compute_sugiyama_layout(nodes, edges, direction="LR")
        columns = ["source", "target", "frequency"]
        if is_performance:
            columns.extend(["mean_hours", "mean_days"])
        table_df = pd.DataFrame(table_rows, columns=columns)
        if not table_df.empty:
            sort_col = "mean_days" if is_performance else "frequency"
            table_df = table_df.sort_values(sort_col, ascending=False).reset_index(
                drop=True
            )

        notices = []
        if len(filtered_edges) < len(freq_dfg):
            notices.append(
                f"Frequency threshold shows {len(filtered_edges):,} of {len(freq_dfg):,} activity pairs."
            )
        elif not freq_dfg:
            notices.append("No directly-following activity pairs.")
        boundary_count = len(start_acts) + len(end_acts)
        shown_boundaries = len(edges) - len(filtered_edges)
        if shown_boundaries < boundary_count:
            notices.append(f"Shows {shown_boundaries:,} of {boundary_count:,} start and end links.")
        peak_value = "—"
        peak_description = "No eligible activity edges"
        if filtered_edges:
            if is_performance:
                peak_value = _format_duration(max_perf)
                peak_description = "Largest mean elapsed gap"
            else:
                peak_value = f"{max_freq:,}"
                peak_description = "Highest edge frequency"
        if is_performance:
            target_time = (
                "the next event's start timestamp" if has_start_timestamp else "the next event timestamp"
            )
            notices.append(f"Mean elapsed gap uses the source event timestamp and {target_time}.")

        kpis = [
            ("Cases Covered", f"{kept_cases:,}", f"{case_coverage:.1f}% of {total_cases:,}"),
            ("Activities", f"{len(used_acts):,}", f"Lifecycle: {lifecycle}"),
            ("DFG Edges", f"{len(filtered_edges):,}", f"Min freq ≥ {min_edge_freq:,}"),
            ("Peak Metric", peak_value, peak_description),
        ]
        return DiscoveryResult(
            algorithm=algorithm,
            nodes=nodes,
            edges=edges,
            table_df=table_df,
            kpis=kpis,
            direction="LR",
            notice=" ".join(notices),
        )

    # ------------------------------------------------------------------
    # 2. Alpha Miner
    # ------------------------------------------------------------------
    if algorithm == "alpha":
        # PM4Py's Alpha path adds a helper column. Keep the input's original
        # schema for evaluation while sharing the unmodified event columns.
        mining_log = sub_df.copy(deep=False)
        started = perf_counter()
        net, im, fm = pm4py.discover_petri_net_alpha(mining_log)
        discovery_seconds = perf_counter() - started
        nodes, edges, _ = _petri_net_to_graph(net, im, fm)

        # Build footprint / causal relation table from directly-follows relation
        freq_dfg, _, _ = pm4py.discover_dfg(mining_log)
        observed_pairs = sorted({
            (min(a, b), max(a, b)) for (a, b), count in freq_dfg.items()
            if a != b and count > 0
        })
        rel_rows = []
        causal_cnt = 0
        parallel_cnt = 0
        for a, b in observed_pairs:
            ab = int(freq_dfg.get((a, b), 0))
            ba = int(freq_dfg.get((b, a), 0))
            if ab > 0 and ba > 0:
                rel = "|| (Bidirectional)"
                parallel_cnt += 1
            else:
                rel = "→ (Causal A → B)" if ab > 0 else "← (Causal B → A)"
                causal_cnt += 1
            rel_rows.append({
                "activity_a": a,
                "activity_b": b,
                "count_a_to_b": ab,
                "count_b_to_a": ba,
                "alpha_relation": rel,
            })
        rel_df = pd.DataFrame(rel_rows)
        if not rel_df.empty:
            rel_df = rel_df.sort_values(
                ["count_a_to_b", "count_b_to_a"], ascending=False
            ).reset_index(drop=True)

        kpis = [
            ("Cases Covered", f"{kept_cases:,}", f"{case_coverage:.1f}% of {total_cases:,}"),
            ("Places", f"{len(net.places):,}", f"Init: {len(im)} | Final: {len(fm)}"),
            ("Transitions", f"{len(net.transitions):,}", f"Arcs: {len(net.arcs):,}"),
            ("Footprint Pairs", f"{causal_cnt:,} → | {parallel_cnt:,} ||", "One-way and bidirectional"),
        ]
        return DiscoveryResult(
            algorithm=algorithm,
            nodes=nodes,
            edges=edges,
            table_df=rel_df,
            kpis=kpis,
            direction="LR",
            notice=(
                "Alpha treats bidirectional pairs as parallel evidence. "
                "Short loops can produce the same pattern."
            ),
            petri_net=DiscoveredPetriNet(
                net, im, fm, sub_df, algorithm, lifecycle, top_k_variants, None,
                kept_cases, len(sub_df), len(act_counts), pm4py.__version__, discovery_seconds,
            ),
        )

    # ------------------------------------------------------------------
    # 3. Heuristics Miner
    # ------------------------------------------------------------------
    if algorithm == "heuristics":
        start_disc = perf_counter()
        heu_net = pm4py.discover_heuristics_net(
            sub_df,
            dependency_threshold=float(dependency_threshold),
            min_act_count=1,
            min_dfg_occurrences=max(1, int(min_edge_freq)),
        )
        disc_seconds = perf_counter() - start_disc

        # --- Convert Heuristics Net to Petri net for evaluation ---
        petri_net_obj: pm4py.objects.petri_net.obj.PetriNet | None = None
        initial: pm4py.objects.petri_net.obj.Marking | None = None
        final: pm4py.objects.petri_net.obj.Marking | None = None
        conversion_notice: str = ""

        try:
            petri_res = pm4py.convert_to_petri_net(heu_net)
            if isinstance(petri_res, tuple) and len(petri_res) >= 3:
                petri_net_obj, initial, final = petri_res[0], petri_res[1], petri_res[2]
                # Quick soundness check for notice
                try:
                    sound = pm4py.check_soundness(petri_net_obj, initial, final)
                    conversion_notice = (
                        f"Heuristics Net → Petri net converted. Soundness: {'Sound' if sound else 'Not Sound'}. "
                        "Evaluation will compute all five metrics."
                    )
                except Exception:
                    conversion_notice = (
                        "Heuristics Net → Petri net converted. Soundness diagnostics unavailable."
                    )
            else:
                conversion_notice = "Heuristics Net conversion returned unexpected result."
        except Exception as e:
            conversion_notice = f"Heuristics Net → Petri net conversion failed: {type(e).__name__}: {e}"
            petri_net_obj = None

        # Build DiscoveredPetriNet if conversion succeeded
        petri_net: DiscoveredPetriNet | None = None
        if petri_net_obj is not None and initial is not None and final is not None:
            cases = int(sub_df["case:concept:name"].nunique()) if not sub_df.empty else 0
            events = int(sub_df.shape[0]) if not sub_df.empty else 0
            activities = int(sub_df["concept:name"].nunique()) if "concept:name" in sub_df.columns else 0
            petri_net = DiscoveredPetriNet(
                net=petri_net_obj,
                initial=initial,
                final=final,
                log=sub_df,
                algorithm="heuristics",
                lifecycle=lifecycle,
                top_k_variants=top_k_variants,
                noise_threshold=noise_threshold,
                cases=cases,
                events=events,
                activities=activities,
                pm4py_version=pm4py.__version__,
                discovery_seconds=disc_seconds,
            )

        # --- Graphical rendering (Heuristics Net view) ---
        nodes = [
            GraphNode(id=START_NODE_ID, label="Start", kind="start", detail="Process Start"),
            GraphNode(id=END_NODE_ID, label="End", kind="end", detail="Process End"),
        ]
        used_acts = set(heu_net.nodes.keys())
        for act in sorted(used_acts):
            cnt = int(heu_net.activities_occurrences.get(act, act_counts.get(act, 0)))
            nodes.append(
                GraphNode(
                    id=_activity_node_id(act),
                    label=act,
                    kind="activity",
                    subtitle=f"{cnt:,}",
                    heat=min(cnt / max_act_count, 1.0),
                    detail=f"Activity: {act} | Occurrences: {cnt:,}",
                )
            )

        edges = []
        table_rows = []

        # Start & End activities from heuristics net
        if heu_net.start_activities:
            for a, cnt in heu_net.start_activities[0].items():
                if a in used_acts:
                    edges.append(
                        GraphEdge(
                            source=START_NODE_ID,
                            target=_activity_node_id(a),
                            label=f"{cnt:,}",
                            weight=float(cnt),
                            heat=0.2,
                            detail=f"Start → {a} ({cnt:,})",
                        )
                    )
        if heu_net.end_activities:
            for a, cnt in heu_net.end_activities[0].items():
                if a in used_acts:
                    edges.append(
                        GraphEdge(
                            source=_activity_node_id(a),
                            target=END_NODE_ID,
                            label=f"{cnt:,}",
                            weight=float(cnt),
                            heat=0.2,
                            detail=f"{a} → End ({cnt:,})",
                        )
                    )

        for act, node_obj in heu_net.nodes.items():
            for out_node in node_obj.output_connections:
                tgt = out_node.node_name
                if tgt not in used_acts:
                    continue
                freq = int(heu_net.dfg_matrix.get(act, {}).get(tgt, 0))
                dep = float(heu_net.dependency_matrix.get(act, {}).get(tgt, 0.0))
                edges.append(
                    GraphEdge(
                        source=_activity_node_id(act),
                        target=_activity_node_id(tgt),
                        label=f"{freq:,} ({dep:.2f})",
                        weight=float(freq),
                        heat=max(0.0, min(dep, 1.0)),
                        detail=f"{act} → {tgt} | Freq: {freq:,} | Dependency: {dep:.3f}",
                    )
                )
                table_rows.append(
                    {
                        "source": act,
                        "target": tgt,
                        "frequency": freq,
                        "dependency_score": round(dep, 4),
                    }
                )

        compute_sugiyama_layout(nodes, edges, direction="LR")
        table_df = pd.DataFrame(table_rows)
        if not table_df.empty:
            table_df = table_df.sort_values(
                ["dependency_score", "frequency"], ascending=False
            ).reset_index(drop=True)

        kpis = [
            ("Cases Covered", f"{kept_cases:,}", f"{case_coverage:.1f}% of {total_cases:,}"),
            ("Nodes", f"{len(used_acts):,}", f"Min DFG occurrences setting: {min_edge_freq:,}"),
            ("Dependency Edges", f"{len(table_rows):,}", f"Threshold setting: {dependency_threshold:.2f}"),
            (
                "Avg Dependency",
                f"{table_df['dependency_score'].mean():.3f}" if not table_df.empty else "—",
                "Displayed dependency edges",
            ),
        ]

        # Evaluation notice
        eval_notice = conversion_notice or "Heuristics Miner discovered; evaluation via converted Petri net."

        return DiscoveryResult(
            algorithm=algorithm,
            nodes=nodes,
            edges=edges,
            table_df=table_df,
            kpis=kpis,
            direction="LR",
            notice=eval_notice,
            petri_net=petri_net,
        )

    # ------------------------------------------------------------------
    # 4. Inductive Miner (Petri Net)
    # ------------------------------------------------------------------
    if algorithm == "inductive_petri":
        mining_log = sub_df.copy(deep=False)
        started = perf_counter()
        net, im, fm = pm4py.discover_petri_net_inductive(
            mining_log, noise_threshold=float(noise_threshold)
        )
        discovery_seconds = perf_counter() - started
        nodes, edges, element_rows = _petri_net_to_graph(net, im, fm, include_element_rows=True)
        tau_cnt = sum(1 for t in net.transitions if t.label is None)
        vis_cnt = len(net.transitions) - tau_cnt
        kpis = [
            ("Cases Covered", f"{kept_cases:,}", f"{case_coverage:.1f}% of {total_cases:,}"),
            ("Places", f"{len(net.places):,}", f"Noise threshold: {noise_threshold:.2f}"),
            ("Visible Transitions", f"{vis_cnt:,}", f"Silent (τ): {tau_cnt:,}"),
            ("Arcs", f"{len(net.arcs):,}", "Inductive Miner Petri net"),
        ]
        return DiscoveryResult(
            algorithm=algorithm,
            nodes=nodes,
            edges=edges,
            table_df=pd.DataFrame(element_rows),
            kpis=kpis,
            direction="LR",
            petri_net=DiscoveredPetriNet(
                net, im, fm, sub_df, algorithm, lifecycle, top_k_variants, noise_threshold,
                kept_cases, len(sub_df), len(act_counts), pm4py.__version__, discovery_seconds,
            ),
        )

    # ------------------------------------------------------------------
    # 5. Inductive Miner (Process Tree)
    # ------------------------------------------------------------------
    if algorithm == "inductive_tree":
        tree = pm4py.discover_process_tree_inductive(
            sub_df, noise_threshold=float(noise_threshold)
        )
        nodes = []
        edges = []
        table_rows = []
        next_leaf_x = 0.0
        graph_children: Dict[str, List[GraphNode]] = defaultdict(list)
        pending = [(tree, None, 0, None)]

        while pending:
            node, parent_id, depth, child_order = pending.pop()
            nid = f"pt_{len(nodes) + 1}"
            if node.operator is not None:
                op_str = str(node.operator)
                kind = "operator"
                lbl = op_str
                detail = f"Operator: {op_str} | Children: {len(node.children)}"
            elif node.label is None:
                kind = "tau"
                lbl = "τ"
                detail = "Silent leaf (τ)"
            else:
                kind = "activity"
                lbl = str(node.label)
                cnt = int(act_counts.get(lbl, 0))
                detail = f"Activity: {lbl} | Events: {cnt:,}"

            if child_order is not None:
                detail = f"{detail} | Child {child_order}"
            graph_node = GraphNode(
                id=nid,
                label=lbl,
                kind=kind,
                y=depth * 125.0,
                heat=0.5 if kind == "operator" else 0.3,
                detail=detail,
            )
            nodes.append(graph_node)
            table_rows.append(
                {
                    "node_id": nid,
                    "depth": depth,
                    "kind": kind,
                    "label": lbl,
                    "parent": parent_id or "-",
                    "child_order": child_order,
                }
            )
            if parent_id is not None:
                graph_children[parent_id].append(graph_node)
                edges.append(
                    GraphEdge(
                        source=parent_id,
                        target=nid,
                        label="",
                        weight=1.0,
                        heat=0.35,
                        detail=f"{parent_id} → {nid} | Child {child_order}",
                    )
                )
            if node.children:
                # The stack visits children in their original left-to-right order.
                pending.extend(
                    (node.children[i], nid, depth + 1, i + 1)
                    for i in range(len(node.children) - 1, -1, -1)
                )
            else:
                graph_node.x = next_leaf_x
                next_leaf_x += 245.0
        for graph_node in reversed(nodes):
            children = graph_children.get(graph_node.id)
            if children:
                graph_node.x = (children[0].x + children[-1].x) / 2.0
        table_df = pd.DataFrame(table_rows)
        table_df["child_order"] = table_df["child_order"].astype("Int64")

        op_cnt = sum(1 for n in nodes if n.kind == "operator")
        tau_cnt = sum(1 for n in nodes if n.kind == "tau")
        leaf_cnt = sum(1 for n in nodes if n.kind == "activity")
        kpis = [
            ("Cases Covered", f"{kept_cases:,}", f"{case_coverage:.1f}% of {total_cases:,}"),
            ("Operators", f"{op_cnt:,}", f"Noise threshold: {noise_threshold:.2f}"),
            ("Activity Leaves", f"{leaf_cnt:,}", f"Silent (τ) leaves: {tau_cnt:,}"),
            ("Total Tree Nodes", f"{len(nodes):,}", "Process Tree"),
        ]
        return DiscoveryResult(
            algorithm=algorithm,
            nodes=nodes,
            edges=edges,
            table_df=table_df,
            kpis=kpis,
            direction="TB",
        )

    raise ValueError(f"Unsupported discovery algorithm: {algorithm}")
