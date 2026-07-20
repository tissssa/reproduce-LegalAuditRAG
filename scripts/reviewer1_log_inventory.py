from __future__ import annotations

from pathlib import Path

from reviewer1_common import EVAL_DIR, OUTPUTS_DIR, PROJECT_ROOT, RESULTS_DIR, ensure_outputs, rel


def file_status(path: Path, contains: str, supports: str, complete: str) -> dict[str, str]:
    return {
        "Path": rel(path),
        "What it contains": contains,
        "Reviewer 1 support": supports,
        "Completeness / missing fields": complete,
    }


def main() -> None:
    ensure_outputs()
    rows: list[dict[str, str]] = []
    candidates = [
        file_status(
            EVAL_DIR / "ground_truth.jsonl",
            "70 benchmark queries with gold answers, citations, expected allow/block labels, jurisdictions, topics, scenario_group categories, and refusal expectations.",
            "Supports category splits, answerable vs blocked grouping, correctness denominators, and reviewer-facing benchmark description.",
            "Complete for labels and categories; does not contain system outputs or timing.",
        ),
        file_status(
            EVAL_DIR / "batch_queries.jsonl",
            "Batch query text used for publication evaluation.",
            "Supports benchmark query traceability.",
            "Complete for query text; not a gold-label source.",
        ),
        file_status(
            EVAL_DIR / "evaluation_modes.md",
            "Mode definitions for baseline, ontology-gated, and full-system ablations.",
            "Supports baseline/configuration clarification.",
            "Complete for mode semantics; runtime parameters are in mode_runs.json and eval database.",
        ),
        file_status(
            RESULTS_DIR / "mode_runs.json",
            "Run IDs, commands, service URLs, top-k, semantic threshold, mode flags, copied artifact paths.",
            "Supports reproducibility and baseline configuration.",
            "Complete for evaluator command flags; does not include environment-secret values.",
        ),
        file_status(
            RESULTS_DIR / "eval_modes.db",
            "SQLite tables for runs, per-query results, run metrics, and slice metrics.",
            "Supports configuration, per-query scoring, and aggregate metric verification.",
            "Complete for total latency and scored metrics; no persisted per-stage timing columns.",
        ),
        file_status(
            PROJECT_ROOT / "data" / "audit" / "audit.db",
            "SQLite audit ledger with hashed entry_json payloads, including publication-run hashes and stage_timings_ms for matched entries.",
            "Supports auditability, validation traceability, retrieved chunks in audit entries, and per-stage latency for nlu/reasoner/sparql/rag/llm/validator stages.",
            "Complete for matched publication audit hashes; audit logging latency and reranking latency are not separately persisted in stage_timings_ms.",
        ),
        file_status(
            RESULTS_DIR / "results_baseline.jsonl",
            "Baseline per-query raw output: gateway response, NLU result, retrieved RAG chunks with legal metadata, block source, audit hash.",
            "Supports baseline outputs, retrieval-level stale-law exposure, validation decisions, audit trace hashes.",
            "Complete for final outputs and retrieval chunks; per-stage latency and repair markers are not logged.",
        ),
        file_status(
            RESULTS_DIR / "results_ontology_gated.jsonl",
            "Ontology-gated per-query raw output with retrieved chunks, lifecycle metadata, ontology block source, and audit hash.",
            "Supports ontology-gated outputs, retrieval-level stale-law exposure, blocking, and auditability.",
            "Complete for outputs and retrieval chunks; per-stage latency and repair markers are not logged.",
        ),
        file_status(
            RESULTS_DIR / "results_full.jsonl",
            "Full-system per-query raw output with retrieved chunks, validator block source, final answer, citations, and audit hash.",
            "Supports validation decisions, retrieval exposure, final answer leakage, blocking/refusal counts, auditability.",
            "Complete for outputs and retrieval chunks; per-stage latency and explicit repair markers are not logged.",
        ),
        file_status(
            RESULTS_DIR / "queries_scored_baseline.csv",
            "Baseline per-query scored metrics including latency_ms, allowed, block_source, citation, jurisdiction, lifecycle, false_allow, false_block.",
            "Supports coverage, answer-vs-blocking, confusion-style reporting, and total latency.",
            "Complete for scored metrics; no pre/post retrieval timing breakdown.",
        ),
        file_status(
            RESULTS_DIR / "queries_scored_ontology_gated.csv",
            "Ontology-gated per-query scored metrics.",
            "Supports coverage, answer-vs-blocking, confusion-style reporting, and total latency.",
            "Complete for scored metrics; no pre/post retrieval timing breakdown.",
        ),
        file_status(
            RESULTS_DIR / "queries_scored_full.csv",
            "Full-system per-query scored metrics.",
            "Supports coverage, answer-vs-blocking, confusion-style reporting, and total latency.",
            "Complete for scored metrics; no pre/post retrieval timing breakdown or explicit repair count.",
        ),
        file_status(
            RESULTS_DIR / "metrics_by_group.csv",
            "Aggregate metrics by scenario_group and mode.",
            "Supports category-by-category summary checks.",
            "Complete for aggregate rates; use per-query CSV for confusion counts.",
        ),
        file_status(
            RESULTS_DIR / "final_metrics.json",
            "Aggregate metrics for all three modes.",
            "Supports headline result and latency verification.",
            "Complete for final aggregate metrics; no category counts.",
        ),
        file_status(
            PROJECT_ROOT / "LegalRuleOntology.ttl",
            "OWL/RDF legal ontology and lifecycle assertions.",
            "Supports OWL/SWRL/procedural coordination discussion and active/superseded law evidence.",
            "Complete ontology file; not a run log.",
        ),
        file_status(
            PROJECT_ROOT / "shapes" / "validator_shapes.ttl",
            "SHACL validation shapes.",
            "Supports output-validation explanation.",
            "Complete shape file; runtime validation decisions are in result JSONL/CSV.",
        ),
        file_status(
            PROJECT_ROOT / "services" / "llm_service.py",
            "Prompt construction, LLM provider options, rerank prompt, output parsing.",
            "Supports prompt template and decoding configuration.",
            "Complete code source; actual run model is confirmed by raw_model_info in result rows.",
        ),
        file_status(
            PROJECT_ROOT / "services" / "gateway_service.py",
            "Lifecycle orchestration, reasoner/validator bypass flags, SPARQL grounding, audit call, optional stage metrics.",
            "Supports architecture clarification and why blocked queries can be faster.",
            "Complete code source; stage metrics are available through audit.db for matched publication hashes.",
        ),
        file_status(
            PROJECT_ROOT / "services" / "common" / "chunking.py",
            "Hierarchical article and token-window chunking implementation.",
            "Supports chunking-method configuration.",
            "Complete code source.",
        ),
        file_status(
            PROJECT_ROOT / "services" / "common" / "vector_config.py",
            "Vector collection, embedding model, embedding version constants.",
            "Supports embedding/vector configuration.",
            "Complete code source.",
        ),
    ]
    rows.extend(candidates)

    path = OUTPUTS_DIR / "reviewer1_log_inventory.md"
    lines = ["# Reviewer 1 Log Inventory", ""]
    lines.append("| Path | What it contains | Reviewer 1 support | Completeness / missing fields |")
    lines.append("| --- | --- | --- | --- |")
    for row in rows:
        lines.append(
            "| "
            + " | ".join(row[col].replace("|", "\\|") for col in rows[0].keys())
            + " |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    print(path.as_posix())


if __name__ == "__main__":
    main()
