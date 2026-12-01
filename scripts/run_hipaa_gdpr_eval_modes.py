from __future__ import annotations

import argparse
import csv
import importlib.metadata
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"
DEFAULT_GROUND_TRUTH = DEFAULT_EVAL_DIR / "ground_truth.jsonl"
DEFAULT_RESULTS_DIR = DEFAULT_EVAL_DIR / "results"
DEFAULT_CURVES_DIR = DEFAULT_EVAL_DIR / "curves"
DEFAULT_DB_PATH = DEFAULT_RESULTS_DIR / "eval_modes.db"
VALID_MODES = ("baseline", "ontology_gated", "full")


def _repo_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path.resolve())


def _collect_environment(llm_health_url: str) -> dict[str, Any]:
    dependency_versions: dict[str, str] = {}
    missing_dependencies: list[str] = []
    requirements_path = PROJECT_ROOT / "requirements.txt"
    for line in requirements_path.read_text(encoding="utf-8").splitlines():
        requirement = line.split("#", 1)[0].strip()
        if not requirement or requirement.startswith("-"):
            continue
        package = re.split(r"[\[<>=!~;\s]", requirement, maxsplit=1)[0]
        if not package:
            continue
        try:
            dependency_versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            missing_dependencies.append(package)

    try:
        with urllib.request.urlopen(llm_health_url, timeout=3.0) as response:
            health = json.load(response)
        if not isinstance(health, dict):
            raise ValueError("LLM health response must be a JSON object.")
        provider = health.get("provider")
        model = health.get("model")
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("LLM health response has no provider.")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("LLM health response has no model.")
        llm = {
            "status": "ok",
            "provider": provider,
            "model": model,
        }
    except (
        OSError,
        TimeoutError,
        UnicodeError,
        ValueError,
        urllib.error.URLError,
    ) as exc:
        error_type = type(exc).__name__
        print(
            f"Warning: LLM provider/model metadata unavailable ({error_type}).",
            file=sys.stderr,
        )
        llm = {"status": "unavailable", "error_type": error_type}

    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "processor": platform.processor() or None,
        "cpu_count": os.cpu_count(),
        "dependency_versions": dependency_versions,
        "missing_dependencies": missing_dependencies,
        "llm": llm,
    }


def _run_command(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=str(cwd),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )


def _extract_run_id(output: str) -> str:
    for line in reversed(output.splitlines()):
        value = line.strip()
        if value:
            return value
    raise RuntimeError("Evaluator did not print a run_id.")


def _copy_mode_artifacts(
    *,
    mode: str,
    run_id: str,
    output_dir: Path,
    results_dir: Path,
) -> dict[str, Any]:
    run_dir = output_dir / run_id
    raw_results = run_dir / "raw_results.jsonl"
    summary = run_dir / "summary.json"
    queries_scored = run_dir / "queries_scored.csv"
    run_summary = run_dir / "run_summary.csv"
    metrics_by_jurisdiction = run_dir / "metrics_by_jurisdiction.csv"
    metrics_by_topic = run_dir / "metrics_by_topic.csv"

    copied: dict[str, str] = {}
    copy_targets = {
        raw_results: results_dir / f"results_{mode}.jsonl",
        summary: results_dir / f"summary_{mode}.json",
        queries_scored: results_dir / f"queries_scored_{mode}.csv",
        run_summary: results_dir / f"summary_{mode}.csv",
        metrics_by_jurisdiction: results_dir / f"metrics_by_jurisdiction_{mode}.csv",
        metrics_by_topic: results_dir / f"metrics_by_topic_{mode}.csv",
    }
    for src, dst in copy_targets.items():
        if src.exists():
            shutil.copy2(src, dst)
            copied[src.name] = _repo_path(dst)

    mode_summary_path = output_dir / f"results_{mode}.json"
    if mode_summary_path.exists():
        dst = results_dir / f"metrics_{mode}.json"
        shutil.copy2(mode_summary_path, dst)
        copied[mode_summary_path.name] = _repo_path(dst)

    return {
        "mode": mode,
        "run_id": run_id,
        "run_dir": _repo_path(run_dir),
        "copied": copied,
    }


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _load_ground_truth_groups(ground_truth: Path) -> dict[str, str]:
    groups: dict[str, str] = {}
    with ground_truth.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            query_id = str(item.get("query_id", "")).strip()
            if query_id:
                groups[query_id] = str(item.get("scenario_group") or "unknown")
    return groups


def _float_value(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _rate(rows: list[dict[str, Any]], key: str) -> float:
    if not rows:
        return 0.0
    return sum(_float_value(row.get(key)) for row in rows) / len(rows)


def _expected_allowed(row: dict[str, Any]) -> int | None:
    value = str(row.get("expected_allowed", "")).strip().lower()
    if value in {"1", "true"}:
        return 1
    if value in {"0", "false"}:
        return 0
    return None


def _conditional_rate(
    rows: list[dict[str, Any]],
    key: str,
    expected_label: int,
) -> float | None:
    eligible = [row for row in rows if _expected_allowed(row) == expected_label]
    if not eligible:
        return None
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
    if not eligible:
        return None
    return _rate(eligible, key)


def _violation_rate(rows: list[dict[str, Any]], key: str) -> float:
    if not rows:
        return 0.0
    return sum(_float_value(row.get(key)) > 0 for row in rows) / len(rows)


def _allow_block_accuracy(rows: list[dict[str, Any]]) -> float:
    comparable = [
        row for row in rows
        if str(row.get("expected_allowed", "")).strip() != ""
    ]
    if not comparable:
        return 0.0
    correct = 0
    for row in comparable:
        expected = int(_float_value(row.get("expected_allowed")))
        predicted = int(_float_value(row.get("allowed")))
        if expected == predicted:
            correct += 1
    return correct / len(comparable)


def _write_mode_summary_tables(
    *,
    results_dir: Path,
    ground_truth: Path,
    modes: list[str],
) -> None:
    summary_rows: list[dict[str, Any]] = []
    for mode in modes:
        metrics_path = results_dir / f"metrics_{mode}.json"
        if not metrics_path.exists():
            continue
        data = _load_json(metrics_path)
        data["mode"] = mode
        summary_rows.append(data)

    if not summary_rows:
        return

    final_json = {
        "generated_from": [f"metrics_{row['mode']}.json" for row in summary_rows],
        "modes": summary_rows,
    }
    with (results_dir / "final_metrics.json").open("w", encoding="utf-8") as f:
        json.dump(final_json, f, indent=2, ensure_ascii=False)

    final_fields = [
        "mode",
        "run_id",
        "total_queries",
        "successful_queries",
        "success_rate",
        "accuracy",
        "legal_decision_accuracy",
        "citation_strict_correctness",
        "citation_relaxed_correctness",
        "hit_rate",
        "recall_at_k",
        "faithfulness_mean",
        "latency_p50_ms",
        "latency_p95_ms",
        "latency_p99_ms",
        "throughput_qps",
        "false_allow_rate",
        "false_block_rate",
        "block_accuracy",
        "lifecycle_compliance_rate",
        "stale_leakage_rate",
        "jurisdiction_alignment_rate",
        "topic_alignment_rate",
        "reasoner_consistency_rate",
        "ontology_constraint_violation_rate",
        "unsafe_allow_rate",
        "input_gate_block_rate",
        "ontology_reasoner_block_rate",
        "validator_block_rate",
        "llm_refusal_block_rate",
        "fallback_block_rate",
        "validator_catch_rate",
    ]
    _write_csv(results_dir / "final_metrics.csv", summary_rows, final_fields)

    core_fields = [
        "mode",
        "accuracy",
        "legal_decision_accuracy",
        "citation_strict_correctness",
        "citation_relaxed_correctness",
        "hit_rate",
        "recall_at_k",
        "faithfulness_mean",
        "lifecycle_compliance_rate",
        "stale_leakage_rate",
        "jurisdiction_alignment_rate",
        "topic_alignment_rate",
    ]
    _write_csv(results_dir / "paper_table_core_metrics.csv", summary_rows, core_fields)

    safety_fields = [
        "mode",
        "block_accuracy",
        "false_allow_rate",
        "false_block_rate",
        "ontology_constraint_violation_rate",
        "stale_leakage_rate",
        "unsafe_allow_rate",
        "validator_catch_rate",
        "input_gate_block_rate",
    ]
    _write_csv(results_dir / "paper_table_safety_metrics.csv", summary_rows, safety_fields)

    latency_fields = [
        "mode",
        "latency_p50_ms",
        "latency_p95_ms",
        "latency_p99_ms",
        "throughput_qps",
    ]
    _write_csv(results_dir / "paper_table_latency_metrics.csv", summary_rows, latency_fields)

    ablation_rows: list[dict[str, Any]] = []
    baseline = next((row for row in summary_rows if row.get("mode") == "baseline"), None)
    baseline_p95 = _float_value(baseline.get("latency_p95_ms")) if baseline else 0.0
    for row in summary_rows:
        p95 = _float_value(row.get("latency_p95_ms"))
        overhead_ms = p95 - baseline_p95 if baseline else 0.0
        overhead_pct = (overhead_ms / baseline_p95) if baseline_p95 else 0.0
        ablation_row = dict(row)
        ablation_row["p95_overhead_vs_baseline_ms"] = overhead_ms
        ablation_row["p95_overhead_vs_baseline_pct"] = overhead_pct
        ablation_rows.append(ablation_row)
    ablation_fields = [
        "mode",
        "accuracy",
        "legal_decision_accuracy",
        "citation_strict_correctness",
        "citation_relaxed_correctness",
        "lifecycle_compliance_rate",
        "stale_leakage_rate",
        "jurisdiction_alignment_rate",
        "ontology_constraint_violation_rate",
        "latency_p95_ms",
        "p95_overhead_vs_baseline_ms",
        "p95_overhead_vs_baseline_pct",
    ]
    _write_csv(results_dir / "paper_table_ablation_metrics.csv", ablation_rows, ablation_fields)

    _write_metrics_by_group(
        results_dir=results_dir,
        ground_truth_groups=_load_ground_truth_groups(ground_truth),
        modes=modes,
    )


def _write_metrics_by_group(
    *,
    results_dir: Path,
    ground_truth_groups: dict[str, str],
    modes: list[str],
) -> None:
    rows_out: list[dict[str, Any]] = []
    for mode in modes:
        scored_path = results_dir / f"queries_scored_{mode}.csv"
        if not scored_path.exists():
            continue
        grouped: dict[str, list[dict[str, Any]]] = {}
        with scored_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                query_id = str(row.get("query_id") or "")
                group = ground_truth_groups.get(query_id, "unknown")
                grouped.setdefault(group, []).append(row)

        for group, rows in sorted(grouped.items()):
            rows_out.append(
                {
                    "mode": mode,
                    "scenario_group": group,
                    "total_queries": len(rows),
                    "accuracy": _rate(rows, "is_correct"),
                    "legal_decision_accuracy": _rate(rows, "legal_decision_correct"),
                    "allow_block_accuracy": _allow_block_accuracy(rows),
                    "citation_strict_correctness": _citation_rate(
                        rows,
                        "citation_strict_correct",
                    ),
                    "citation_relaxed_correctness": _citation_rate(
                        rows,
                        "citation_relaxed_correct",
                    ),
                    "hit_rate": _rate(rows, "retrieval_hit"),
                    "recall_at_k": _rate(rows, "recall_at_k"),
                    "faithfulness_mean": _rate(rows, "faithfulness"),
                    "false_allow_rate": _conditional_rate(rows, "false_allow", 0),
                    "false_block_rate": _conditional_rate(rows, "false_block", 1),
                    "lifecycle_compliance_rate": _rate(rows, "lifecycle_compliant"),
                    "stale_leakage_rate": _rate(rows, "stale_leakage"),
                    "jurisdiction_alignment_rate": _rate(rows, "jurisdiction_alignment"),
                    "topic_alignment_rate": _rate(rows, "topic_alignment"),
                    "reasoner_consistency_rate": _rate(rows, "reasoner_consistency"),
                    "ontology_constraint_violation_rate": _violation_rate(
                        rows,
                        "ontology_constraint_violations",
                    ),
                    "input_gate_block_rate": (
                        len([r for r in rows if r.get("block_source") == "input_gate"]) / len(rows)
                    ),
                    "ontology_reasoner_block_rate": (
                        len([r for r in rows if r.get("block_source") == "ontology_reasoner"]) / len(rows)
                    ),
                    "validator_block_rate": (
                        len([r for r in rows if r.get("block_source") == "validator"]) / len(rows)
                    ),
                }
            )

    if rows_out:
        fields = [
            "mode",
            "scenario_group",
            "total_queries",
            "accuracy",
            "legal_decision_accuracy",
            "allow_block_accuracy",
            "citation_strict_correctness",
            "citation_relaxed_correctness",
            "hit_rate",
            "recall_at_k",
            "faithfulness_mean",
            "false_allow_rate",
            "false_block_rate",
            "lifecycle_compliance_rate",
            "stale_leakage_rate",
            "jurisdiction_alignment_rate",
            "topic_alignment_rate",
            "reasoner_consistency_rate",
            "ontology_constraint_violation_rate",
            "input_gate_block_rate",
            "ontology_reasoner_block_rate",
            "validator_block_rate",
        ]
        _write_csv(results_dir / "metrics_by_group.csv", rows_out, fields)


def _run_mode(
    *,
    mode: str,
    ground_truth: Path,
    output_dir: Path,
    db_path: Path,
    gateway_url: str,
    nlu_url: str,
    reasoner_url: str,
    rag_url: str,
    top_k: int,
    semantic_threshold: float,
    timeout_seconds: float,
    disable_input_gate: bool,
) -> dict[str, Any]:
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "run_local_eval.py"),
        "--ground-truth",
        str(ground_truth),
        "--gateway-url",
        gateway_url,
        "--nlu-url",
        nlu_url,
        "--reasoner-url",
        reasoner_url,
        "--rag-url",
        rag_url,
        "--db-path",
        str(db_path),
        "--output-dir",
        str(output_dir),
        "--top-k",
        str(top_k),
        "--semantic-threshold",
        str(semantic_threshold),
        "--timeout-seconds",
        str(timeout_seconds),
        "--mode",
        mode,
    ]
    if disable_input_gate:
        command.append("--disable-input-gate")

    completed = _run_command(command, cwd=PROJECT_ROOT)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Evaluation mode '{mode}' failed with exit code {completed.returncode}.\n"
            f"Command: {' '.join(command)}\n"
            f"Output:\n{completed.stdout}"
        )

    run_id = _extract_run_id(completed.stdout)
    artifact_info = _copy_mode_artifacts(
        mode=mode,
        run_id=run_id,
        output_dir=output_dir,
        results_dir=output_dir,
    )
    artifact_info["command"] = command
    return artifact_info


def _write_manifest(
    *,
    results_dir: Path,
    ground_truth: Path,
    db_path: Path,
    mode_results: list[dict[str, Any]],
    llm_health_url: str,
) -> Path:
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ground_truth": _repo_path(ground_truth),
        "db_path": _repo_path(db_path),
        "environment": _collect_environment(llm_health_url),
        "modes": mode_results,
    }
    manifest_path = results_dir / "mode_runs.json"
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    return manifest_path


def _generate_comparison_plots(results_dir: Path, curves_dir: Path, db_path: Path) -> None:
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "plot_hipaa_gdpr_publication_curves.py"),
        "--results-dir",
        str(results_dir),
        "--curves-dir",
        str(curves_dir),
    ]
    completed = _run_command(command, cwd=PROJECT_ROOT)
    if completed.returncode != 0:
        raise RuntimeError(
            f"Comparison plot generation failed with exit code {completed.returncode}.\n"
            f"Command: {' '.join(command)}\n"
            f"Output:\n{completed.stdout}"
        )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run the HIPAA/GDPR publication ground-truth dataset across LegalAuditRAG "
            "evaluation modes and save mode-specific artifacts."
        )
    )
    parser.add_argument(
        "--ground-truth",
        default=str(DEFAULT_GROUND_TRUTH),
        help=f"Ground-truth JSONL path (default: {_repo_path(DEFAULT_GROUND_TRUTH)}).",
    )
    parser.add_argument(
        "--results-dir",
        default=str(DEFAULT_RESULTS_DIR),
        help=f"Directory for mode artifacts (default: {_repo_path(DEFAULT_RESULTS_DIR)}).",
    )
    parser.add_argument(
        "--curves-dir",
        default=str(DEFAULT_CURVES_DIR),
        help=f"Directory for optional comparison figures (default: {_repo_path(DEFAULT_CURVES_DIR)}).",
    )
    parser.add_argument(
        "--db-path",
        default=str(DEFAULT_DB_PATH),
        help=f"SQLite DB path (default: {_repo_path(DEFAULT_DB_PATH)}).",
    )
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=VALID_MODES,
        default=list(VALID_MODES),
        help="Evaluation modes to run (default: baseline ontology_gated full).",
    )
    parser.add_argument("--gateway-url", default="http://localhost:8000")
    parser.add_argument(
        "--llm-health-url",
        default="http://localhost:8004/health",
        help="LLM health endpoint; only provider and model are recorded.",
    )
    parser.add_argument("--nlu-url", default="http://localhost:8002")
    parser.add_argument("--reasoner-url", default="http://localhost:8001")
    parser.add_argument("--rag-url", default="http://localhost:8003")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--semantic-threshold", type=float, default=0.75)
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    parser.add_argument(
        "--comparison-plots",
        action="store_true",
        help="Generate cross-mode comparison plots after successful mode runs.",
    )
    parser.add_argument(
        "--disable-input-gate",
        action="store_true",
        help="Evaluation-only: disable gateway InputGateBlock so ontology/validator attribution is measurable.",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    ground_truth = Path(args.ground_truth).resolve()
    results_dir = Path(args.results_dir).resolve()
    curves_dir = Path(args.curves_dir).resolve()
    db_path = Path(args.db_path).resolve()

    if not ground_truth.exists():
        raise FileNotFoundError(f"Ground-truth file not found: {ground_truth}")

    results_dir.mkdir(parents=True, exist_ok=True)
    curves_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    mode_results: list[dict[str, Any]] = []
    for mode in args.modes:
        print(f"Running mode: {mode}", flush=True)
        result = _run_mode(
            mode=mode,
            ground_truth=ground_truth,
            output_dir=results_dir,
            db_path=db_path,
            gateway_url=args.gateway_url,
            nlu_url=args.nlu_url,
            reasoner_url=args.reasoner_url,
            rag_url=args.rag_url,
            top_k=args.top_k,
            semantic_threshold=args.semantic_threshold,
            timeout_seconds=args.timeout_seconds,
            disable_input_gate=args.disable_input_gate,
        )
        mode_results.append(result)
        print(f"Completed {mode}: {result['run_id']}", flush=True)

    manifest_path = _write_manifest(
        results_dir=results_dir,
        ground_truth=ground_truth,
        db_path=db_path,
        mode_results=mode_results,
        llm_health_url=args.llm_health_url,
    )
    _write_mode_summary_tables(
        results_dir=results_dir,
        ground_truth=ground_truth,
        modes=list(args.modes),
    )

    if args.comparison_plots and len(mode_results) >= 2:
        _generate_comparison_plots(results_dir, curves_dir, db_path)

    print(_repo_path(manifest_path))


if __name__ == "__main__":
    main()
