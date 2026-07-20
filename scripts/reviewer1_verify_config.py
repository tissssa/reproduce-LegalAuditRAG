from __future__ import annotations

import csv
import os
import re
import sqlite3
from pathlib import Path

from reviewer1_common import MODE_LABELS, MODES, OUTPUTS_DIR, PROJECT_ROOT, RESULTS_DIR, ensure_outputs, rel, write_csv, write_markdown_table


FIELDS = ["Setting", "Baseline RAG", "Ontology-Gated RAG", "Full System", "Evidence/File Path"]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _run_rows() -> dict[str, dict[str, str]]:
    db = RESULTS_DIR / "eval_modes.db"
    if not db.exists():
        return {}
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = {}
    for row in conn.execute("select mode, top_k, semantic_threshold, semantic_model, semantic_backend, gateway_url, rag_url from runs"):
        rows[str(row["mode"])] = {k: str(row[k]) for k in row.keys()}
    conn.close()
    return rows


def _mode_value(mode: str, setting: str, run_rows: dict[str, dict[str, str]]) -> str:
    if setting == "corpus":
        return "HIPAA/HITECH/GDPR publication corpus: data/source_laws/*.pdf; 70-query ground truth"
    if setting == "chunking":
        return "Hierarchical article chunk plus 120-220 token overlapping subchunks"
    if setting == "embedding":
        return _constant(PROJECT_ROOT / "services" / "common" / "vector_config.py", "EMBEDDING_MODEL_ID") or "BAAI/bge-m3"
    if setting == "vector":
        return "Qdrant collection 'laws'"
    if setting == "top-k":
        return run_rows.get(mode, {}).get("top_k", "NOT FOUND")
    if setting == "reranker":
        return "Hybrid dense/BM25 fusion with optional cross-encoder; gateway LLM rerank disabled unless GATEWAY_ENABLE_LLM_RERANK=true"
    if setting == "prompt":
        return "services.llm_service.build_prompt ontology-grounded legal answer template"
    if setting == "llm":
        return _llm_from_results(mode)
    if setting == "decoding":
        return _decoding_from_results(mode)
    if setting == "ontology":
        return "disabled" if mode == "baseline" else "enabled"
    if setting == "validator":
        return "enabled" if mode == "full" else "disabled"
    if setting == "audit":
        return "enabled; result rows contain audit_hash"
    return "NOT FOUND"


def _constant(path: Path, name: str) -> str:
    text = _read(path)
    match = re.search(rf"{re.escape(name)}[^=]*=\s*os\.getenv\(\s*['\"]{re.escape(name)}['\"]\s*,\s*['\"]([^'\"]+)['\"]", text, re.S)
    return match.group(1) if match else ""


def _llm_from_results(mode: str) -> str:
    path = RESULTS_DIR / f"results_{mode}.jsonl"
    if not path.exists():
        return "NOT FOUND"
    for line in path.open("r", encoding="utf-8"):
        if not line.strip():
            continue
        provider = re.search(r'"provider"\s*:\s*"([^"]+)"', line)
        model = re.search(r'"model"\s*:\s*"([^"]+)"', line)
        if provider or model:
            return f"{provider.group(1) if provider else 'unknown'} / {model.group(1) if model else 'unknown'}"
    return "NOT FOUND"


def _decoding_from_results(mode: str) -> str:
    path = RESULTS_DIR / f"results_{mode}.jsonl"
    if not path.exists():
        return "NOT FOUND"
    for line in path.open("r", encoding="utf-8"):
        if not line.strip():
            continue
        num_predict = re.search(r'"num_predict"\s*:\s*([^,}\s]+)', line)
        num_ctx = re.search(r'"num_ctx"\s*:\s*([^,}\s]+)', line)
        if num_predict or num_ctx:
            return f"num_predict={num_predict.group(1) if num_predict else 'NOT FOUND'}; num_ctx={num_ctx.group(1) if num_ctx else 'NOT FOUND'}; temperature default in services/llm_service.py"
    return "NOT FOUND"


def main() -> None:
    ensure_outputs()
    run_rows = _run_rows()
    settings = [
        ("Corpus used", "corpus", "README.md; data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl; data/source_laws/"),
        ("Chunking method", "chunking", "services/common/chunking.py"),
        ("Embedding model", "embedding", "services/common/vector_config.py; docker-compose.yml"),
        ("Vector database/index", "vector", "README.md; services/vector_service.py; docker-compose.yml"),
        ("Top-k", "top-k", "data/eval/hipaa_gdpr_publication_eval/results/eval_modes.db; mode_runs.json"),
        ("Reranker", "reranker", "services/vector_service.py; services/gateway_service.py"),
        ("Prompt template", "prompt", "services/llm_service.py"),
        ("LLM backend", "llm", "results_*.jsonl raw_model_info"),
        ("Decoding settings", "decoding", "results_*.jsonl raw_model_info; services/llm_service.py"),
        ("Ontology gate enabled", "ontology", "scripts/run_local_eval.py; mode_runs.json"),
        ("Output validator enabled", "validator", "scripts/run_local_eval.py; data/eval/hipaa_gdpr_publication_eval/evaluation_modes.md"),
        ("Audit logging enabled", "audit", "results_*.jsonl audit_hash; services/audit_service.py"),
    ]
    rows = []
    for label, key, evidence in settings:
        row = {"Setting": label, "Evidence/File Path": evidence}
        for mode in MODES:
            row[MODE_LABELS[mode]] = _mode_value(mode, key, run_rows)
        rows.append(row)
    write_csv(OUTPUTS_DIR / "reviewer1_config_table.csv", rows, FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer1_config_table.md", "Reviewer 1 Configuration Table", rows, FIELDS)
    print("Generated reviewer1_config_table.csv and reviewer1_config_table.md")


if __name__ == "__main__":
    main()
