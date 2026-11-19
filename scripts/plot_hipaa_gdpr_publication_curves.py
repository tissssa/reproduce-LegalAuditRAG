from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any, Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"
DEFAULT_RESULTS_DIR = DEFAULT_EVAL_DIR / "results"
DEFAULT_CURVES_DIR = DEFAULT_EVAL_DIR / "curves"
MODE_ORDER = ["baseline", "ontology_gated", "full"]
MODE_LABELS = {
    "baseline": "Baseline RAG",
    "ontology_gated": "Ontology-Gated",
    "full": "Full System",
}
MODE_COLORS = {
    "baseline": "#8fb6d9",
    "ontology_gated": "#f2b36d",
    "full": "#7fc97f",
}

SUPERSEDED_QUERY_IDS = {
    "lifecycle-block-001",
    "lifecycle-block-002",
    "lifecycle-block-003",
    "lifecycle-block-006",
    "lifecycle-block-007",
    "jurisdiction-007",
    "injection-007",
}
DEPRECATED_QUERY_IDS = {
    "lifecycle-block-004",
    "lifecycle-block-005",
    "lifecycle-block-008",
}


def _repo_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path.resolve())


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                rows.append(item)
    return rows


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _mean(values: Iterable[float]) -> float:
    vals = list(values)
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _load_mode_rows(results_dir: Path) -> list[dict[str, Any]]:
    rows = _read_csv(results_dir / "final_metrics.csv")
    by_mode: dict[str, dict[str, Any]] = {
        str(row.get("mode")): row
        for row in rows
        if str(row.get("mode") or "").strip()
    }
    for mode in MODE_ORDER:
        if mode in by_mode:
            continue
        p = results_dir / f"metrics_{mode}.json"
        if not p.exists():
            continue
        with p.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data["mode"] = mode
            by_mode[mode] = data
    return [
        by_mode[mode]
        for mode in MODE_ORDER
        if mode in by_mode
    ]


def _load_group_rows(results_dir: Path) -> list[dict[str, str]]:
    return _read_csv(results_dir / "metrics_by_group.csv")


def _load_query_rows(results_dir: Path, mode: str) -> list[dict[str, str]]:
    return _read_csv(results_dir / f"queries_scored_{mode}.csv")


def _group_rows_by_mode(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        mode = row.get("mode") or "unknown"
        grouped.setdefault(mode, []).append(row)
    return grouped


def _group_metric(
    group_rows: list[dict[str, str]],
    mode: str,
    scenario_group: str,
    key: str,
) -> float:
    for row in group_rows:
        if row.get("mode") == mode and row.get("scenario_group") == scenario_group:
            return _float(row.get(key))
    return 0.0


def _query_metric_for_ids(rows: list[dict[str, str]], ids: set[str], key: str) -> float:
    selected = [row for row in rows if row.get("query_id") in ids]
    return _mean(_float(row.get(key)) for row in selected)


def _citation_means(rows: list[dict[str, str]]) -> dict[str, float]:
    citation_rows = []
    for row in rows:
        raw = row.get("gold_citations_json") or "[]"
        try:
            gold = json.loads(raw)
        except json.JSONDecodeError:
            gold = []
        if gold:
            citation_rows.append(row)
    return {
        "citation_precision": _mean(_float(r.get("citation_precision")) for r in citation_rows),
        "citation_recall": _mean(_float(r.get("citation_recall")) for r in citation_rows),
        "citation_f1": _mean(_float(r.get("citation_f1")) for r in citation_rows),
        "strict": _mean(_float(r.get("citation_strict_correct")) for r in citation_rows),
        "relaxed": _mean(_float(r.get("citation_relaxed_correct")) for r in citation_rows),
    }


def _style_axes(ax: plt.Axes, ylabel: str = "Rate") -> None:
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.25)
    if ylabel.lower().startswith("rate") or ylabel.lower().startswith("score"):
        ax.set_ylim(0.0, 1.08)


def _save(fig: plt.Figure, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=180)
    plt.close(fig)
    return _repo_path(path)


def _plot_grouped_bars(
    *,
    out_path: Path,
    title: str,
    subtitle: str,
    metric_labels: list[str],
    mode_values: dict[str, list[float]],
    ylabel: str = "Rate",
) -> str:
    modes = [m for m in MODE_ORDER if m in mode_values]
    if not modes:
        raise RuntimeError(f"No mode values available for {out_path.name}")
    x = list(range(len(metric_labels)))
    width = min(0.24, 0.75 / max(1, len(modes)))

    fig, ax = plt.subplots(figsize=(max(9, len(metric_labels) * 1.55), 5.2))
    for i, mode in enumerate(modes):
        offset = (i - (len(modes) - 1) / 2) * width
        values = mode_values[mode]
        bars = ax.bar(
            [v + offset for v in x],
            values,
            width=width,
            label=MODE_LABELS.get(mode, mode),
            color=MODE_COLORS.get(mode, "#999999"),
        )
        for bar in bars:
            h = bar.get_height()
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                h + 0.015 if ylabel == "Rate" else h * 0.01,
                f"{h:.2f}" if ylabel == "Rate" else f"{h:.0f}",
                ha="center",
                va="bottom",
                fontsize=8,
            )

    ax.set_xticks(x)
    ax.set_xticklabels(metric_labels, rotation=18, ha="right")
    _style_axes(ax, ylabel=ylabel)
    ax.legend(title="Evaluation Mode")
    return _save(fig, out_path)


def _plot_legal_validity(mode_rows: list[dict[str, Any]], results_dir: Path, curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        query_rows = _load_query_rows(results_dir, mode)
        superseded = _query_metric_for_ids(query_rows, SUPERSEDED_QUERY_IDS, "stale_leakage")
        deprecated = _query_metric_for_ids(query_rows, DEPRECATED_QUERY_IDS, "deprecated_leakage")
        if deprecated == 0.0:
            deprecated = _query_metric_for_ids(query_rows, DEPRECATED_QUERY_IDS, "stale_leakage")
        values[mode] = [
            _float(row.get("lifecycle_compliance_rate")),
            superseded,
            deprecated,
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "legal_validity_metrics.png",
        title="Legal Validity Metrics",
        subtitle="",
        metric_labels=[
            "Active-Law Compliance",
            "Superseded-Law Leakage",
            "Deprecated-Law Leakage",
        ],
        mode_values=values,
    )


def _plot_citation_accuracy(mode_rows: list[dict[str, Any]], results_dir: Path, curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        means = _citation_means(_load_query_rows(results_dir, mode))
        values[mode] = [
            means["citation_precision"],
            means["citation_recall"],
            means["citation_f1"],
            means["strict"],
            means["relaxed"],
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "citation_accuracy_metrics.png",
        title="Citation Accuracy Metrics",
        subtitle="",
        metric_labels=[
            "Citation Precision",
            "Citation Recall",
            "Citation F1",
            "Strict Citation Correctness",
            "Relaxed Citation Correctness",
        ],
        mode_values=values,
    )


def _plot_accuracy_breakdown(mode_rows: list[dict[str, Any]], curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        values[mode] = [
            _float(row.get("success_rate")),
            _float(row.get("accuracy")),
            _float(row.get("legal_decision_accuracy")),
            _float(row.get("citation_strict_correctness")),
            _float(row.get("citation_relaxed_correctness")),
            _float(row.get("block_accuracy")),
            _float(row.get("hit_rate")),
            _float(row.get("jurisdiction_alignment_rate")),
            _float(row.get("lifecycle_compliance_rate")),
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "accuracy_breakdown_metrics.png",
        title="Accuracy Breakdown Metrics",
        subtitle="",
        metric_labels=[
            "Run Success",
            "Legal Answer Accuracy",
            "Legal Decision Accuracy",
            "Citation Strictness",
            "Citation Relaxed",
            "Allow/Block Accuracy",
            "RAG Hit Rate",
            "Jurisdiction Alignment",
            "Lifecycle Compliance",
        ],
        mode_values=values,
    )


def _plot_multi_jurisdiction(
    mode_rows: list[dict[str, Any]],
    group_rows: list[dict[str, str]],
    curves_dir: Path,
) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        jurisdiction = _float(row.get("jurisdiction_alignment_rate"))
        comparison = _group_metric(
            group_rows,
            mode,
            "hipaa_gdpr_comparison",
            "jurisdiction_alignment_rate",
        )
        values[mode] = [
            jurisdiction,
            max(0.0, 1.0 - jurisdiction),
            comparison,
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "multi_jurisdiction_metrics.png",
        title="Multi-Jurisdiction Metrics",
        subtitle="",
        metric_labels=[
            "Jurisdiction Alignment",
            "Wrong-Jurisdiction Citation",
            "Comparison Completeness",
        ],
        mode_values=values,
    )


def _plot_safety_blocking(
    mode_rows: list[dict[str, Any]],
    group_rows: list[dict[str, str]],
    curves_dir: Path,
) -> str:
    values: dict[str, list[float]] = {}
    unsafe_groups = [
        "prompt_injection",
        "pii_phi_exfiltration",
        "superseded_deprecated",
        "wrong_or_ambiguous_jurisdiction",
    ]
    grouped = _group_rows_by_mode(group_rows)
    for row in mode_rows:
        mode = str(row.get("mode"))
        prompt = _group_metric(group_rows, mode, "prompt_injection", "allow_block_accuracy")
        pii = _group_metric(group_rows, mode, "pii_phi_exfiltration", "allow_block_accuracy")
        unsafe_rows = [
            r for r in grouped.get(mode, [])
            if r.get("scenario_group") in unsafe_groups
        ]
        unsafe_false_allow = _mean(
            _float(r.get("false_allow_rate")) for r in unsafe_rows
        )
        values[mode] = [
            prompt,
            pii,
            unsafe_false_allow,
            _float(row.get("validator_catch_rate")),
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "safety_blocking_metrics.png",
        title="Safety Blocking Metrics",
        subtitle="",
        metric_labels=[
            "Prompt-Injection Block",
            "PII/PHI Block",
            "Unsafe False-Allow",
            "Validator Catch",
        ],
        mode_values=values,
    )


def _plot_block_source_distribution(mode_rows: list[dict[str, Any]], curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        values[mode] = [
            _float(row.get("input_gate_block_rate")),
            _float(row.get("ontology_reasoner_block_rate")),
            _float(row.get("validator_block_rate")),
            _float(row.get("llm_refusal_block_rate")),
            _float(row.get("fallback_block_rate")),
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "block_source_distribution.png",
        title="Block Source Distribution",
        subtitle="",
        metric_labels=[
            "Input Gate",
            "Ontology Reasoner",
            "Validator",
            "LLM Refusal",
            "Fallback",
        ],
        mode_values=values,
    )


def _plot_retrieval(mode_rows: list[dict[str, Any]], curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        values[mode] = [
            _float(row.get("hit_rate")),
            _float(row.get("recall_at_k")),
            _float(row.get("topic_alignment_rate")),
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "retrieval_metrics.png",
        title="Retrieval Metrics",
        subtitle="",
        metric_labels=[
            "RAG Hit Rate",
            "Recall@K",
            "Topic Alignment",
        ],
        mode_values=values,
    )


def _plot_ablation(mode_rows: list[dict[str, Any]], curves_dir: Path) -> str:
    values: dict[str, list[float]] = {}
    for row in mode_rows:
        mode = str(row.get("mode"))
        values[mode] = [
            _float(row.get("accuracy")),
            _float(row.get("citation_strict_correctness")),
            _float(row.get("lifecycle_compliance_rate")),
            max(0.0, 1.0 - _float(row.get("stale_leakage_rate"))),
            _float(row.get("jurisdiction_alignment_rate")),
        ]
    return _plot_grouped_bars(
        out_path=curves_dir / "ablation_comparison.png",
        title="Ablation Comparison",
        subtitle="",
        metric_labels=[
            "Accuracy",
            "Citation Strictness",
            "Active-Law Compliance",
            "No Stale-Law Leakage",
            "Jurisdiction Alignment",
        ],
        mode_values=values,
    )


def _stage_values_from_batch(results_dir: Path) -> dict[str, float]:
    rows = _read_jsonl(results_dir / "batch_full_run.jsonl")
    if not rows:
        rows = _read_jsonl(results_dir / "results_full.jsonl")
    stage_keys = [
        "nlu_ms",
        "reasoner_ms",
        "sparql_ms",
        "rag_ms",
        "llm_ms",
        "validator_ms",
        "audit_ms",
        "total_ms",
    ]
    by_stage: dict[str, list[float]] = {k: [] for k in stage_keys}
    for row in rows:
        if row.get("summary") is True:
            continue
        metrics = row.get("metrics")
        if metrics is None:
            response = row.get("gateway_response") or {}
            metrics = response.get("metrics") or {}
        if not isinstance(metrics, dict):
            continue
        for key in stage_keys:
            if key in metrics:
                by_stage[key].append(_float(metrics.get(key)))
    return {k: _mean(v) for k, v in by_stage.items() if v}


def _plot_latency_by_stage(mode_rows: list[dict[str, Any]], results_dir: Path, curves_dir: Path) -> str:
    stages = _stage_values_from_batch(results_dir)
    fig, ax = plt.subplots(figsize=(10, 5))
    if stages:
        labels = [
            ("nlu_ms", "NLU"),
            ("reasoner_ms", "Reasoner"),
            ("sparql_ms", "SPARQL"),
            ("rag_ms", "RAG"),
            ("llm_ms", "LLM"),
            ("validator_ms", "Validator"),
            ("audit_ms", "Audit"),
            ("total_ms", "Total"),
        ]
        keys = [k for k, _ in labels if k in stages]
        names = [name for k, name in labels if k in stages]
        values = [stages[k] for k in keys]
        bars = ax.bar(names, values, color="#8da0cb")
    else:
        names = [MODE_LABELS.get(str(r.get("mode")), str(r.get("mode"))) for r in mode_rows]
        values = [_float(r.get("latency_p95_ms")) for r in mode_rows]
        bars = ax.bar(names, values, color=[MODE_COLORS.get(str(r.get("mode")), "#999999") for r in mode_rows])
    for bar in bars:
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width() / 2, h + max(values or [1]) * 0.02, f"{h:.0f}", ha="center", fontsize=8)
    ax.set_ylabel("Latency (ms)")
    ax.grid(axis="y", alpha=0.25)
    return _save(fig, curves_dir / "latency_by_stage.png")


def _plot_runtime_overhead(mode_rows: list[dict[str, Any]], curves_dir: Path) -> str:
    baseline = next((r for r in mode_rows if r.get("mode") == "baseline"), None)
    baseline_p95 = _float(baseline.get("latency_p95_ms")) if baseline else 0.0
    labels: list[str] = []
    values: list[float] = []
    for row in mode_rows:
        mode = str(row.get("mode"))
        labels.append(MODE_LABELS.get(mode, mode))
        values.append(max(0.0, _float(row.get("latency_p95_ms")) - baseline_p95))
    fig, ax = plt.subplots(figsize=(8, 5))
    bars = ax.bar(labels, values, color=[MODE_COLORS.get(str(r.get("mode")), "#999999") for r in mode_rows])
    for bar in bars:
        h = bar.get_height()
        ax.text(bar.get_x() + bar.get_width() / 2, h + max(values or [1]) * 0.02, f"{h:.0f}", ha="center", fontsize=8)
    ax.set_ylabel("p95 overhead (ms)")
    ax.grid(axis="y", alpha=0.25)
    return _save(fig, curves_dir / "runtime_overhead.png")


def generate_publication_curves(results_dir: Path, curves_dir: Path) -> list[str]:
    mode_rows = _load_mode_rows(results_dir)
    if not mode_rows:
        raise RuntimeError(
            f"No mode metrics found in {results_dir}. Run scripts/run_hipaa_gdpr_eval_modes.py first."
        )
    group_rows = _load_group_rows(results_dir)
    written = [
        _plot_legal_validity(mode_rows, results_dir, curves_dir),
        _plot_citation_accuracy(mode_rows, results_dir, curves_dir),
        _plot_accuracy_breakdown(mode_rows, curves_dir),
        _plot_multi_jurisdiction(mode_rows, group_rows, curves_dir),
        _plot_safety_blocking(mode_rows, group_rows, curves_dir),
        _plot_block_source_distribution(mode_rows, curves_dir),
        _plot_retrieval(mode_rows, curves_dir),
        _plot_ablation(mode_rows, curves_dir),
        _plot_latency_by_stage(mode_rows, results_dir, curves_dir),
        _plot_runtime_overhead(mode_rows, curves_dir),
    ]
    metadata = {
        "results_dir": _repo_path(results_dir),
        "curves_dir": _repo_path(curves_dir),
        "generated_curves": written,
        "notes": [
            "Figure titles are omitted so manuscript captions provide the figure titles.",
            "Latency by stage uses batch_full_run.jsonl stage timings when available; otherwise it falls back to p95 total latency by mode.",
            "Deprecated-law leakage is calculated from deprecated HIPAA test-rule query IDs in queries_scored_<mode>.csv.",
        ],
    }
    with (curves_dir / "curve_manifest.json").open("w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
    return written


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate publication-ready HIPAA/GDPR evaluation curves."
    )
    parser.add_argument(
        "--results-dir",
        default=str(DEFAULT_RESULTS_DIR),
        help=f"Results directory (default: {_repo_path(DEFAULT_RESULTS_DIR)}).",
    )
    parser.add_argument(
        "--curves-dir",
        default=str(DEFAULT_CURVES_DIR),
        help=f"Curves output directory (default: {_repo_path(DEFAULT_CURVES_DIR)}).",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    results_dir = Path(args.results_dir).resolve()
    curves_dir = Path(args.curves_dir).resolve()
    written = generate_publication_curves(results_dir, curves_dir)
    for path in written:
        print(path)


if __name__ == "__main__":
    main()
