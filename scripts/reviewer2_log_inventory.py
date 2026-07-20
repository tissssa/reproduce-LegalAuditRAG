from __future__ import annotations

from pathlib import Path

from reviewer1_common import EVAL_DIR, OUTPUTS_DIR, PROJECT_ROOT, RESULTS_DIR, ensure_outputs, rel


FIELDS = [
    "Path",
    "Contents",
    "Fields available",
    "Supports statistical testing",
    "Supports hierarchical recall",
    "Supports false-block analysis",
    "Supports reproducibility reporting",
]


def row(path: Path, contents: str, fields: str, stats: str, recall: str, false_block: str, repro: str) -> dict[str, str]:
    return {
        "Path": rel(path),
        "Contents": contents,
        "Fields available": fields,
        "Supports statistical testing": stats,
        "Supports hierarchical recall": recall,
        "Supports false-block analysis": false_block,
        "Supports reproducibility reporting": repro,
    }


def main() -> None:
    ensure_outputs()
    rows = [
        row(EVAL_DIR / "ground_truth.jsonl", "Gold-label benchmark file.", "query_id, query text, scenario_group, expected_allowed, expected jurisdictions, gold/acceptable citations, topic, expected decision keywords.", "Yes: denominators, categories, expected allow/block.", "Yes: gold citation parents and category metadata.", "Yes: expected jurisdictions/citations for blocked cases.", "Yes: benchmark definition."),
        row(EVAL_DIR / "batch_queries.jsonl", "Benchmark query list.", "query_id and query text.", "Partial: query traceability only.", "No: lacks gold citations.", "Partial: query text only.", "Yes: input file traceability."),
        row(EVAL_DIR / "evaluation_modes.md", "Ablation mode definitions.", "Mode names, reasoner/validator status, input-gate note.", "No.", "No.", "Partial: explains intended block attribution.", "Yes: mode semantics."),
        row(RESULTS_DIR / "queries_scored_baseline.csv", "Baseline query-level scored results.", "accuracy, legal_decision_correct, citation correctness, jurisdiction/lifecycle flags, false_allow, false_block, recall_at_k, latency, block_source.", "Yes: primary query-level binary outcomes.", "Partial: strict recall column only; use raw JSONL for hierarchy.", "Yes: baseline allow/block outcomes.", "Yes: run outputs."),
        row(RESULTS_DIR / "queries_scored_ontology_gated.csv", "Ontology-gated query-level scored results.", "Same query-level scored fields as baseline.", "Yes.", "Partial.", "Yes.", "Yes."),
        row(RESULTS_DIR / "queries_scored_full.csv", "Full-system query-level scored results.", "Same query-level scored fields plus validator block attribution.", "Yes.", "Partial.", "Yes: identifies false blocks and violated rules.", "Yes."),
        row(RESULTS_DIR / "results_baseline.jsonl", "Baseline raw per-query outputs and retrieval logs.", "gateway_response, answer text, citations, NLU, retrieved chunks, lifecycle metadata, audit_hash.", "Partial: raw outcome verification.", "Yes: retrieved chunk IRIs, law IRIs, article IDs, metadata.", "Yes: final citations and retrieved evidence.", "Yes: model raw_model_info."),
        row(RESULTS_DIR / "results_ontology_gated.jsonl", "Ontology-gated raw per-query outputs and retrieval logs.", "Same raw fields as baseline.", "Partial.", "Yes.", "Yes.", "Yes."),
        row(RESULTS_DIR / "results_full.jsonl", "Full-system raw per-query outputs and retrieval logs.", "Same raw fields plus validator decisions in gateway_response.", "Partial.", "Yes.", "Yes: answer text, extracted citations, rules, reasons.", "Yes: model raw_model_info."),
        row(RESULTS_DIR / "mode_runs.json", "Run commands and copied artifact manifest.", "run_id, mode, command, top-k, semantic threshold, URLs, copied files.", "No.", "No.", "Partial: mode traceability.", "Yes: reproducibility command."),
        row(RESULTS_DIR / "eval_modes.db", "Evaluation SQLite database.", "runs, query_results, run_metrics, slice_metrics.", "Yes: query-level paired data and run config.", "Partial: scored recall only.", "Yes: query_results block outcomes.", "Yes: top-k, semantic scorer, URLs."),
        row(PROJECT_ROOT / "data" / "audit" / "audit.db", "Audit ledger SQLite database.", "hash, created_at, entry_json with validation, retrieved chunks, stage_timings_ms for matched hashes.", "Partial: timing support.", "Yes: retrieved evidence may be present in audit entries.", "Yes: validation trace and hashes.", "Yes: audit schema and provenance mapping."),
        row(PROJECT_ROOT / "services" / "llm_service.py", "LLM prompt/runtime code.", "provider defaults, model defaults, decoding defaults, prompt builder.", "No.", "No.", "No.", "Yes: model/runtime details."),
        row(PROJECT_ROOT / "services" / "vector_service.py", "Vector retrieval and reranking code.", "embedding backend, Qdrant backend, reranker model, hybrid retrieval settings.", "No.", "Yes: retrieval architecture.", "Partial: citation support extraction context.", "Yes."),
        row(PROJECT_ROOT / "services" / "common" / "chunking.py", "Chunking code.", "article chunk and token window strategy.", "No.", "Yes: hierarchy motivation.", "No.", "Yes: chunk size/overlap."),
        row(PROJECT_ROOT / "services" / "validator_service.py", "SHACL/policy validator code.", "data graph construction, citation extraction incompleteness policy, pyshacl usage.", "No.", "No.", "Yes: validator rules.", "Yes: SHACL implementation."),
        row(PROJECT_ROOT / "shapes" / "validator_shapes.ttl", "SHACL shapes.", "validator constraints.", "No.", "No.", "Yes: validation rules.", "Yes."),
        row(PROJECT_ROOT / "LegalRuleOntology.ttl", "Ontology graph.", "law resources, lifecycle/status facts, articles/provisions.", "No.", "Yes: parent resources and status metadata.", "Partial.", "Yes: ontology artifact."),
        row(PROJECT_ROOT / "docker-compose.yml", "Runtime deployment configuration.", "GraphDB, Qdrant, service images/env vars, model/env defaults.", "No.", "No.", "No.", "Yes: infrastructure config."),
        row(PROJECT_ROOT / "requirements.txt", "Python dependencies.", "fastapi, owlready2, rdflib, pyshacl, qdrant-client, matplotlib, etc.", "No.", "No.", "No.", "Yes: dependency reporting."),
    ]
    lines = ["# Reviewer 2 Log Inventory", ""]
    lines.append("| " + " | ".join(FIELDS) + " |")
    lines.append("| " + " | ".join("---" for _ in FIELDS) + " |")
    for item in rows:
        lines.append("| " + " | ".join(str(item[field]).replace("|", "\\|") for field in FIELDS) + " |")
    lines.append("")
    (OUTPUTS_DIR / "reviewer2_log_inventory.md").write_text("\n".join(lines), encoding="utf-8")
    print("Generated reviewer2_log_inventory.md")


if __name__ == "__main__":
    main()
