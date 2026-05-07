from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, List, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _rolling_mean(values: Sequence[float], window: int) -> List[float]:
    if window <= 1:
        return [float(v) for v in values]
    out: List[float] = []
    for i in range(len(values)):
        start = max(0, i - window + 1)
        chunk = values[start : i + 1]
        out.append(sum(float(v) for v in chunk) / len(chunk))
    return out


def _cumulative_mean(values: Iterable[float]) -> List[float]:
    out: List[float] = []
    total = 0.0
    n = 0
    for v in values:
        total += float(v)
        n += 1
        out.append(total / n)
    return out


def _latest_run_id(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT run_id FROM runs ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise RuntimeError("No evaluation runs found in SQLite DB.")
    return str(row[0])


def _load_rows(conn: sqlite3.Connection, run_id: str) -> List[sqlite3.Row]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
            row_idx, query_id, latency_ms, throughput_qps, is_correct,
            retrieval_hit, recall_at_k, faithfulness, citation_strict_correct,
            false_allow, false_block, lifecycle_compliant, stale_leakage,
            jurisdiction_alignment, topic_alignment, reasoner_consistency,
            ontology_constraint_violations
        FROM query_results
        WHERE run_id = ?
        ORDER BY row_idx
        """,
        (run_id,),
    ).fetchall()
    if not rows:
        raise RuntimeError(f"No query_results found for run_id={run_id}")
    return rows


def _load_summary(conn: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM run_metrics WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"No run_metrics found for run_id={run_id}")
    return dict(row)


def _save_plot(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=180)
    plt.close(fig)


def generate_plots(
    db_path: Path,
    run_id: str,
    output_dir: Path,
    rolling_window: int,
) -> None:
    conn = sqlite3.connect(db_path)
    rows = _load_rows(conn, run_id)
    summary = _load_summary(conn, run_id)

    idx = [int(r["row_idx"]) for r in rows]
    latency = [float(r["latency_ms"]) for r in rows]
    throughput = [float(r["throughput_qps"]) for r in rows]
    accuracy_bits = [float(r["is_correct"]) for r in rows]
    hit_bits = [float(r["retrieval_hit"]) for r in rows]
    recall_bits = [float(r["recall_at_k"]) for r in rows]
    faith = [float(r["faithfulness"]) for r in rows]
    citation_strict = [float(r["citation_strict_correct"]) for r in rows]

    latency_roll = _rolling_mean(latency, rolling_window)
    throughput_roll = _rolling_mean(throughput, rolling_window)
    hit_roll = _rolling_mean(hit_bits, rolling_window)
    recall_roll = _rolling_mean(recall_bits, rolling_window)
    faith_roll = _rolling_mean(faith, rolling_window)
    cite_roll = _rolling_mean(citation_strict, rolling_window)

    cum_acc = _cumulative_mean(accuracy_bits)
    cum_hit = _cumulative_mean(hit_bits)
    cum_recall = _cumulative_mean(recall_bits)
    cum_cite = _cumulative_mean(citation_strict)

    figures_dir = output_dir / "figures"

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(idx, latency, color="#9aa0a6", linewidth=1, label="latency_ms")
    ax.plot(idx, latency_roll, color="#1f77b4", linewidth=2, label=f"rolling_mean_{rolling_window}")
    ax.set_title("Latency Per Query")
    ax.set_xlabel("Query Index")
    ax.set_ylabel("Latency (ms)")
    ax.legend()
    ax.grid(alpha=0.2)
    _save_plot(fig, figures_dir / "latency_trend.png")

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(idx, throughput, color="#bdbdbd", linewidth=1, label="instant_qps")
    ax.plot(idx, throughput_roll, color="#2ca02c", linewidth=2, label=f"rolling_mean_{rolling_window}")
    ax.set_title("Throughput / Response Rate")
    ax.set_xlabel("Query Index")
    ax.set_ylabel("Queries per second")
    ax.legend()
    ax.grid(alpha=0.2)
    _save_plot(fig, figures_dir / "throughput_trend.png")

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(idx, cum_acc, color="#1f77b4", linewidth=2, label="accuracy")
    ax.plot(idx, cum_hit, color="#2ca02c", linewidth=2, label="hit_rate")
    ax.plot(idx, cum_recall, color="#ff7f0e", linewidth=2, label="recall@k")
    ax.set_title("Cumulative Core Retrieval/Accuracy Metrics")
    ax.set_xlabel("Query Index")
    ax.set_ylabel("Rate")
    ax.set_ylim(0.0, 1.0)
    ax.legend()
    ax.grid(alpha=0.2)
    _save_plot(fig, figures_dir / "cumulative_core_metrics.png")

    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(idx, faith_roll, color="#9467bd", linewidth=2, label="faithfulness")
    ax.plot(idx, cite_roll, color="#d62728", linewidth=2, label="citation_strict")
    ax.set_title("Rolling Faithfulness and Citation Strictness")
    ax.set_xlabel("Query Index")
    ax.set_ylabel("Score")
    ax.set_ylim(0.0, 1.0)
    ax.legend()
    ax.grid(alpha=0.2)
    _save_plot(fig, figures_dir / "faithfulness_citation_trend.png")

    fig, ax = plt.subplots(figsize=(8, 4))
    labels = ["false_allow_rate", "false_block_rate"]
    values = [
        float(summary["false_allow_rate"]),
        float(summary["false_block_rate"]),
    ]
    ax.bar(labels, values, color=["#d62728", "#ff9896"])
    ax.set_title("False Allow / False Block")
    ax.set_ylim(0.0, 1.0)
    ax.set_ylabel("Rate")
    _save_plot(fig, figures_dir / "false_allow_false_block.png")

    fig, ax = plt.subplots(figsize=(12, 4))
    ontology_labels = [
        "lifecycle_compliance_rate",
        "stale_leakage_rate",
        "jurisdiction_alignment_rate",
        "topic_alignment_rate",
        "reasoner_consistency_rate",
        "ontology_constraint_violation_rate",
    ]
    ontology_values = [float(summary[k]) for k in ontology_labels]
    ax.bar(range(len(ontology_labels)), ontology_values, color="#17becf")
    ax.set_xticks(range(len(ontology_labels)))
    ax.set_xticklabels(ontology_labels, rotation=25, ha="right")
    ax.set_ylim(0.0, 1.0)
    ax.set_ylabel("Rate")
    ax.set_title("Ontology-Governed Metrics")
    _save_plot(fig, figures_dir / "ontology_metrics.png")

    with (output_dir / "plot_summary.json").open("w", encoding="utf-8") as f:
        json.dump(
            {
                "run_id": run_id,
                "generated_figures": sorted([p.name for p in figures_dir.glob("*.png")]),
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    conn.close()


_MODES = ["baseline", "ontology_gated", "full"]
_MODE_COLORS = {"baseline": "#9ecae1", "ontology_gated": "#fdae6b", "full": "#a1d99b"}

# Phase 7 exact comparison metric set (plan §7.4).
# Rate metrics (0–1): separate chart from latency (ms).
_P7_RATE_METRICS = [
    ("stale_leakage_rate", "Stale-Law\nLeakage Rate"),
    ("lifecycle_compliance_rate", "Active-Only\nRetrieval Acc."),
    ("hit_rate", "Citation\nHit Rate"),
    ("block_accuracy", "Block\nAccuracy"),
]
_P7_LATENCY_METRIC = ("mean_latency_ms", "Mean Latency (ms)")


def generate_comparison_plots(results_dir: Path, output_dir: Path) -> List[str]:
    """
    Load results_<mode>.json for each mode and produce Phase 7 grouped bar charts.

    Produces exactly two figures:
    - comparison_phase7_ontology.png  : stale-law leakage, active-only accuracy, citation hit, block accuracy
    - comparison_phase7_latency.png   : mean latency (ms, separate y-axis scale)

    Returns a list of figure filenames written.
    """
    mode_data: dict[str, dict] = {}
    for mode in _MODES:
        p = results_dir / f"results_{mode}.json"
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                mode_data[mode] = json.load(f)

    if len(mode_data) < 2:
        return []

    available_modes = [m for m in _MODES if m in mode_data]
    figures_dir = output_dir / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    written: List[str] = []

    # --- Chart 1: four 0–1 rate metrics ---
    metric_keys = [k for k, _ in _P7_RATE_METRICS]
    metric_labels = [lbl for _, lbl in _P7_RATE_METRICS]
    _write_grouped_bar(
        mode_data, available_modes, metric_keys, metric_labels,
        "Phase 7 Ontology-Safety Metrics by Evaluation Mode\n"
        "(stale-law leakage ↓  active-only accuracy ↑  citation hit ↑  block accuracy ↑)",
        figures_dir / "comparison_phase7_ontology.png",
        ylim=(0.0, 1.15),
    )
    written.append("comparison_phase7_ontology.png")

    # --- Chart 2: mean latency (ms, dynamic y-axis) ---
    lat_key, lat_label = _P7_LATENCY_METRIC
    lat_values = {m: float(mode_data[m].get(lat_key, 0.0)) for m in available_modes}
    max_lat = max(lat_values.values()) if lat_values else 1.0
    _write_grouped_bar(
        mode_data, available_modes, [lat_key], [lat_label],
        "Phase 7 Mean Latency by Evaluation Mode",
        figures_dir / "comparison_phase7_latency.png",
        ylim=(0.0, max_lat * 1.25 + 1.0),
        value_fmt="{:.0f}",
    )
    written.append("comparison_phase7_latency.png")

    return written


def _write_grouped_bar(
    mode_data: dict[str, dict],
    modes: List[str],
    metric_keys: List[str],
    metric_labels: List[str],
    title: str,
    out_path: Path,
    ylim: tuple[float, float] = (0.0, 1.15),
    value_fmt: str = "{:.2f}",
) -> None:
    import numpy as np

    n_metrics = len(metric_keys)
    n_modes = len(modes)
    x = np.arange(n_metrics)
    width = 0.8 / n_modes

    fig, ax = plt.subplots(figsize=(max(10, n_metrics * 1.6), 5))
    for i, mode in enumerate(modes):
        values = [float(mode_data[mode].get(k, 0.0)) for k in metric_keys]
        offset = (i - n_modes / 2 + 0.5) * width
        bars = ax.bar(x + offset, values, width, label=mode, color=_MODE_COLORS.get(mode, "#cccccc"))
        for bar in bars:
            h = bar.get_height()
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                h + (ylim[1] - ylim[0]) * 0.01,
                value_fmt.format(h),
                ha="center",
                va="bottom",
                fontsize=7,
            )

    ax.set_xticks(x)
    ax.set_xticklabels(metric_labels, rotation=25, ha="right", fontsize=9)
    ax.set_ylim(*ylim)
    ax.set_ylabel("Rate / Score" if ylim[1] <= 1.5 else "ms")
    ax.set_title(title)
    ax.legend(title="Mode")
    ax.grid(axis="y", alpha=0.25)
    _save_plot(fig, out_path)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate matplotlib curves from a local SQLite evaluation run."
    )
    parser.add_argument(
        "--db-path",
        default="data/eval/eval.db",
        help="SQLite DB path (default: data/eval/eval.db).",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Run ID to plot. If omitted, latest run is used.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Output run directory. Defaults to data/eval/runs/<run_id>.",
    )
    parser.add_argument(
        "--rolling-window",
        type=int,
        default=5,
        help="Window size for rolling means (default: 5).",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        default=False,
        help=(
            "Generate cross-mode comparison bar charts from results_<mode>.json files "
            "in --output-dir (or data/eval/). Skips per-run curves when set."
        ),
    )
    parser.add_argument(
        "--results-dir",
        default=None,
        help="Directory containing results_<mode>.json files (default: same as --output-dir or data/eval/).",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    db_path = Path(args.db_path).resolve()

    if args.output_dir:
        output_dir = Path(args.output_dir).resolve()
    else:
        output_dir = Path("data/eval/runs").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    results_dir = Path(args.results_dir).resolve() if args.results_dir else Path("data/eval").resolve()

    if args.compare:
        written = generate_comparison_plots(results_dir, output_dir)
        if written:
            print(f"Comparison figures written: {written}")
        else:
            print("No comparison figures generated (need at least 2 mode JSON files).")
        return

    conn = sqlite3.connect(db_path)
    run_id = args.run_id or _latest_run_id(conn)
    conn.close()

    per_run_dir = output_dir / run_id if not args.output_dir else output_dir
    per_run_dir.mkdir(parents=True, exist_ok=True)

    generate_plots(
        db_path=db_path,
        run_id=run_id,
        output_dir=per_run_dir,
        rolling_window=max(1, int(args.rolling_window)),
    )
    print(run_id)


if __name__ == "__main__":
    main()

