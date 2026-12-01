from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.validate_hipaa_gdpr_eval_artifacts import (
    THREE_MODES,
    _validate_three_mode_consistency,
)


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def test_three_mode_validator_recomputes_summary_metrics(tmp_path: Path) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (tmp_path / "ground_truth.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"query_id": "allow-1", "scenario_group": "active"}),
                json.dumps({"query_id": "block-1", "scenario_group": "blocked"}),
            ]
        ),
        encoding="utf-8",
    )
    scored_rows = [
        {
            "query_id": "allow-1",
            "expected_allowed": "1",
            "gold_citations_json": '["law:1"]',
            "is_correct": "1",
            "citation_strict_correct": "1",
            "citation_relaxed_correct": "1",
            "false_allow": "0",
            "false_block": "0",
            "ontology_constraint_violations": "2",
        },
        {
            "query_id": "block-1",
            "expected_allowed": "0",
            "gold_citations_json": "[]",
            "is_correct": "0",
            "citation_strict_correct": "0",
            "citation_relaxed_correct": "0",
            "false_allow": "1",
            "false_block": "0",
            "ontology_constraint_violations": "0",
        },
    ]
    summary_rows: list[dict[str, str]] = []
    group_rows: list[dict[str, str]] = []
    for mode in THREE_MODES:
        _write_csv(results_dir / f"queries_scored_{mode}.csv", scored_rows)
        summary_rows.append(
            {
                "mode": mode,
                "total_queries": "2",
                "accuracy": "0.5",
                "citation_strict_correctness": "1.0",
                "citation_relaxed_correctness": "1.0",
                "false_allow_rate": "1.0",
                "false_block_rate": "0.0",
                "ontology_constraint_violation_rate": "0.5",
            }
        )
        group_rows.extend(
            [
                {
                    "mode": mode,
                    "scenario_group": "active",
                    "total_queries": "1",
                    "accuracy": "1.0",
                    "citation_strict_correctness": "1.0",
                    "citation_relaxed_correctness": "1.0",
                    "false_allow_rate": "",
                    "false_block_rate": "0.0",
                    "ontology_constraint_violation_rate": "1.0",
                },
                {
                    "mode": mode,
                    "scenario_group": "blocked",
                    "total_queries": "1",
                    "accuracy": "0.0",
                    "citation_strict_correctness": "",
                    "citation_relaxed_correctness": "",
                    "false_allow_rate": "1.0",
                    "false_block_rate": "",
                    "ontology_constraint_violation_rate": "0.0",
                },
            ]
        )
    _write_csv(results_dir / "final_metrics.csv", summary_rows)
    _write_csv(results_dir / "metrics_by_group.csv", group_rows)

    assert _validate_three_mode_consistency(tmp_path) == []

    summary_rows[-1]["false_allow_rate"] = "0.5"
    _write_csv(results_dir / "final_metrics.csv", summary_rows)
    errors = _validate_three_mode_consistency(tmp_path)
    assert any("false_allow_rate" in error for error in errors)
