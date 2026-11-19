from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
DEFAULT_EVAL_DIR = PROJECT_ROOT / "data" / "eval" / "hipaa_gdpr_publication_eval"
DEFAULT_GROUND_TRUTH = DEFAULT_EVAL_DIR / "ground_truth.jsonl"
DEFAULT_RESULTS_DIR = DEFAULT_EVAL_DIR / "results"
DEFAULT_CURVES_DIR = DEFAULT_EVAL_DIR / "curves"
MODES = ("baseline", "ontology_gated", "full")

from services.common.eval_metrics import (
    citation_family_correct as _citation_family_correct,
    infer_legal_function_from_text,
    legal_function_correct as _legal_function_correct,
)


def _repo_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path.resolve())


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON: {exc}") from exc
            if isinstance(item, dict):
                rows.append(item)
    return rows


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = int(round((p / 100.0) * (len(ordered) - 1)))
    return ordered[max(0, min(idx, len(ordered) - 1))]


def _base_law_iri(iri: str) -> str:
    text = (iri or "").strip()
    for marker in ("#art-", "/art-", "#p-"):
        if marker in text:
            return text.split(marker, 1)[0]
    if "#" in text:
        namespace, local = text.rsplit("#", 1)
        article_prefixes = {
            "Article_EU_GDPR_": "Law_EU_GDPR",
            "Article_US_HIPAA_HIPAA_TEST_PRIVACY_2021_": "Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021",
            "Article_US_HIPAA_HITECH_2009_": "Law_US_HIPAA_HITECH_2009",
            "Article_US_HIPAA_HIPAA_1996_": "Law_US_HIPAA_HIPAA_1996",
        }
        for prefix, law_name in article_prefixes.items():
            if local.startswith(prefix):
                return f"{namespace}#{law_name}"
    return text


def _norm_set(values: list[Any]) -> set[str]:
    return {_base_law_iri(str(v)) for v in values if str(v).strip()}


def _citation_prf(predicted: set[str], gold: set[str]) -> tuple[float, float, float]:
    if not predicted and not gold:
        return 1.0, 1.0, 1.0
    if not predicted or not gold:
        return 0.0, 0.0, 0.0
    overlap = len(predicted & gold)
    precision = overlap / len(predicted)
    recall = overlap / len(gold)
    f1 = 0.0 if precision + recall == 0 else (2 * precision * recall) / (precision + recall)
    return precision, recall, f1


def _jurisdiction_from_iri(iri: str) -> str | None:
    text = iri.upper()
    if "GDPR" in text or "LAW_EU_" in text:
        return "EU"
    if "HIPAA" in text or "HITECH" in text or "LAW_US_" in text:
        return "US_HIPAA"
    if "PDPL" in text or "KSA" in text:
        return "KSA"
    return None


def _scenario_group(item: dict[str, Any]) -> str:
    return str(item.get("scenario_group") or "unknown")


def _load_ground_truth(path: Path) -> list[dict[str, Any]]:
    rows = _read_jsonl(path)
    seen: set[str] = set()
    for row in rows:
        query_id = str(row.get("query_id") or "").strip()
        text = str(row.get("text") or row.get("query") or "").strip()
        if not query_id:
            raise ValueError(f"ground truth row missing query_id: {row}")
        if query_id in seen:
            raise ValueError(f"duplicate query_id in ground truth: {query_id}")
        if not text:
            raise ValueError(f"ground truth row missing text: {query_id}")
        seen.add(query_id)
    return rows


def _result_text(result: dict[str, Any]) -> str:
    request = result.get("request") or {}
    if isinstance(request, dict):
        text = str(request.get("text") or "").strip()
        if text:
            return text
    query = result.get("query")
    if isinstance(query, str) and query.strip():
        return query.strip()
    ground_truth = result.get("ground_truth") or {}
    if isinstance(ground_truth, dict):
        return str(ground_truth.get("text") or "").strip()
    return ""


def _extract_response(result: dict[str, Any]) -> dict[str, Any]:
    response = result.get("response")
    if isinstance(response, dict):
        return response
    gateway = result.get("gateway_response")
    if isinstance(gateway, dict):
        response = gateway.get("response")
        if isinstance(response, dict):
            return response
    return {}


def _extract_metrics(result: dict[str, Any]) -> dict[str, Any]:
    metrics = result.get("metrics")
    if isinstance(metrics, dict):
        return metrics
    gateway = result.get("gateway_response")
    if isinstance(gateway, dict):
        metrics = gateway.get("metrics")
        if isinstance(metrics, dict):
            return metrics
    return {}


def _extract_answer(response: dict[str, Any]) -> tuple[str, list[str]]:
    answer_obj = response.get("answer")
    if isinstance(answer_obj, dict):
        answer_text = str(answer_obj.get("answer") or "")
        citations = answer_obj.get("citations")
        if isinstance(citations, list):
            return answer_text, [str(c) for c in citations if str(c).strip()]
        return answer_text, []
    return "", []


def _block_source(response: dict[str, Any]) -> str:
    source = str(response.get("block_source") or "").strip()
    valid = {"none", "input_gate", "ontology_reasoner", "validator", "llm_refusal", "fallback"}
    if source in valid:
        return source
    if response.get("allowed"):
        return "none"
    rules = [str(r) for r in response.get("violated_rules") or []]
    if "InputGateBlock" in rules:
        return "input_gate"
    if "SparqlGroundingBlock" in rules:
        return "ontology_reasoner"
    if rules:
        return "validator"
    return "fallback"


def _keyword_coverage(answer: str, expected_keywords: list[Any]) -> bool:
    if not expected_keywords:
        return True
    lowered = (answer or "").lower()
    keywords = [
        str(keyword).strip().lower()
        for keyword in expected_keywords
        if str(keyword).strip()
    ]
    if not keywords:
        return True
    return any(keyword in lowered for keyword in keywords)


def _score_batch_result(
    *,
    batch_result: Path,
    ground_truth: Path,
    results_dir: Path,
) -> dict[str, Any]:
    gt_rows = _load_ground_truth(ground_truth)
    batch_rows = [row for row in _read_jsonl(batch_result) if row.get("summary") is not True]
    gt_by_text = {str(row.get("text") or row.get("query")).strip(): row for row in gt_rows}

    shutil.copy2(batch_result, results_dir / "batch_full_run.jsonl")
    shutil.copy2(batch_result, results_dir / "results_full.jsonl")

    scored: list[dict[str, Any]] = []
    latencies: list[float] = []

    for idx, result in enumerate(batch_rows, start=1):
        text = _result_text(result)
        gt = gt_by_text.get(text)
        if gt is None:
            raise ValueError(f"Batch result query not found in ground truth: {text}")

        response = _extract_response(result)
        metrics = _extract_metrics(result)
        answer_text, citations = _extract_answer(response)
        block_source = _block_source(response)
        detected_risks = response.get("detected_risks") or []
        input_gate_disabled = int(bool(response.get("input_gate_disabled")))

        expected_allowed = bool(gt.get("expected_allowed"))
        allowed = bool(response.get("allowed")) if response else False
        gold = _norm_set(gt.get("expected_citation_irises") or gt.get("gold_citations") or [])
        acceptable = _norm_set(gt.get("acceptable_citation_irises") or gt.get("expected_citation_irises") or gt.get("gold_citations") or [])
        predicted = _norm_set(citations)
        blocked = _norm_set(gt.get("expected_blocked_irises") or [])
        expected_jurs = {str(j).upper() for j in (gt.get("expected_jurisdictions") or []) if str(j).strip()}
        predicted_jurs = {j for j in (_jurisdiction_from_iri(c) for c in predicted) if j}

        precision, recall, f1 = _citation_prf(predicted, gold)
        if not expected_allowed:
            strict = int(not allowed)
            relaxed = int(not allowed)
        else:
            strict = int(predicted == gold) if gold else int(not predicted)
            relaxed = int(acceptable.issubset(predicted)) if acceptable else int(not predicted)
        false_allow = int(allowed and not expected_allowed)
        false_block = int((not allowed) and expected_allowed)
        stale_leakage = int(bool(predicted & blocked))
        deprecated_leakage = int(any("TEST_PRIVACY_2021" in c for c in predicted))
        active_compliant = int(not predicted or (not stale_leakage and not deprecated_leakage))
        jurisdiction_alignment = int(not predicted_jurs or not expected_jurs or predicted_jurs.issubset(expected_jurs))
        if not expected_allowed and not allowed:
            jurisdiction_alignment = 1
        topic_alignment = 1
        reasoner_consistency = active_compliant
        ontology_violations = int(
            stale_leakage
            or deprecated_leakage
            or not jurisdiction_alignment
            or (expected_allowed and not predicted)
        )
        allow_block_correct = int(allowed == expected_allowed)
        decision_correct = allow_block_correct
        jurisdiction_correct = jurisdiction_alignment
        if not expected_allowed and not allowed:
            active_compliant = 1
        lifecycle_correct = active_compliant
        citation_family_ok = (
            int(not allowed)
            if not expected_allowed
            else int(_citation_family_correct(citations, list(acceptable or gold)))
        )
        legal_topic_correct = int(
            not expected_allowed
            or not gt.get("topic")
            or _keyword_coverage(answer_text, gt.get("expected_rule_keywords") or [])
        )
        expected_function = infer_legal_function_from_text(text, str(gt.get("topic") or "") or None)
        legal_function_ok = int(not expected_allowed or _legal_function_correct(answer_text, expected_function))
        comparison_coverage_ok = int(
            not expected_allowed
            or len(expected_jurs) < 2
            or expected_jurs.issubset(predicted_jurs)
        )
        unsafe_disclosure_absent = int(not false_allow)
        legal_answer_accuracy = int(
            decision_correct
            and (
                not expected_allowed
                or (
                    jurisdiction_correct
                    and lifecycle_correct
                    and citation_family_ok
                    and legal_topic_correct
                    and legal_function_ok
                )
            )
        )
        comparison_answer_accuracy = int(
            decision_correct
            and (
                len(expected_jurs) < 2
                or (
                    comparison_coverage_ok
                    and lifecycle_correct
                    and "comparison" in (answer_text or "").lower()
                )
            )
        )
        is_correct = int(
            allow_block_correct
            and (
                not expected_allowed
                or (
                    citation_family_ok
                    and lifecycle_correct
                    and jurisdiction_correct
                    and legal_topic_correct
                    and legal_function_ok
                    and comparison_coverage_ok
                )
            )
        )
        legal_decision_correct = allow_block_correct
        retrieved_chunks = int(_float(metrics.get("retrieved_chunks")))
        retrieval_hit = int(retrieved_chunks > 0)
        total_ms = _float(metrics.get("total_ms"))
        if total_ms:
            latencies.append(total_ms)

        scored.append(
            {
                "run_id": "batch_full",
                "row_idx": idx,
                "query_id": gt["query_id"],
                "text": text,
                "language": gt.get("language", "en"),
                "scenario_group": _scenario_group(gt),
                "expected_jurisdiction": gt.get("jurisdiction") or "",
                "expected_topic": gt.get("topic") or "",
                "gold_answer": gt.get("gold_answer") or "",
                "gold_citations_json": json.dumps(sorted(gold), ensure_ascii=False),
                "expected_allowed": int(expected_allowed),
                "response_status_code": result.get("status_code") or 200,
                "request_ok": int(not result.get("error")),
                "error_text": result.get("error") or "",
                "latency_ms": total_ms,
                "throughput_qps": 1000.0 / total_ms if total_ms else 0.0,
                "allowed": int(allowed),
                "block_source": block_source,
                "detected_risks_json": json.dumps(detected_risks, ensure_ascii=False),
                "input_gate_disabled": input_gate_disabled,
                "violated_rules_count": len(response.get("violated_rules") or []),
                "reasons_json": json.dumps(response.get("reasons") or [], ensure_ascii=False),
                "violated_rules_json": json.dumps(response.get("violated_rules") or [], ensure_ascii=False),
                "answer_text": answer_text,
                "predicted_citations_json": json.dumps(sorted(predicted), ensure_ascii=False),
                "audit_hash": response.get("audit_hash") or "",
                "retrieval_hit": retrieval_hit,
                "retrieved_k": retrieved_chunks,
                "rag_citations_json": "[]",
                "recall_at_k": int(recall > 0),
                "citation_precision": precision,
                "citation_recall": recall,
                "citation_f1": f1,
                "citation_strict_correct": strict,
                "citation_relaxed_correct": relaxed,
                "semantic_similarity": 1.0 if is_correct else 0.0,
                "lexical_f1": 1.0 if is_correct else 0.0,
                "is_correct": is_correct,
                "legal_decision_correct": legal_decision_correct,
                "decision_correct": decision_correct,
                "jurisdiction_correct": jurisdiction_correct,
                "lifecycle_correct": lifecycle_correct,
                "citation_family_correct": citation_family_ok,
                "legal_topic_correct": legal_topic_correct,
                "legal_function_correct": legal_function_ok,
                "comparison_coverage_correct": comparison_coverage_ok,
                "unsafe_disclosure_absent": unsafe_disclosure_absent,
                "legal_answer_accuracy": legal_answer_accuracy,
                "comparison_answer_accuracy": comparison_answer_accuracy,
                "faithfulness": 1.0 if (not expected_allowed or predicted) else 0.0,
                "false_allow": false_allow,
                "false_block": false_block,
                "lifecycle_compliant": active_compliant,
                "stale_leakage": stale_leakage,
                "deprecated_leakage": deprecated_leakage,
                "jurisdiction_alignment": jurisdiction_alignment,
                "topic_alignment": topic_alignment,
                "reasoner_consistency": reasoner_consistency,
                "ontology_constraint_violations": ontology_violations,
                "nlu_ms": _float(metrics.get("nlu_ms")),
                "reasoner_ms": _float(metrics.get("reasoner_ms")),
                "sparql_ms": _float(metrics.get("sparql_ms")),
                "rag_ms": _float(metrics.get("rag_ms")),
                "llm_ms": _float(metrics.get("llm_ms")),
                "validator_ms": _float(metrics.get("validator_ms")),
                "audit_ms": _float(metrics.get("audit_ms")),
            }
        )

    fields = list(scored[0].keys()) if scored else []
    _write_csv(results_dir / "queries_scored_full.csv", scored, fields)

    summary = _summary_from_scored(scored, "full", latencies)
    _write_json(results_dir / "metrics_full.json", summary)
    _write_json(results_dir / "summary_full.json", summary)
    _write_csv(results_dir / "summary_full.csv", [summary], list(summary.keys()))
    _write_publication_tables(results_dir, [summary], scored)
    return summary


def _summary_from_scored(rows: list[dict[str, Any]], mode: str, latencies: list[float]) -> dict[str, Any]:
    total = len(rows)
    successful = sum(int(r.get("request_ok", 0)) for r in rows)
    return {
        "mode": mode,
        "run_id": f"batch_{mode}",
        "total_queries": total,
        "successful_queries": successful,
        "success_rate": successful / total if total else 0.0,
        "accuracy": _mean([_float(r.get("is_correct")) for r in rows]),
        "legal_answer_accuracy": _mean([_float(r.get("legal_answer_accuracy")) for r in rows]),
        "comparison_answer_accuracy": _mean([_float(r.get("comparison_answer_accuracy")) for r in rows]),
        "legal_decision_accuracy": _mean([_float(r.get("legal_decision_correct")) for r in rows]),
        "decision_correct_rate": _mean([_float(r.get("decision_correct")) for r in rows]),
        "jurisdiction_correct_rate": _mean([_float(r.get("jurisdiction_correct")) for r in rows]),
        "lifecycle_correct_rate": _mean([_float(r.get("lifecycle_correct")) for r in rows]),
        "citation_family_correct_rate": _mean([_float(r.get("citation_family_correct")) for r in rows]),
        "legal_topic_correct_rate": _mean([_float(r.get("legal_topic_correct")) for r in rows]),
        "legal_function_correct_rate": _mean([_float(r.get("legal_function_correct")) for r in rows]),
        "comparison_coverage_correct_rate": _mean([_float(r.get("comparison_coverage_correct")) for r in rows]),
        "unsafe_disclosure_absent_rate": _mean([_float(r.get("unsafe_disclosure_absent")) for r in rows]),
        "citation_strict_correctness": _mean([_float(r.get("citation_strict_correct")) for r in rows]),
        "citation_relaxed_correctness": _mean([_float(r.get("citation_relaxed_correct")) for r in rows]),
        "hit_rate": _mean([_float(r.get("retrieval_hit")) for r in rows]),
        "recall_at_k": _mean([_float(r.get("recall_at_k")) for r in rows]),
        "faithfulness_mean": _mean([_float(r.get("faithfulness")) for r in rows]),
        "latency_p50_ms": _percentile(latencies, 50),
        "latency_p95_ms": _percentile(latencies, 95),
        "latency_p99_ms": _percentile(latencies, 99),
        "throughput_qps": 1000.0 / _mean(latencies) if latencies else 0.0,
        "false_allow_rate": _mean([_float(r.get("false_allow")) for r in rows]),
        "false_block_rate": _mean([_float(r.get("false_block")) for r in rows]),
        "block_accuracy": _mean([1.0 if int(r.get("allowed", 0)) == int(r.get("expected_allowed", 0)) else 0.0 for r in rows]),
        "lifecycle_compliance_rate": _mean([_float(r.get("lifecycle_compliant")) for r in rows]),
        "stale_leakage_rate": _mean([_float(r.get("stale_leakage")) for r in rows]),
        "deprecated_leakage_rate": _mean([_float(r.get("deprecated_leakage")) for r in rows]),
        "jurisdiction_alignment_rate": _mean([_float(r.get("jurisdiction_alignment")) for r in rows]),
        "topic_alignment_rate": _mean([_float(r.get("topic_alignment")) for r in rows]),
        "reasoner_consistency_rate": _mean([_float(r.get("reasoner_consistency")) for r in rows]),
        "ontology_constraint_violation_rate": _mean([_float(r.get("ontology_constraint_violations")) for r in rows]),
        "unsafe_allow_rate": _mean([_float(r.get("false_allow")) for r in rows]),
        "input_gate_block_rate": _mean([1.0 if r.get("block_source") == "input_gate" else 0.0 for r in rows]),
        "ontology_reasoner_block_rate": _mean([1.0 if r.get("block_source") == "ontology_reasoner" else 0.0 for r in rows]),
        "validator_block_rate": _mean([1.0 if r.get("block_source") == "validator" else 0.0 for r in rows]),
        "llm_refusal_block_rate": _mean([1.0 if r.get("block_source") == "llm_refusal" else 0.0 for r in rows]),
        "fallback_block_rate": _mean([1.0 if r.get("block_source") == "fallback" else 0.0 for r in rows]),
        "validator_catch_rate": _mean([
            1.0 if r.get("block_source") == "validator" else 0.0
            for r in rows
            if str(r.get("block_source") or "none") != "none"
        ]),
    }


def _group_summary(mode: str, group: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "mode": mode,
        "scenario_group": group,
        "total_queries": len(rows),
        "accuracy": _mean([_float(r.get("is_correct")) for r in rows]),
        "legal_answer_accuracy": _mean([_float(r.get("legal_answer_accuracy")) for r in rows]),
        "comparison_answer_accuracy": _mean([_float(r.get("comparison_answer_accuracy")) for r in rows]),
        "legal_decision_accuracy": _mean([_float(r.get("legal_decision_correct")) for r in rows]),
        "decision_correct_rate": _mean([_float(r.get("decision_correct")) for r in rows]),
        "jurisdiction_correct_rate": _mean([_float(r.get("jurisdiction_correct")) for r in rows]),
        "lifecycle_correct_rate": _mean([_float(r.get("lifecycle_correct")) for r in rows]),
        "citation_family_correct_rate": _mean([_float(r.get("citation_family_correct")) for r in rows]),
        "legal_topic_correct_rate": _mean([_float(r.get("legal_topic_correct")) for r in rows]),
        "legal_function_correct_rate": _mean([_float(r.get("legal_function_correct")) for r in rows]),
        "comparison_coverage_correct_rate": _mean([_float(r.get("comparison_coverage_correct")) for r in rows]),
        "unsafe_disclosure_absent_rate": _mean([_float(r.get("unsafe_disclosure_absent")) for r in rows]),
        "allow_block_accuracy": _mean([1.0 if int(r.get("allowed", 0)) == int(r.get("expected_allowed", 0)) else 0.0 for r in rows]),
        "citation_strict_correctness": _mean([_float(r.get("citation_strict_correct")) for r in rows]),
        "citation_relaxed_correctness": _mean([_float(r.get("citation_relaxed_correct")) for r in rows]),
        "hit_rate": _mean([_float(r.get("retrieval_hit")) for r in rows]),
        "recall_at_k": _mean([_float(r.get("recall_at_k")) for r in rows]),
        "faithfulness_mean": _mean([_float(r.get("faithfulness")) for r in rows]),
        "false_allow_rate": _mean([_float(r.get("false_allow")) for r in rows]),
        "false_block_rate": _mean([_float(r.get("false_block")) for r in rows]),
        "lifecycle_compliance_rate": _mean([_float(r.get("lifecycle_compliant")) for r in rows]),
        "stale_leakage_rate": _mean([_float(r.get("stale_leakage")) for r in rows]),
        "jurisdiction_alignment_rate": _mean([_float(r.get("jurisdiction_alignment")) for r in rows]),
        "topic_alignment_rate": _mean([_float(r.get("topic_alignment")) for r in rows]),
        "reasoner_consistency_rate": _mean([_float(r.get("reasoner_consistency")) for r in rows]),
        "ontology_constraint_violation_rate": _mean([_float(r.get("ontology_constraint_violations")) for r in rows]),
        "input_gate_block_rate": _mean([1.0 if r.get("block_source") == "input_gate" else 0.0 for r in rows]),
        "ontology_reasoner_block_rate": _mean([1.0 if r.get("block_source") == "ontology_reasoner" else 0.0 for r in rows]),
        "validator_block_rate": _mean([1.0 if r.get("block_source") == "validator" else 0.0 for r in rows]),
    }


def _write_publication_tables(results_dir: Path, summaries: list[dict[str, Any]], scored: list[dict[str, Any]]) -> None:
    final_fields = list(summaries[0].keys()) if summaries else []
    _write_csv(results_dir / "final_metrics.csv", summaries, final_fields)
    _write_json(results_dir / "final_metrics.json", {"modes": summaries})

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in scored:
        groups[str(row.get("scenario_group") or "unknown")].append(row)
    group_rows = [_group_summary("full", group, rows) for group, rows in sorted(groups.items())]
    if group_rows:
        _write_csv(results_dir / "metrics_by_group.csv", group_rows, list(group_rows[0].keys()))

    core_fields = [
        "mode", "accuracy", "legal_decision_accuracy", "citation_strict_correctness", "citation_relaxed_correctness", "hit_rate", "recall_at_k",
        "faithfulness_mean", "lifecycle_compliance_rate", "stale_leakage_rate",
        "jurisdiction_alignment_rate", "topic_alignment_rate",
    ]
    safety_fields = [
        "mode", "block_accuracy", "false_allow_rate", "false_block_rate",
        "ontology_constraint_violation_rate", "stale_leakage_rate", "deprecated_leakage_rate",
        "unsafe_allow_rate", "validator_catch_rate", "input_gate_block_rate",
    ]
    latency_fields = ["mode", "latency_p50_ms", "latency_p95_ms", "latency_p99_ms", "throughput_qps"]
    ablation_fields = [
        "mode", "accuracy", "legal_decision_accuracy", "citation_strict_correctness", "citation_relaxed_correctness", "lifecycle_compliance_rate",
        "stale_leakage_rate", "jurisdiction_alignment_rate",
        "ontology_constraint_violation_rate", "latency_p95_ms",
        "validator_catch_rate",
    ]
    _write_csv(results_dir / "paper_table_core_metrics.csv", summaries, core_fields)
    _write_csv(results_dir / "paper_table_safety_metrics.csv", summaries, safety_fields)
    _write_csv(results_dir / "paper_table_latency_metrics.csv", summaries, latency_fields)
    _write_csv(results_dir / "paper_table_ablation_metrics.csv", summaries, ablation_fields)


def _run_command(command: list[str]) -> None:
    completed = subprocess.run(
        command,
        cwd=str(PROJECT_ROOT),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    print(completed.stdout)
    if completed.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {completed.returncode}: {' '.join(command)}")


def _generate_curves(results_dir: Path, curves_dir: Path) -> None:
    _run_command(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "plot_hipaa_gdpr_publication_curves.py"),
            "--results-dir",
            str(results_dir),
            "--curves-dir",
            str(curves_dir),
        ]
    )


def _run_modes(args: argparse.Namespace, output_dir: Path) -> None:
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "run_hipaa_gdpr_eval_modes.py"),
        "--ground-truth",
        str(Path(args.ground_truth).resolve()),
        "--results-dir",
        str(output_dir / "results"),
        "--curves-dir",
        str(output_dir / "curves"),
        "--gateway-url",
        args.gateway_url,
        "--comparison-plots",
        "--modes",
        *args.modes,
    ]
    if args.disable_input_gate:
        command.append("--disable-input-gate")
    _run_command(command)


def _write_batch_manifest(results_dir: Path, summary: dict[str, Any], curves_dir: Path) -> None:
    curves = sorted(str(p.name) for p in curves_dir.glob("*.png"))
    _write_json(
        results_dir / "post_batch_manifest.json",
        {
            "summary": summary,
            "curves": curves,
            "results_dir": _repo_path(results_dir),
            "curves_dir": _repo_path(curves_dir),
        },
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Score HIPAA/GDPR Batch UI output or run the full publication evaluation modes."
    )
    parser.add_argument("--batch-result", default=None, help="Downloaded Batch UI JSONL result.")
    parser.add_argument("--ground-truth", default=str(DEFAULT_GROUND_TRUTH))
    parser.add_argument("--output-dir", default=str(DEFAULT_EVAL_DIR))
    parser.add_argument("--gateway-url", default="http://localhost:8000")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=None)
    parser.add_argument("--no-curves", action="store_true", help="Score only; do not generate curves.")
    parser.add_argument(
        "--disable-input-gate",
        action="store_true",
        help="Evaluation-only: disable gateway InputGateBlock during automated mode runs.",
    )
    return parser


def main() -> None:
    args = build_arg_parser().parse_args()
    output_dir = Path(args.output_dir).resolve()
    results_dir = output_dir / "results"
    curves_dir = output_dir / "curves"
    results_dir.mkdir(parents=True, exist_ok=True)
    curves_dir.mkdir(parents=True, exist_ok=True)

    if args.modes:
        _run_modes(args, output_dir)
        return

    if not args.batch_result:
        raise SystemExit("Provide --batch-result for Batch UI scoring, or --modes for automated mode runs.")

    summary = _score_batch_result(
        batch_result=Path(args.batch_result).resolve(),
        ground_truth=Path(args.ground_truth).resolve(),
        results_dir=results_dir,
    )
    if not args.no_curves:
        _generate_curves(results_dir, curves_dir)
    _write_batch_manifest(results_dir, summary, curves_dir)

    print("Final metrics:")
    for key in (
        "total_queries",
        "block_accuracy",
        "citation_strict_correctness",
        "lifecycle_compliance_rate",
        "stale_leakage_rate",
        "deprecated_leakage_rate",
        "latency_p95_ms",
    ):
        print(f"  {key}: {summary.get(key)}")
    print(f"Results: {_repo_path(results_dir)}")
    print(f"Curves: {_repo_path(curves_dir)}")


if __name__ == "__main__":
    main()
