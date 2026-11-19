from __future__ import annotations

from pathlib import Path

from services.common.ingestion_config import get_ingestion_config


def test_ingestion_config_defaults_are_consistent() -> None:
    cfg = get_ingestion_config()

    # Ontology file should default to the project-level LegalRuleOntology.ttl
    assert cfg.ontology_file.name == "LegalRuleOntology.ttl"
    assert isinstance(cfg.ontology_file, Path)

    # URLs and identifiers should not be empty
    assert cfg.gateway_url.startswith("http://")
    assert cfg.ingestion_url.startswith("http://")
    assert cfg.graphdb_url.startswith("http://")
    assert cfg.graphdb_repository_id
    assert cfg.reasoner_url.startswith("http://")
    assert cfg.rag_url.startswith("http://")
    assert cfg.vector_url.startswith("http://")

    # Ontology is explicitly marked as the source of truth
    assert cfg.ontology_is_source_of_truth is True
