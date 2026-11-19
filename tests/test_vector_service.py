from __future__ import annotations

import importlib
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from services.common.vector_config import EMBEDDING_MODEL_ID, EMBEDDING_VERSION

pytestmark = pytest.mark.qdrant


def _build_vector_client(monkeypatch):
    collection = f"laws_test_{uuid.uuid4().hex}"
    monkeypatch.setenv("VECTOR_BACKEND", "qdrant")
    monkeypatch.setenv("QDRANT_URL", os.getenv("QDRANT_URL", "http://localhost:6333"))
    monkeypatch.setenv("QDRANT_COLLECTION", collection)
    monkeypatch.setenv("VECTOR_COLLECTION_NAME", collection)
    monkeypatch.setenv("EMBED_BACKEND", "deterministic")
    monkeypatch.setenv("VECTOR_CROSS_ENCODER_ENABLED", "false")

    from services.common import vector_config
    from services import vector_service

    importlib.reload(vector_config)
    importlib.reload(vector_service)
    client = TestClient(vector_service.app)
    return client, vector_service, collection


def test_health_endpoint_exposes_config(monkeypatch, qdrant_running) -> None:
    client, _, collection = _build_vector_client(monkeypatch)

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "ok"
    assert data["collection"] == collection
    assert data["embedding_model"] == EMBEDDING_MODEL_ID
    assert data["embedding_version"] == EMBEDDING_VERSION


def test_upsert_and_search_roundtrip(monkeypatch, qdrant_running) -> None:
    client, _, collection = _build_vector_client(monkeypatch)

    # Upsert two chunks with different jurisdictions and topics.
    upsert_payloads = [
        {
            "id": "chunk1",
            "text": "Data privacy obligations in KSA.",
            "payload": {
                "law_iri": "http://example.org/legalauditor#Law_KSA_PDPL_2023",
                "article_number": "1",
                "jurisdiction": "KSA",
                "topic": "DataPrivacy",
                "status": "Active",
                "page_number": 1,
                "pageindex_node_id": "node-ksa-1",
                "source_uri": "KSA_PDPL.txt",
            },
        },
        {
            "id": "chunk2",
            "text": "Employment law rules in the US.",
            "payload": {
                "law_iri": "http://example.org/legalauditor#Law_US_Employment",
                "article_number": "10",
                "jurisdiction": "US",
                "topic": "Employment",
                "status": "Active",
                "page_number": 5,
                "pageindex_node_id": "node-us-10",
                "source_uri": "US_Employment.txt",
            },
        },
    ]

    for payload in upsert_payloads:
        resp = client.post("/upsert", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["collection"] == collection
        assert data["id"] == payload["id"]
        assert data["embedding_model"] == EMBEDDING_MODEL_ID
        assert data["embedding_version"] == EMBEDDING_VERSION

    # Search constrained to DataPrivacy in KSA; expect only chunk1.
    search_body = {
        "query": "What are the data privacy rules in Saudi Arabia?",
        "top_k": 5,
        "filters": {
            "jurisdiction": "KSA",
            "topic": "DataPrivacy",
            "status": "Active",
            "embedding_version": EMBEDDING_VERSION,
        },
    }
    resp_search = client.post("/search", json=search_body)
    assert resp_search.status_code == 200
    result = resp_search.json()

    assert result["collection"] == collection
    assert "hits" in result
    assert len(result["hits"]) >= 1

    first_hit = result["hits"][0]
    assert first_hit["payload"]["jurisdiction"] == "KSA"
    assert first_hit["payload"]["topic"] == "DataPrivacy"
    assert first_hit["payload"]["law_iri"].endswith("Law_KSA_PDPL_2023")


def test_search_falls_back_to_qdrant_lexical_when_mirror_empty(monkeypatch, qdrant_running) -> None:
    client, vector_service, _ = _build_vector_client(monkeypatch)

    payloads = [
        {
            "id": "ksa_art_19",
            "text": (
                "Article 19 The Controller shall implement organizational, administrative "
                "and technical measures to protect personal data."
            ),
            "payload": {
                "law_iri": "http://example.org/legalauditor#Law_KSA_PDPL_2026",
                "article_number": "19",
                "jurisdiction": "KSA",
                "topic": "DataPrivacy",
                "status": "Active",
                "page_number": 19,
                "pageindex_node_id": "node-ksa-19",
                "source_uri": "KSA_PDPL.txt",
            },
        },
        {
            "id": "ksa_art_10",
            "text": "Article 10 governs collection conditions and lawful processing bases.",
            "payload": {
                "law_iri": "http://example.org/legalauditor#Law_KSA_PDPL_2026",
                "article_number": "10",
                "jurisdiction": "KSA",
                "topic": "DataPrivacy",
                "status": "Active",
                "page_number": 10,
                "pageindex_node_id": "node-ksa-10",
                "source_uri": "KSA_PDPL.txt",
            },
        },
    ]
    for payload in payloads:
        resp = client.post("/upsert", json=payload)
        assert resp.status_code == 200

    # Simulate vector-service process restart where in-memory lexical mirror is lost.
    vector_service.hybrid_corpus._docs.clear()

    resp_search = client.post(
        "/search",
        json={
            "query": "What security measures must controllers implement to protect personal data?",
            "top_k": 3,
            "filters": {
                "jurisdiction": "KSA",
                "topic": "DataPrivacy",
                "status": "Active",
                "embedding_version": EMBEDDING_VERSION,
            },
        },
    )
    assert resp_search.status_code == 200
    hits = resp_search.json()["hits"]
    assert hits
    assert hits[0]["payload"]["article_number"] == "19"
