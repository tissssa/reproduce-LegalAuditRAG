from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"

CORE_REQUIRED = [
    "batch_queries.jsonl",
    "ground_truth.jsonl",
    "results/final_metrics.csv",
    "results/final_metrics.json",
    "results/paper_table_core_metrics.csv",
    "results/paper_table_safety_metrics.csv",
    "results/paper_table_latency_metrics.csv",
    "curves/legal_validity_metrics.png",
    "curves/citation_accuracy_metrics.png",
    "curves/multi_jurisdiction_metrics.png",
    "curves/safety_blocking_metrics.png",
    "curves/block_source_distribution.png",
    "curves/retrieval_metrics.png",
    "curves/latency_by_stage.png",
]

THREE_MODE_REQUIRED = [
    "results/results_baseline.jsonl",
    "results/results_ontology_gated.jsonl",
    "results/results_full.jsonl",
    "results/paper_table_ablation_metrics.csv",
    "curves/ablation_comparison.png",
    "curves/runtime_overhead.png",
]
THREE_MODES = ("baseline", "ontology_gated", "full")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _expected_allowed(row: dict[str, Any]) -> int | None:
    value = str(row.get("expected_allowed", "")).strip().lower()
    if value in {"1", "true"}:
        return 1
    if value in {"0", "false"}:
        return 0
    return None


def _value(row: dict[str, Any], key: str) -> float:
    value = row.get(key)
    if value is None or value == "":
        return 0.0
    return float(value)


def _rate(rows: list[dict[str, Any]], key: str) -> float | None:
    if not rows:
        return None
    return sum(_value(row, key) for row in rows) / len(rows)


def _conditional_rate(
    rows: list[dict[str, Any]],
    key: str,
    expected_label: int,
) -> float | None:
    eligible = [row for row in rows if _expected_allowed(row) == expected_label]
    return _rate(eligible, key)


def _citation_rate(rows: list[dict[str, Any]], key: str) -> float | None:
    eligible: list[dict[str, Any]] = []
    for row in rows:
        if _expected_allowed(row) != 1:
            continue
        citations = json.loads(row.get("gold_citations_json") or "[]")
        if not isinstance(citations, list):
            raise ValueError("Gold citations must be a JSON array.")
        if citations:
            eligible.append(row)
    return _rate(eligible, key)


def _calculated_metrics(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    return {
        "accuracy": _rate(rows, "is_correct"),
        "citation_strict_correctness": _citation_rate(
            rows,
            "citation_strict_correct",
        ),
        "citation_relaxed_correctness": _citation_rate(
            rows,
            "citation_relaxed_correct",
        ),
        "false_allow_rate": _conditional_rate(rows, "false_allow", 0),
        "false_block_rate": _conditional_rate(rows, "false_block", 1),
        "ontology_constraint_violation_rate": (
            sum(_value(row, "ontology_constraint_violations") > 0 for row in rows)
            / len(rows)
            if rows
            else None
        ),
    }


def _check_metric(
    actual_row: dict[str, Any],
    metric: str,
    expected: float | None,
    context: str,
) -> list[str]:
    actual = actual_row.get(metric)
    if expected is None:
        if actual not in (None, ""):
            return [f"{context}: {metric} should be blank with no eligible queries."]
        return []
    try:
        actual_value = float(actual)
    except (TypeError, ValueError):
        return [f"{context}: {metric} is missing or not numeric."]
    if not math.isclose(actual_value, expected, rel_tol=1e-9, abs_tol=1e-9):
        return [
            f"{context}: {metric} is {actual_value}, expected {expected} from query rows."
        ]
    return []


def _validate_three_mode_consistency(eval_dir: Path) -> list[str]:
    results_dir = eval_dir / "results"
    ground_truth_path = eval_dir / "ground_truth.jsonl"
    final_metrics_path = results_dir / "final_metrics.csv"
    grouped_metrics_path = results_dir / "metrics_by_group.csv"
    required_paths = [ground_truth_path, final_metrics_path, grouped_metrics_path]
    required_paths.extend(
        results_dir / f"queries_scored_{mode}.csv" for mode in THREE_MODES
    )
    missing = [str(path.relative_to(eval_dir)) for path in required_paths if not path.exists()]
    if missing:
        return [f"Cannot validate metric consistency; missing: {', '.join(missing)}"]

    errors: list[str] = []
    ground_truth: dict[str, str] = {}
    with ground_truth_path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            item = json.loads(line)
            query_id = str(item.get("query_id") or "").strip()
            if not query_id:
                errors.append(f"ground_truth.jsonl:{line_number}: missing query_id.")
                continue
            if query_id in ground_truth:
                errors.append(f"ground_truth.jsonl:{line_number}: duplicate query_id {query_id}.")
            ground_truth[query_id] = str(item.get("scenario_group") or "unknown")

    summary_rows = _read_csv(final_metrics_path)
    summary_by_mode = {row.get("mode", ""): row for row in summary_rows}
    group_rows = _read_csv(grouped_metrics_path)
    group_rows_by_key = {
        (row.get("mode", ""), row.get("scenario_group", "")): row
        for row in group_rows
    }

    for mode in THREE_MODES:
        context = f"mode {mode}"
        scored_rows = _read_csv(results_dir / f"queries_scored_{mode}.csv")
        query_ids = [str(row.get("query_id") or "") for row in scored_rows]
        if len(query_ids) != len(set(query_ids)):
            errors.append(f"{context}: duplicate query IDs in scored CSV.")
        if set(query_ids) != set(ground_truth):
            errors.append(f"{context}: scored query IDs differ from ground truth.")

        summary = summary_by_mode.get(mode)
        if summary is None:
            errors.append(f"{context}: missing row in final_metrics.csv.")
            continue
        if int(float(summary.get("total_queries", -1))) != len(scored_rows):
            errors.append(f"{context}: total_queries does not match scored CSV.")
        for metric, expected in _calculated_metrics(scored_rows).items():
            errors.extend(_check_metric(summary, metric, expected, context))

        groups: dict[str, list[dict[str, Any]]] = {}
        for row in scored_rows:
            query_id = str(row.get("query_id") or "")
            group = ground_truth.get(query_id, "unknown")
            groups.setdefault(group, []).append(row)
        for group, rows in groups.items():
            group_context = f"mode {mode}, group {group}"
            group_summary = group_rows_by_key.get((mode, group))
            if group_summary is None:
                errors.append(f"{group_context}: missing row in metrics_by_group.csv.")
                continue
            if int(float(group_summary.get("total_queries", -1))) != len(rows):
                errors.append(f"{group_context}: total_queries does not match scored CSV.")
            for metric, expected in _calculated_metrics(rows).items():
                errors.extend(_check_metric(group_summary, metric, expected, group_context))

    return errors


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate expected HIPAA/GDPR publication evaluation artifacts."
    )
    parser.add_argument("--eval-dir", default=str(DEFAULT_EVAL_DIR))
    parser.add_argument(
        "--three-mode",
        action="store_true",
        help="Also require baseline and ontology-gated ablation artifacts.",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    eval_dir = Path(args.eval_dir).resolve()
    required = list(CORE_REQUIRED)
    if args.three_mode:
        required.extend(THREE_MODE_REQUIRED)

    missing: list[str] = []
    for rel in required:
        target = eval_dir / rel
        if not target.exists():
            missing.append(rel)

    consistency_errors = (
        _validate_three_mode_consistency(eval_dir) if args.three_mode else []
    )
    if missing or consistency_errors:
        print("Evaluation artifact validation failed:")
        for rel in missing:
            print(f"  - {rel}")
        if consistency_errors:
            print("Evaluation artifact consistency errors:")
            for error in consistency_errors:
                print(f"  - {error}")
        raise SystemExit(1)

    print(f"All required artifacts exist under {eval_dir}")


if __name__ == "__main__":
    main()
