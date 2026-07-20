from __future__ import annotations

import json
import platform
import re
from pathlib import Path

from reviewer1_common import OUTPUTS_DIR, PROJECT_ROOT, RESULTS_DIR, ensure_outputs, write_csv, write_markdown_table


FIELDS = ["Item", "Value", "Evidence/File Path", "Notes"]


def read(path: str) -> str:
    p = PROJECT_ROOT / path
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def raw_model() -> tuple[str, str]:
    path = RESULTS_DIR / "results_full.jsonl"
    if not path.exists():
        return "NOT FOUND", "results_full.jsonl missing"
    text = path.read_text(encoding="utf-8", errors="replace")
    provider = re.search(r'"provider"\s*:\s*"([^"]+)"', text)
    model = re.search(r'"model"\s*:\s*"([^"]+)"', text)
    return f"{provider.group(1) if provider else 'NOT FOUND'} / {model.group(1) if model else 'NOT FOUND'}", "results_full.jsonl raw_model_info"


def raw_setting(name: str) -> str:
    text = (RESULTS_DIR / "results_full.jsonl").read_text(encoding="utf-8", errors="replace")
    match = re.search(rf'"{re.escape(name)}"\s*:\s*([^,}}\s]+)', text)
    return match.group(1).strip('"') if match else "NOT FOUND"


def ollama_quantization(model: str = "llama3.1:8b") -> tuple[str, str, str]:
    family, tag = model.split(":", 1)
    manifest_path = Path.home() / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library" / family / tag
    evidence = f"~/.ollama/models/manifests/registry.ollama.ai/library/{family}/{tag}"
    if not manifest_path.exists():
        return "NOT FOUND", evidence, "Local Ollama manifest was not found."

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    config_digest = str((manifest.get("config") or {}).get("digest") or "")
    model_layer = next(
        (
            layer
            for layer in manifest.get("layers", [])
            if layer.get("mediaType") == "application/vnd.ollama.image.model"
        ),
        {},
    )
    blob_name = config_digest.replace(":", "-", 1)
    config_path = Path.home() / ".ollama" / "models" / "blobs" / blob_name
    if not config_digest or not config_path.exists():
        return "NOT FOUND", evidence, "Manifest found, but its config blob was unavailable."

    config = json.loads(config_path.read_text(encoding="utf-8"))
    quantization = str(config.get("file_type") or "NOT FOUND")
    model_digest = str(model_layer.get("digest") or "NOT FOUND")
    notes = (
        f"Local manifest config {config_digest}; model layer {model_digest}. "
        "Publication logs identify the same model tag but do not embed these digests."
    )
    return quantization, f"{evidence}; config blob {config_digest}", notes


def main() -> None:
    ensure_outputs()
    compose = read("docker-compose.yml")
    requirements = read("requirements.txt")
    llm, llm_evidence = raw_model()
    quantization, quantization_evidence, quantization_notes = ollama_quantization()
    rows = [
        {"Item": "LLM family/backend model", "Value": llm, "Evidence/File Path": llm_evidence, "Notes": "Publication logs record actual runtime raw_model_info."},
        {"Item": "LLM parameter size", "Value": "8B inferred from llama3.1:8b", "Evidence/File Path": "results_full.jsonl raw_model_info", "Notes": "Inference from model tag; add exact model card citation manually if required."},
        {"Item": "Quantization scheme", "Value": quantization, "Evidence/File Path": quantization_evidence, "Notes": quantization_notes},
        {"Item": "Runtime backend", "Value": "Ollama", "Evidence/File Path": "results_full.jsonl; docker-compose.yml", "Notes": "LLM_PROVIDER defaults to ollama and result rows confirm provider."},
        {"Item": "Embedding model", "Value": "BAAI/bge-m3", "Evidence/File Path": "services/common/vector_config.py; docker-compose.yml", "Notes": "VECTOR service config."},
        {"Item": "Reranker model", "Value": "BAAI/bge-reranker-v2-m3; cross-encoder disabled in docker-compose", "Evidence/File Path": "docker-compose.yml; services/vector_service.py", "Notes": "Hybrid retrieval remains active."},
        {"Item": "Vector database", "Value": "Qdrant v1.12.3, collection laws", "Evidence/File Path": "docker-compose.yml", "Notes": "Qdrant-backed vector store."},
        {"Item": "Triplestore", "Value": "Ontotext GraphDB 10.8.0, repository legal-auditor", "Evidence/File Path": "docker-compose.yml", "Notes": "Reasoner service queries GraphDB."},
        {"Item": "Reasoning libraries", "Value": "GraphDB/SPARQL plus owlready2 and rdflib dependencies", "Evidence/File Path": "requirements.txt; services/reasoner_service.py", "Notes": "Prototype combines triplestore reasoning/status resolution and Python RDF tooling."},
        {"Item": "SHACL library", "Value": "pyshacl>=0.25", "Evidence/File Path": "requirements.txt; services/validator_service.py", "Notes": "Validator imports pyshacl.validate."},
        {"Item": "Python version used for reviewer scripts", "Value": platform.python_version(), "Evidence/File Path": "local execution environment", "Notes": "Runtime for metrics scripts, not necessarily Docker image Python."},
        {"Item": "Hardware", "Value": "NOT FOUND", "Evidence/File Path": "Add CPU/GPU/RAM to manuscript or run log", "Notes": "No hardware manifest found in logs."},
        {"Item": "Decoding settings", "Value": f"num_predict={raw_setting('num_predict')}; num_ctx={raw_setting('num_ctx')}; temperature default 0.1", "Evidence/File Path": "results_full.jsonl; services/llm_service.py", "Notes": "Temperature is code/env default; result rows do not repeat it."},
        {"Item": "Top-k", "Value": "10", "Evidence/File Path": "mode_runs.json; eval_modes.db", "Notes": "Evaluation command top-k."},
        {"Item": "Chunk size/chunking strategy", "Value": "Article-level chunk plus 120-220 token paragraph subchunks with 30-token overlap", "Evidence/File Path": "services/common/chunking.py", "Notes": "Hierarchical chunking supports parent/child recall reporting."},
        {"Item": "Dependency file", "Value": "requirements.txt", "Evidence/File Path": "requirements.txt", "Notes": "Python dependencies available for reproducibility."},
    ]
    write_csv(OUTPUTS_DIR / "reviewer2_reproducibility_table.csv", rows, FIELDS)
    write_markdown_table(OUTPUTS_DIR / "reviewer2_reproducibility_table.md", "Reviewer 2 Reproducibility Table", rows, FIELDS)
    print("Generated reproducibility table")


if __name__ == "__main__":
    main()
