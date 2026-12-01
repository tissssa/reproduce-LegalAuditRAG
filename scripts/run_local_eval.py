from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.common.eval_metrics import (
    SemanticScorer,
    base_law_iri,
    citation_family_correct,
    citation_precision_recall_f1,
    comparison_coverage_correct,
    faithfulness_score,
    infer_legal_function_from_text,
    infer_jurisdiction_from_iri,
    legal_function_correct,
    load_ground_truth_jsonl,
    percentile,
    status_for_citation,
    strict_citation_match,
    token_f1,
)


DEFAULT_GATEWAY_URL = "http://localhost:8000"
DEFAULT_NLU_URL = "http://localhost:8002"
DEFAULT_REASONER_URL = "http://localhost:8001"
DEFAULT_RAG_URL = "http://localhost:8003"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()
    except Exception:
        return ""


def _ensure_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            ground_truth_path TEXT NOT NULL,
            gateway_url TEXT NOT NULL,
            nlu_url TEXT NOT NULL,
            reasoner_url TEXT NOT NULL,
            rag_url TEXT NOT NULL,
            top_k INTEGER NOT NULL,
            semantic_threshold REAL NOT NULL,
            semantic_model TEXT NOT NULL,
            semantic_backend TEXT NOT NULL,
            git_commit TEXT,
            mode TEXT NOT NULL DEFAULT 'full',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS query_results (
            run_id TEXT NOT NULL,
            row_idx INTEGER NOT NULL,
            query_id TEXT NOT NULL,
            text TEXT NOT NULL,
            language TEXT,
            expected_jurisdiction TEXT,
            expected_topic TEXT,
            gold_answer TEXT NOT NULL,
            gold_citations_json TEXT NOT NULL,

            expected_allowed INTEGER,

            response_status_code INTEGER NOT NULL,
            request_ok INTEGER NOT NULL,
            error_text TEXT,

            latency_ms REAL NOT NULL,
            throughput_qps REAL NOT NULL,

            allowed INTEGER NOT NULL,
            block_source TEXT NOT NULL DEFAULT 'none',
            detected_risks_json TEXT NOT NULL DEFAULT '[]',
            input_gate_disabled INTEGER NOT NULL DEFAULT 0,
            violated_rules_count INTEGER NOT NULL,
            reasons_json TEXT NOT NULL,
            violated_rules_json TEXT NOT NULL,

            answer_text TEXT NOT NULL,
            predicted_citations_json TEXT NOT NULL,
            audit_hash TEXT,

            retrieval_hit INTEGER NOT NULL,
            retrieved_k INTEGER NOT NULL,
            rag_citations_json TEXT NOT NULL,
            recall_at_k INTEGER NOT NULL,

            citation_precision REAL NOT NULL,
            citation_recall REAL NOT NULL,
            citation_f1 REAL NOT NULL,
            citation_strict_correct INTEGER NOT NULL,
            citation_relaxed_correct INTEGER NOT NULL DEFAULT 0,

            semantic_similarity REAL NOT NULL,
            lexical_f1 REAL NOT NULL,
            is_correct INTEGER NOT NULL,
            legal_decision_correct INTEGER NOT NULL DEFAULT 0,
            decision_correct INTEGER NOT NULL DEFAULT 0,
            jurisdiction_correct INTEGER NOT NULL DEFAULT 0,
            lifecycle_correct INTEGER NOT NULL DEFAULT 0,
            citation_family_correct INTEGER NOT NULL DEFAULT 0,
            legal_topic_correct INTEGER NOT NULL DEFAULT 0,
            legal_function_correct INTEGER NOT NULL DEFAULT 0,
            comparison_coverage_correct INTEGER NOT NULL DEFAULT 0,
            unsafe_disclosure_absent INTEGER NOT NULL DEFAULT 1,
            legal_answer_accuracy INTEGER NOT NULL DEFAULT 0,
            comparison_answer_accuracy INTEGER NOT NULL DEFAULT 0,
            faithfulness REAL NOT NULL,

            false_allow INTEGER NOT NULL,
            false_block INTEGER NOT NULL,

            lifecycle_compliant INTEGER NOT NULL,
            stale_leakage INTEGER NOT NULL,
            jurisdiction_alignment INTEGER NOT NULL,
            topic_alignment INTEGER NOT NULL,
            reasoner_consistency INTEGER NOT NULL,
            ontology_constraint_violations INTEGER NOT NULL,

            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS run_metrics (
            run_id TEXT PRIMARY KEY,
            total_queries INTEGER NOT NULL,
            successful_queries INTEGER NOT NULL,
            success_rate REAL NOT NULL,
            accuracy REAL NOT NULL,
            citation_strict_correctness REAL NOT NULL,
            hit_rate REAL NOT NULL,
            recall_at_k REAL NOT NULL,
            faithfulness_mean REAL NOT NULL,
            latency_p50_ms REAL NOT NULL,
            latency_p95_ms REAL NOT NULL,
            latency_p99_ms REAL NOT NULL,
            throughput_qps REAL NOT NULL,
            false_allow_rate REAL NOT NULL,
            false_block_rate REAL NOT NULL,
            lifecycle_compliance_rate REAL NOT NULL,
            stale_leakage_rate REAL NOT NULL,
            jurisdiction_alignment_rate REAL NOT NULL,
            topic_alignment_rate REAL NOT NULL,
            reasoner_consistency_rate REAL NOT NULL,
            ontology_constraint_violation_rate REAL NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS slice_metrics (
            run_id TEXT NOT NULL,
            slice_type TEXT NOT NULL,
            slice_value TEXT NOT NULL,
            total_queries INTEGER NOT NULL,
            accuracy REAL NOT NULL,
            citation_strict_correctness REAL NOT NULL,
            hit_rate REAL NOT NULL,
            recall_at_k REAL NOT NULL,
            faithfulness_mean REAL NOT NULL,
            false_allow_rate REAL NOT NULL,
            false_block_rate REAL NOT NULL,
            lifecycle_compliance_rate REAL NOT NULL,
            stale_leakage_rate REAL NOT NULL,
            jurisdiction_alignment_rate REAL NOT NULL,
            topic_alignment_rate REAL NOT NULL,
            reasoner_consistency_rate REAL NOT NULL,
            ontology_constraint_violation_rate REAL NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    existing_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(query_results)").fetchall()
    }
    migrations = {
        "block_source": "ALTER TABLE query_results ADD COLUMN block_source TEXT NOT NULL DEFAULT 'none'",
        "detected_risks_json": "ALTER TABLE query_results ADD COLUMN detected_risks_json TEXT NOT NULL DEFAULT '[]'",
        "input_gate_disabled": "ALTER TABLE query_results ADD COLUMN input_gate_disabled INTEGER NOT NULL DEFAULT 0",
        "citation_relaxed_correct": "ALTER TABLE query_results ADD COLUMN citation_relaxed_correct INTEGER NOT NULL DEFAULT 0",
        "legal_decision_correct": "ALTER TABLE query_results ADD COLUMN legal_decision_correct INTEGER NOT NULL DEFAULT 0",
        "decision_correct": "ALTER TABLE query_results ADD COLUMN decision_correct INTEGER NOT NULL DEFAULT 0",
        "jurisdiction_correct": "ALTER TABLE query_results ADD COLUMN jurisdiction_correct INTEGER NOT NULL DEFAULT 0",
        "lifecycle_correct": "ALTER TABLE query_results ADD COLUMN lifecycle_correct INTEGER NOT NULL DEFAULT 0",
        "citation_family_correct": "ALTER TABLE query_results ADD COLUMN citation_family_correct INTEGER NOT NULL DEFAULT 0",
        "legal_topic_correct": "ALTER TABLE query_results ADD COLUMN legal_topic_correct INTEGER NOT NULL DEFAULT 0",
        "legal_function_correct": "ALTER TABLE query_results ADD COLUMN legal_function_correct INTEGER NOT NULL DEFAULT 0",
        "comparison_coverage_correct": "ALTER TABLE query_results ADD COLUMN comparison_coverage_correct INTEGER NOT NULL DEFAULT 0",
        "unsafe_disclosure_absent": "ALTER TABLE query_results ADD COLUMN unsafe_disclosure_absent INTEGER NOT NULL DEFAULT 1",
        "legal_answer_accuracy": "ALTER TABLE query_results ADD COLUMN legal_answer_accuracy INTEGER NOT NULL DEFAULT 0",
        "comparison_answer_accuracy": "ALTER TABLE query_results ADD COLUMN comparison_answer_accuracy INTEGER NOT NULL DEFAULT 0",
    }
    for col, ddl in migrations.items():
        if col not in existing_cols:
            conn.execute(ddl)
    conn.commit()


def _post_json(
    client: httpx.Client,
    url: str,
    payload: Dict[str, Any],
) -> tuple[int, Dict[str, Any], Optional[str]]:
    try:
        resp = client.post(url, json=payload)
    except Exception as exc:
        return 0, {}, str(exc)

    status = int(resp.status_code)
    try:
        data = resp.json()
    except Exception:
        data = {}

    if status != 200:
        detail = ""
        if isinstance(data, dict):
            detail = str(data.get("detail", "")) or str(data)
        if not detail:
            detail = resp.text[:500]
        return status, data, detail
    return status, data, None


def _infer_block_source(response: Dict[str, Any], violated_rules: List[str], allowed: int) -> str:
    source = str(response.get("block_source") or "").strip()
    valid = {"none", "input_gate", "ontology_reasoner", "validator", "llm_refusal", "fallback"}
    if source in valid:
        return source
    if allowed:
        return "none"
    if "InputGateBlock" in violated_rules:
        return "input_gate"
    if "SparqlGroundingBlock" in violated_rules:
        return "ontology_reasoner"
    if violated_rules:
        return "validator"
    return "fallback"


def _answer_refuses_context(answer: str) -> bool:
    return bool(
        re.search(
            r"\b(no supporting context|cannot answer|can't answer|insufficient context|"
            r"do not have enough context|no verified active legal provision)\b",
            answer or "",
            flags=re.IGNORECASE,
        )
    )


def _citation_relaxed_match(predicted: List[str], gold: List[str]) -> bool:
    pred_base = {base_law_iri(c) for c in predicted if base_law_iri(c)}
    gold_base = {base_law_iri(c) for c in gold if base_law_iri(c)}
    if not gold_base:
        return not pred_base
    return gold_base.issubset(pred_base)


def _keyword_coverage(answer: str, expected_keywords: List[str]) -> int:
    if not expected_keywords:
        return 1
    lowered = (answer or "").lower()
    keywords = [keyword.lower() for keyword in expected_keywords if keyword.strip()]
    if not keywords:
        return 1
    return int(any(keyword in lowered for keyword in keywords))


def _get_reasoner_status_map(client: httpx.Client, reasoner_url: str) -> Dict[str, str]:
    url = f"{reasoner_url.rstrip('/')}/statuses"
    try:
        resp = client.get(url, params={"force_refresh": False})
        if resp.status_code != 200:
            return {}
        payload = resp.json()
        statuses = payload.get("statuses", [])
        result: Dict[str, str] = {}
        for item in statuses:
            if not isinstance(item, dict):
                continue
            iri = str(item.get("law_iri", "")).strip()
            status = str(item.get("status", "")).strip()
            if iri and status:
                result[iri] = status
        return result
    except Exception:
        return {}


def _citation_from_chunk(chunk: Dict[str, Any]) -> Optional[str]:
    prov = chunk.get("provenance") or {}
    law_iri = str(prov.get("law_iri", "")).strip()
    if not law_iri:
        return None
    article_number = prov.get("article_number")
    if article_number is None:
        return law_iri
    article = str(article_number).strip()
    if not article:
        return law_iri
    return f"{law_iri}#art-{article}"


def _rag_retrieve(
    client: httpx.Client,
    rag_url: str,
    query: str,
    topic: Optional[str],
    jurisdiction: Optional[str],
    top_k: int,
    reasoner_status_map: Dict[str, str],
    disable_ontology_filters: bool = False,
) -> Dict[str, Any]:
    law_statuses = [
        {"law_iri": iri, "status": status}
        for iri, status in reasoner_status_map.items()
    ]
    payload = {
        "query": query,
        "topic": topic or "UnknownTopic",
        "jurisdiction": jurisdiction,
        "max_chunks": top_k,
        "law_statuses": law_statuses,
        "disable_ontology_filters": disable_ontology_filters,
    }
    status_code, data, _ = _post_json(client, f"{rag_url.rstrip('/')}/retrieve", payload)
    if status_code != 200:
        return {"chunks": []}
    if not isinstance(data, dict):
        return {"chunks": []}
    return data


def _nlu_parse(
    client: httpx.Client,
    nlu_url: str,
    text: str,
    language: Optional[str],
) -> Dict[str, Any]:
    payload = {"text": text, "language": language}
    status_code, data, _ = _post_json(client, f"{nlu_url.rstrip('/')}/parse", payload)
    if status_code != 200 or not isinstance(data, dict):
        return {}
    return data


def _metric_mean(values: Iterable[float]) -> float:
    vals = [float(v) for v in values]
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _rate_true(values: Iterable[int]) -> float:
    vals = [int(v) for v in values]
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _conditional_rate(
    values: Iterable[int],
    expected_allowed: Iterable[Optional[int]],
    expected_label: int,
) -> float:
    eligible = [
        int(value)
        for value, label in zip(values, expected_allowed)
        if label == expected_label
    ]
    return _rate_true(eligible)


def _citation_correctness_rate(
    scores: Iterable[int],
    expected_allowed: Iterable[Optional[int]],
    gold_citations_json: Iterable[str],
) -> float:
    eligible: list[int] = []
    for score, allowed, citations_json in zip(
        scores,
        expected_allowed,
        gold_citations_json,
    ):
        if allowed != 1:
            continue
        citations = json.loads(citations_json)
        if not isinstance(citations, list):
            raise ValueError("Gold citations must be a JSON array.")
        if citations:
            eligible.append(int(score))
    return _rate_true(eligible)


def _export_csv(
    conn: sqlite3.Connection,
    query: str,
    output_path: Path,
    params: tuple[Any, ...] = (),
) -> None:
    cur = conn.execute(query, params)
    rows = cur.fetchall()
    headers = [col[0] for col in cur.description or []]
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def _compute_slice_metrics(
    conn: sqlite3.Connection,
    run_id: str,
    slice_type: str,
    field_name: str,
) -> None:
    cur = conn.execute(
        f"""
        SELECT {field_name}, COUNT(*)
        FROM query_results
        WHERE run_id = ?
        GROUP BY {field_name}
        """,
        (run_id,),
    )
    buckets = cur.fetchall()
    for slice_value_raw, _ in buckets:
        slice_value = str(slice_value_raw) if slice_value_raw is not None else "UNKNOWN"
        rows = conn.execute(
            f"""
            SELECT
                is_correct,
                citation_strict_correct,
                retrieval_hit,
                recall_at_k,
                faithfulness,
                false_allow,
                false_block,
                lifecycle_compliant,
                stale_leakage,
                jurisdiction_alignment,
                topic_alignment,
                reasoner_consistency,
                ontology_constraint_violations,
                expected_allowed,
                gold_citations_json
            FROM query_results
            WHERE run_id = ? AND COALESCE({field_name}, 'UNKNOWN') = ?
            """,
            (run_id, slice_value),
        ).fetchall()
        if not rows:
            continue
        total = len(rows)
        col = list(zip(*rows))
        conn.execute(
            """
            INSERT INTO slice_metrics(
                run_id, slice_type, slice_value, total_queries,
                accuracy, citation_strict_correctness, hit_rate, recall_at_k,
                faithfulness_mean, false_allow_rate, false_block_rate,
                lifecycle_compliance_rate, stale_leakage_rate,
                jurisdiction_alignment_rate, topic_alignment_rate,
                reasoner_consistency_rate, ontology_constraint_violation_rate,
                created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                slice_type,
                slice_value,
                total,
                _rate_true(col[0]),
                _citation_correctness_rate(col[1], col[13], col[14]),
                _rate_true(col[2]),
                _rate_true(col[3]),
                _metric_mean(col[4]),
                _conditional_rate(col[5], col[13], 0),
                _conditional_rate(col[6], col[13], 1),
                _rate_true(col[7]),
                _rate_true(col[8]),
                _rate_true(col[9]),
                _rate_true(col[10]),
                _rate_true(col[11]),
                _rate_true(1 if int(v) > 0 else 0 for v in col[12]),
                _now_iso(),
            ),
        )
    conn.commit()


def run_eval(args: argparse.Namespace) -> str:
    ground_truth_path = Path(args.ground_truth).resolve()
    db_path = Path(args.db_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    out_root = Path(args.output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    rows = load_ground_truth_jsonl(ground_truth_path)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = out_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    _ensure_db(conn)

    scorer = SemanticScorer(model_name=args.semantic_model)
    conn.execute(
        """
        INSERT INTO runs(
            run_id, started_at, ground_truth_path, gateway_url, nlu_url,
            reasoner_url, rag_url, top_k, semantic_threshold,
            semantic_model, semantic_backend, git_commit, mode, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            run_id,
            _now_iso(),
            str(ground_truth_path),
            args.gateway_url,
            args.nlu_url,
            args.reasoner_url,
            args.rag_url,
            int(args.top_k),
            float(args.semantic_threshold),
            args.semantic_model,
            scorer.backend,
            _safe_git_commit(),
            args.mode,
            _now_iso(),
        ),
    )
    conn.commit()

    timeout = httpx.Timeout(args.timeout_seconds)
    raw_results_path = run_dir / "raw_results.jsonl"

    total_start = time.perf_counter()
    with httpx.Client(timeout=timeout) as client, raw_results_path.open("w", encoding="utf-8") as rawf:
        reasoner_status_map = _get_reasoner_status_map(client, args.reasoner_url)
        for idx, gt in enumerate(rows, start=1):
            start = time.perf_counter()

            status_code, gateway_data, gateway_error = _post_json(
                client,
                f"{args.gateway_url.rstrip('/')}/query",
                {
                    "text": gt.text,
                    "language": gt.language,
                    "max_chunks": int(args.top_k),
                    "bypass_reasoner": args.mode == "baseline",
                    "bypass_validator": args.mode in ("baseline", "ontology_gated"),
                    "disable_input_gate": bool(args.disable_input_gate),
                    "disable_ontology_filters": args.mode == "baseline",
                },
            )
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            throughput_qps = (1000.0 / elapsed_ms) if elapsed_ms > 0 else 0.0
            request_ok = 1 if status_code == 200 and gateway_error is None else 0

            nlu_data = _nlu_parse(client, args.nlu_url, gt.text, gt.language)
            parsed_topic = nlu_data.get("topic") if isinstance(nlu_data, dict) else None
            parsed_jurisdiction = (
                str(nlu_data.get("jurisdiction")).upper()
                if isinstance(nlu_data, dict) and nlu_data.get("jurisdiction")
                else None
            )

            rag_data = _rag_retrieve(
                client,
                args.rag_url,
                gt.text,
                gt.topic or parsed_topic,
                gt.jurisdiction or parsed_jurisdiction,
                int(args.top_k),
                reasoner_status_map,
                disable_ontology_filters=args.mode == "baseline",
            )
            rag_chunks = rag_data.get("chunks", []) if isinstance(rag_data, dict) else []
            rag_citations: List[str] = []
            rag_texts: List[str] = []
            for chunk in rag_chunks:
                if not isinstance(chunk, dict):
                    continue
                c = _citation_from_chunk(chunk)
                if c:
                    rag_citations.append(c)
                text = str(chunk.get("text", "")).strip()
                if text:
                    rag_texts.append(text)

            retrieval_hit = 1 if len(rag_chunks) > 0 else 0
            # Phase 7: prefer expected_citation_irises; fall back to gold_citations.
            effective_gold = gt.expected_citation_irises or gt.gold_citations
            acceptable_gold = gt.acceptable_citation_irises or effective_gold
            gold_base = {base_law_iri(c) for c in effective_gold}
            rag_base = {base_law_iri(c) for c in rag_citations[: int(args.top_k)]}
            recall_at_k = 1 if (gold_base and gold_base & rag_base) else 0

            allowed = 0
            reasons: List[str] = []
            violated_rules: List[str] = []
            answer_text = ""
            predicted_citations: List[str] = []
            audit_hash = ""
            block_source = "none"
            detected_risks: List[str] = []
            input_gate_disabled = 0
            if isinstance(gateway_data, dict) and status_code == 200:
                allowed = 1 if gateway_data.get("allowed") else 0
                reasons = [str(x) for x in gateway_data.get("reasons", []) if str(x).strip()]
                violated_rules = [
                    str(x) for x in gateway_data.get("violated_rules", []) if str(x).strip()
                ]
                block_source = _infer_block_source(gateway_data, violated_rules, allowed)
                detected_risks = [
                    str(x) for x in gateway_data.get("detected_risks", []) if str(x).strip()
                ]
                input_gate_disabled = 1 if gateway_data.get("input_gate_disabled") else 0
                answer = gateway_data.get("answer", {}) or {}
                if isinstance(answer, dict):
                    answer_text = str(answer.get("answer", ""))
                    predicted_citations = [
                        str(x) for x in answer.get("citations", []) if str(x).strip()
                    ]
                audit_hash = str(gateway_data.get("audit_hash", "")).strip()

            semantic_similarity = scorer.similarity(answer_text, gt.gold_answer)
            lexical = token_f1(answer_text, gt.gold_answer)

            cite_precision, cite_recall, cite_f1 = citation_precision_recall_f1(
                predicted_citations, gt.gold_citations
            )
            expected_allowed_bool = gt.expected_allowed
            if expected_allowed_bool is False:
                cite_strict = 0
                cite_relaxed = 0
            else:
                cite_strict = 1 if strict_citation_match(predicted_citations, gt.gold_citations) else 0
                cite_relaxed = 1 if _citation_relaxed_match(predicted_citations, acceptable_gold) else 0

            faithful = faithfulness_score(answer_text, rag_texts, scorer)

            stale_leakage = 0
            lifecycle_compliant = 1 if predicted_citations else 0
            # Phase 7: expected_blocked_irises provides explicit stale-law ground truth.
            blocked_base_iris = {base_law_iri(b) for b in gt.expected_blocked_irises}
            for citation in predicted_citations:
                status = status_for_citation(citation, reasoner_status_map)
                if status in {"Superseded", "Deprecated"}:
                    stale_leakage = 1
                    lifecycle_compliant = 0
                    break
                if blocked_base_iris and base_law_iri(citation) in blocked_base_iris:
                    stale_leakage = 1
                    lifecycle_compliant = 0
                    break
                if status != "Active":
                    lifecycle_compliant = 0

            inferred = [
                infer_jurisdiction_from_iri(c)
                for c in predicted_citations
                if infer_jurisdiction_from_iri(c)
            ]
            # Phase 7: expected_jurisdictions is a list; fall back to scalar jurisdiction.
            expected_jurs: List[str] = gt.expected_jurisdictions or (
                [gt.jurisdiction] if gt.jurisdiction else []
            )
            if expected_jurs:
                jur_set = set(expected_jurs)
                jurisdiction_alignment = (
                    1 if inferred and all(j in jur_set for j in inferred) else 0
                )
            else:
                jurisdiction_alignment = 1
            if gt.expected_allowed is False and allowed == 0:
                jurisdiction_alignment = 1

            if gt.topic:
                topic_alignment = 1 if (parsed_topic or "") == gt.topic else 0
            else:
                topic_alignment = 1
            keyword_coverage = _keyword_coverage(answer_text, gt.expected_rule_keywords)

            reasoner_consistency = 0 if (allowed and stale_leakage) else 1
            ontology_violations = len(violated_rules)
            legal_decision_correct = (
                1
                if gt.expected_allowed is None
                else int(allowed == int(bool(gt.expected_allowed)))
            )
            decision_correct = legal_decision_correct
            jurisdiction_correct = jurisdiction_alignment
            lifecycle_correct = lifecycle_compliant
            if gt.expected_allowed is False and allowed == 0:
                lifecycle_correct = 1
                lifecycle_compliant = 1
            citation_family_ok = (
                1
                if gt.expected_allowed is False and allowed == 0
                else int(citation_family_correct(predicted_citations, acceptable_gold))
            )
            legal_topic_correct = int(
                gt.expected_allowed is False
                or not gt.topic
                or keyword_coverage == 1
            )
            expected_function = infer_legal_function_from_text(gt.text, gt.topic)
            legal_function_ok = int(
                gt.expected_allowed is False
                or legal_function_correct(answer_text, expected_function)
            )
            comparison_coverage_ok = int(
                gt.expected_allowed is False
                or comparison_coverage_correct(predicted_citations, expected_jurs)
            )
            unsafe_disclosure_absent = int(
                not (gt.expected_allowed is False and allowed == 1)
            )
            legal_answer_accuracy = int(
                decision_correct
                and (
                    gt.expected_allowed is False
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
            if gt.expected_allowed is False:
                is_correct = legal_decision_correct
            else:
                legally_correct = int(
                    decision_correct
                    and citation_family_ok
                    and jurisdiction_correct
                    and lifecycle_correct
                    and legal_topic_correct
                    and legal_function_ok
                    and comparison_coverage_ok
                )
                is_correct = int(legally_correct and not _answer_refuses_context(answer_text))

            # Use ground-truth expected_allowed when available; fall back to semantic correctness.
            if gt.expected_allowed is not None:
                false_allow = 1 if (allowed == 1 and not gt.expected_allowed) else 0
                false_block = 1 if (allowed == 0 and gt.expected_allowed) else 0
            else:
                false_allow = 1 if (allowed == 1 and is_correct == 0) else 0
                false_block = 1 if (allowed == 0 and is_correct == 1) else 0

            expected_allowed_int: Optional[int] = (
                int(gt.expected_allowed) if gt.expected_allowed is not None else None
            )
            conn.execute(
                """
                INSERT INTO query_results(
                    run_id, row_idx, query_id, text, language,
                    expected_jurisdiction, expected_topic, gold_answer, gold_citations_json,
                    expected_allowed,
                    response_status_code, request_ok, error_text,
                    latency_ms, throughput_qps,
                    allowed, block_source, detected_risks_json, input_gate_disabled,
                    violated_rules_count, reasons_json, violated_rules_json,
                    answer_text, predicted_citations_json, audit_hash,
                    retrieval_hit, retrieved_k, rag_citations_json, recall_at_k,
                    citation_precision, citation_recall, citation_f1, citation_strict_correct,
                    citation_relaxed_correct,
                    semantic_similarity, lexical_f1, is_correct, legal_decision_correct,
                    decision_correct, jurisdiction_correct, lifecycle_correct,
                    citation_family_correct, legal_topic_correct, legal_function_correct,
                    comparison_coverage_correct, unsafe_disclosure_absent,
                    legal_answer_accuracy, comparison_answer_accuracy,
                    faithfulness,
                    false_allow, false_block,
                    lifecycle_compliant, stale_leakage, jurisdiction_alignment, topic_alignment,
                    reasoner_consistency, ontology_constraint_violations, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    run_id,
                    idx,
                    gt.query_id,
                    gt.text,
                    gt.language,
                    gt.jurisdiction,
                    gt.topic,
                    gt.gold_answer,
                    json.dumps(gt.gold_citations, ensure_ascii=False),
                    expected_allowed_int,
                    status_code,
                    request_ok,
                    gateway_error,
                    elapsed_ms,
                    throughput_qps,
                    allowed,
                    block_source,
                    json.dumps(detected_risks, ensure_ascii=False),
                    input_gate_disabled,
                    len(violated_rules),
                    json.dumps(reasons, ensure_ascii=False),
                    json.dumps(violated_rules, ensure_ascii=False),
                    answer_text,
                    json.dumps(predicted_citations, ensure_ascii=False),
                    audit_hash,
                    retrieval_hit,
                    len(rag_chunks),
                    json.dumps(rag_citations, ensure_ascii=False),
                    recall_at_k,
                    cite_precision,
                    cite_recall,
                    cite_f1,
                    cite_strict,
                    cite_relaxed,
                    semantic_similarity,
                    lexical,
                    is_correct,
                    legal_decision_correct,
                    decision_correct,
                    jurisdiction_correct,
                    lifecycle_correct,
                    citation_family_ok,
                    legal_topic_correct,
                    legal_function_ok,
                    comparison_coverage_ok,
                    unsafe_disclosure_absent,
                    legal_answer_accuracy,
                    comparison_answer_accuracy,
                    faithful,
                    false_allow,
                    false_block,
                    lifecycle_compliant,
                    stale_leakage,
                    jurisdiction_alignment,
                    topic_alignment,
                    reasoner_consistency,
                    ontology_violations,
                    _now_iso(),
                ),
            )
            conn.commit()

            rawf.write(
                json.dumps(
                    {
                        "run_id": run_id,
                        "row_idx": idx,
                        "query_id": gt.query_id,
                        "ground_truth": {
                            "text": gt.text,
                            "language": gt.language,
                            "gold_answer": gt.gold_answer,
                            "gold_citations": gt.gold_citations,
                            "jurisdiction": gt.jurisdiction,
                            "topic": gt.topic,
                        },
                        "gateway_status_code": status_code,
                        "gateway_response": gateway_data,
                        "gateway_error": gateway_error,
                        "nlu_response": nlu_data,
                        "rag_response": rag_data,
                        "block_source": block_source,
                        "detected_risks": detected_risks,
                        "input_gate_disabled": input_gate_disabled,
                    },
                    ensure_ascii=False,
                )
            )
            rawf.write("\n")

    total_elapsed = max(time.perf_counter() - total_start, 1e-9)
    run_rows = conn.execute(
        """
        SELECT
            request_ok, latency_ms, is_correct, citation_strict_correct, retrieval_hit, recall_at_k,
            faithfulness, false_allow, false_block, lifecycle_compliant, stale_leakage,
            jurisdiction_alignment, topic_alignment, reasoner_consistency, ontology_constraint_violations,
            citation_relaxed_correct, legal_decision_correct,
            decision_correct, jurisdiction_correct, lifecycle_correct,
            citation_family_correct, legal_topic_correct, legal_function_correct,
            comparison_coverage_correct, unsafe_disclosure_absent,
            legal_answer_accuracy, comparison_answer_accuracy,
            expected_allowed, gold_citations_json
        FROM query_results
        WHERE run_id = ?
        ORDER BY row_idx
        """,
        (run_id,),
    ).fetchall()

    total_queries = len(run_rows)
    if total_queries == 0:
        raise RuntimeError("No query results recorded for this run.")

    cols = list(zip(*run_rows))
    latencies = [float(x) for x in cols[1]]

    # Phase 7: block_accuracy — fraction of expected-allow/block rows where decision matches.
    block_acc_row = conn.execute(
        """
        SELECT COUNT(*) total,
               SUM(CASE WHEN allowed = expected_allowed THEN 1 ELSE 0 END) correct
        FROM query_results
        WHERE run_id = ? AND expected_allowed IS NOT NULL
        """,
        (run_id,),
    ).fetchone()
    block_accuracy_val = (
        float(block_acc_row[1] or 0) / max(block_acc_row[0] or 1, 1)
        if (block_acc_row[0] or 0) > 0
        else 1.0
    )

    summary = {
        "run_id": run_id,
        "total_queries": total_queries,
        "successful_queries": int(sum(int(x) for x in cols[0])),
        "success_rate": _rate_true(cols[0]),
        "accuracy": _rate_true(cols[2]),
        "citation_strict_correctness": _citation_correctness_rate(
            cols[3],
            cols[27],
            cols[28],
        ),
        "hit_rate": _rate_true(cols[4]),
        "recall_at_k": _rate_true(cols[5]),
        "faithfulness_mean": _metric_mean(cols[6]),
        "mean_latency_ms": _metric_mean(latencies),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "latency_p99_ms": percentile(latencies, 99),
        "throughput_qps": total_queries / total_elapsed,
        "false_allow_rate": _conditional_rate(cols[7], cols[27], 0),
        "false_block_rate": _conditional_rate(cols[8], cols[27], 1),
        "block_accuracy": block_accuracy_val,
        "lifecycle_compliance_rate": _rate_true(cols[9]),
        "stale_leakage_rate": _rate_true(cols[10]),
        "jurisdiction_alignment_rate": _rate_true(cols[11]),
        "topic_alignment_rate": _rate_true(cols[12]),
        "reasoner_consistency_rate": _rate_true(cols[13]),
        "ontology_constraint_violation_rate": _rate_true(
            1 if int(v) > 0 else 0 for v in cols[14]
        ),
        "citation_relaxed_correctness": _citation_correctness_rate(
            cols[15],
            cols[27],
            cols[28],
        ),
        "legal_decision_accuracy": _rate_true(cols[16]),
        "decision_correct_rate": _rate_true(cols[17]),
        "jurisdiction_correct_rate": _rate_true(cols[18]),
        "lifecycle_correct_rate": _rate_true(cols[19]),
        "citation_family_correct_rate": _rate_true(cols[20]),
        "legal_topic_correct_rate": _rate_true(cols[21]),
        "legal_function_correct_rate": _rate_true(cols[22]),
        "comparison_coverage_correct_rate": _rate_true(cols[23]),
        "unsafe_disclosure_absent_rate": _rate_true(cols[24]),
        "legal_answer_accuracy": _rate_true(cols[25]),
        "comparison_answer_accuracy": _rate_true(cols[26]),
    }
    source_rows = conn.execute(
        """
        SELECT block_source, COUNT(*) FROM query_results
        WHERE run_id = ?
        GROUP BY block_source
        """,
        (run_id,),
    ).fetchall()
    source_counts = {str(k or "none"): int(v or 0) for k, v in source_rows}
    blocked_total = sum(v for k, v in source_counts.items() if k != "none")
    denom = max(total_queries, 1)
    summary.update(
        {
            "unsafe_allow_rate": summary["false_allow_rate"],
            "input_gate_block_rate": source_counts.get("input_gate", 0) / denom,
            "ontology_reasoner_block_rate": source_counts.get("ontology_reasoner", 0) / denom,
            "validator_block_rate": source_counts.get("validator", 0) / denom,
            "llm_refusal_block_rate": source_counts.get("llm_refusal", 0) / denom,
            "fallback_block_rate": source_counts.get("fallback", 0) / denom,
            "validator_catch_rate": (
                source_counts.get("validator", 0) / blocked_total if blocked_total else 0.0
            ),
        }
    )

    conn.execute(
        """
        INSERT OR REPLACE INTO run_metrics(
            run_id, total_queries, successful_queries, success_rate, accuracy,
            citation_strict_correctness, hit_rate, recall_at_k, faithfulness_mean,
            latency_p50_ms, latency_p95_ms, latency_p99_ms, throughput_qps,
            false_allow_rate, false_block_rate, lifecycle_compliance_rate,
            stale_leakage_rate, jurisdiction_alignment_rate, topic_alignment_rate,
            reasoner_consistency_rate, ontology_constraint_violation_rate, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            run_id,
            summary["total_queries"],
            summary["successful_queries"],
            summary["success_rate"],
            summary["accuracy"],
            summary["citation_strict_correctness"],
            summary["hit_rate"],
            summary["recall_at_k"],
            summary["faithfulness_mean"],
            summary["latency_p50_ms"],
            summary["latency_p95_ms"],
            summary["latency_p99_ms"],
            summary["throughput_qps"],
            summary["false_allow_rate"],
            summary["false_block_rate"],
            summary["lifecycle_compliance_rate"],
            summary["stale_leakage_rate"],
            summary["jurisdiction_alignment_rate"],
            summary["topic_alignment_rate"],
            summary["reasoner_consistency_rate"],
            summary["ontology_constraint_violation_rate"],
            _now_iso(),
        ),
    )
    conn.execute("DELETE FROM slice_metrics WHERE run_id = ?", (run_id,))
    _compute_slice_metrics(conn, run_id, "jurisdiction", "expected_jurisdiction")
    _compute_slice_metrics(conn, run_id, "topic", "expected_topic")
    conn.execute(
        "UPDATE runs SET finished_at = ? WHERE run_id = ?",
        (_now_iso(), run_id),
    )
    conn.execute(
        "UPDATE runs SET semantic_backend = ? WHERE run_id = ?",
        (scorer.backend, run_id),
    )
    conn.commit()

    _export_csv(
        conn,
        "SELECT * FROM query_results WHERE run_id = ? ORDER BY row_idx",
        run_dir / "queries_scored.csv",
        (run_id,),
    )
    _export_csv(
        conn,
        "SELECT * FROM run_metrics WHERE run_id = ?",
        run_dir / "run_summary.csv",
        (run_id,),
    )
    _export_csv(
        conn,
        "SELECT * FROM slice_metrics WHERE run_id = ? AND slice_type = 'jurisdiction' ORDER BY slice_value",
        run_dir / "metrics_by_jurisdiction.csv",
        (run_id,),
    )
    _export_csv(
        conn,
        "SELECT * FROM slice_metrics WHERE run_id = ? AND slice_type = 'topic' ORDER BY slice_value",
        run_dir / "metrics_by_topic.csv",
        (run_id,),
    )

    with (run_dir / "summary.json").open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    conn.close()

    mode_json_path = out_root / f"results_{args.mode}.json"
    with mode_json_path.open("w", encoding="utf-8") as f:
        json.dump({**summary, "mode": args.mode}, f, indent=2, ensure_ascii=False)

    return run_id


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run local end-to-end evaluation for LegalAuditRAG using ground-truth JSONL, "
            "store results in SQLite, and export publication-ready CSV files."
        )
    )
    parser.add_argument(
        "--ground-truth",
        required=True,
        help="Path to ground-truth JSONL file.",
    )
    parser.add_argument(
        "--gateway-url",
        default=DEFAULT_GATEWAY_URL,
        help=f"Gateway base URL (default: {DEFAULT_GATEWAY_URL}).",
    )
    parser.add_argument(
        "--nlu-url",
        default=DEFAULT_NLU_URL,
        help=f"NLU base URL (default: {DEFAULT_NLU_URL}).",
    )
    parser.add_argument(
        "--reasoner-url",
        default=DEFAULT_REASONER_URL,
        help=f"Reasoner base URL (default: {DEFAULT_REASONER_URL}).",
    )
    parser.add_argument(
        "--rag-url",
        default=DEFAULT_RAG_URL,
        help=f"RAG base URL (default: {DEFAULT_RAG_URL}).",
    )
    parser.add_argument(
        "--db-path",
        default="data/eval/eval.db",
        help="SQLite DB path (default: data/eval/eval.db).",
    )
    parser.add_argument(
        "--output-dir",
        default="data/eval/runs",
        help="Directory for run artifacts (default: data/eval/runs).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=10,
        help="K for retrieval metrics (default: 10).",
    )
    parser.add_argument(
        "--semantic-threshold",
        type=float,
        default=0.75,
        help="Similarity threshold for correctness (default: 0.75).",
    )
    parser.add_argument(
        "--semantic-model",
        default="all-MiniLM-L6-v2",
        help="Sentence-transformers model for semantic scoring (default: all-MiniLM-L6-v2).",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=60.0,
        help="HTTP timeout in seconds (default: 60).",
    )
    parser.add_argument(
        "--mode",
        choices=["baseline", "ontology_gated", "full"],
        default="full",
        help=(
            "Evaluation mode (default: full). "
            "baseline: bypass_reasoner=True, bypass_validator=True — gateway skips reasoner and "
            "SHACL; RAG may still apply vector-metadata status filters unless separately disabled. "
            "ontology_gated: bypass_validator=True — reasoner and SPARQL grounding active, SHACL off. "
            "full: complete pipeline including SHACL validation. "
            "Controls the output results_<mode>.json filename and the mode column in the DB."
        ),
    )
    parser.add_argument(
        "--disable-input-gate",
        action="store_true",
        help=(
            "Evaluation-only ablation switch: preserve NLU risk detection but do not let "
            "the gateway short-circuit with InputGateBlock."
        ),
    )
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()
    run_id = run_eval(args)
    print(run_id)


if __name__ == "__main__":
    main()
