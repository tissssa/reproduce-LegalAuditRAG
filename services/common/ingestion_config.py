from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class IngestionConfig:
    """
    High-level configuration describing the ingestion flow.

    This encodes the canonical path for new legal knowledge:
    Web GUI → Gateway → Ingestion Service → Ontology file → GraphDB → Reasoner.
    """

    ontology_file: Path
    gateway_url: str
    ingestion_url: str
    graphdb_url: str
    graphdb_repository_id: str
    reasoner_url: str
    rag_url: str
    vector_url: str
    llm_url: str

    @property
    def ontology_is_source_of_truth(self) -> bool:
        return True

    def as_dict(self) -> Dict[str, str]:
        data = asdict(self)
        data["ontology_file"] = str(self.ontology_file)
        data["ontology_is_source_of_truth"] = str(self.ontology_is_source_of_truth)
        return data


def get_ingestion_config() -> IngestionConfig:
    ontology_env = os.getenv("ONTOLOGY_FILE")
    ontology_path = (
        Path(ontology_env) if ontology_env else PROJECT_ROOT / "LegalRuleOntology.ttl"
    )

    gateway_url = os.getenv("GATEWAY_URL", "http://localhost:8000")
    ingestion_url = os.getenv("INGESTION_URL", "http://localhost:8007")
    graphdb_url = os.getenv("GRAPHDB_URL", "http://localhost:7200")
    graphdb_repository_id = os.getenv("GRAPHDB_REPOSITORY_ID", "legal-auditor")
    reasoner_url = os.getenv("REASONER_URL", "http://localhost:8001")
    rag_url = os.getenv("RAG_URL", "http://localhost:8003")
    vector_url = os.getenv("VECTOR_URL", "http://localhost:8008")
    llm_url = os.getenv("LLM_URL", "http://localhost:8004")

    return IngestionConfig(
        ontology_file=ontology_path,
        gateway_url=gateway_url,
        ingestion_url=ingestion_url,
        graphdb_url=graphdb_url,
        graphdb_repository_id=graphdb_repository_id,
        reasoner_url=reasoner_url,
        rag_url=rag_url,
        vector_url=vector_url,
        llm_url=llm_url,
    )


__all__ = ["IngestionConfig", "get_ingestion_config"]
