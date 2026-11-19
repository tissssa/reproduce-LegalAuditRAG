from __future__ import annotations

import importlib
import os
import uuid

import pytest
from fastapi.testclient import TestClient

from services.common.vector_config import EMBEDDING_VERSION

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
    return client, vector_service


def _build_rag_client(monkeypatch):
    from services import rag_service

    importlib.reload(rag_service)
    monkeypatch.setattr(rag_service, "USE_VECTOR_RAG", True)
    client = TestClient(rag_service.app)
    return client, rag_service


class _VectorServiceHttpx:
    def __init__(self, client: TestClient) -> None:
        self._client = client

    def post(self, url, json=None, timeout=None):  # type: ignore[override]
        resp = self._client.post("/search", json=json or {})

        class Resp:
            status_code = resp.status_code

            def json(self) -> dict:
                return resp.json()

        return Resp()


def test_health_endpoint_reports_vector_config_when_enabled(monkeypatch, qdrant_running) -> None:
    client, _ = _build_rag_client(monkeypatch)

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "vector_service_url" in data
    assert data["embedding_version"] == EMBEDDING_VERSION


def test_retrieve_uses_vector_service(monkeypatch, qdrant_running) -> None:
    vector_client, _ = _build_vector_client(monkeypatch)
    client, rag_service = _build_rag_client(monkeypatch)

    upsert_payloads = [
        {
            "id": "ksa_privacy_1",
            "text": "Data privacy rules for KSA.",
            "payload": {
                "law_iri": "law:ksa:privacy",
                "article_number": "1",
                "topic": "DataPrivacy",
                "jurisdiction": "KSA",
                "status": "Active",
                "page_number": 1,
                "pageindex_node_id": "node-ksa-1",
                "source_uri": "KSA_PDPL.txt",
            },
        },
        {
            "id": "ksa_privacy_superseded",
            "text": "Old superseded rules.",
            "payload": {
                "law_iri": "law:ksa:old",
                "article_number": "2",
                "topic": "DataPrivacy",
                "jurisdiction": "KSA",
                "status": "Superseded",
                "page_number": 2,
                "pageindex_node_id": "node-ksa-2",
                "source_uri": "KSA_PDPL.txt",
            },
        },
    ]

    for payload in upsert_payloads:
        resp = vector_client.post("/upsert", json=payload)
        assert resp.status_code == 200

    monkeypatch.setattr(rag_service, "httpx", _VectorServiceHttpx(vector_client))

    retrieve_payload = {
        "query": "What are the data privacy obligations in KSA?",
        "topic": "DataPrivacy",
        "jurisdiction": "KSA",
        "max_chunks": 5,
    }

    resp_retrieve = client.post("/retrieve", json=retrieve_payload)
    assert resp_retrieve.status_code == 200

    data = resp_retrieve.json()
    assert "chunks" in data
    assert len(data["chunks"]) == 1

    chunk = data["chunks"][0]
    assert chunk["provenance"]["law_iri"] == "law:ksa:privacy"
    assert chunk["provenance"]["article_number"] == "1"


def test_retrieve_delegates_to_vector_service_when_enabled(monkeypatch, qdrant_running) -> None:
    vector_client, _ = _build_vector_client(monkeypatch)
    client, rag_service = _build_rag_client(monkeypatch)

    payload = {
        "id": "chunk1",
        "text": "Article 1 content.",
        "payload": {
            "law_iri": "http://example.org/legalauditor#Law_KSA_PDPL_2023",
            "article_number": "1",
            "jurisdiction": "KSA",
            "topic": "DataPrivacy",
            "status": "Active",
            "page_number": 1,
            "pageindex_node_id": "node-1",
            "source_uri": "KSA_PDPL.txt",
        },
    }

    resp = vector_client.post("/upsert", json=payload)
    assert resp.status_code == 200

    monkeypatch.setattr(rag_service, "httpx", _VectorServiceHttpx(vector_client))

    retrieve_payload = {
        "query": "List the content of Article 1 from the PDPL in KSA.",
        "topic": "DataPrivacy",
        "jurisdiction": "KSA",
        "max_chunks": 3,
    }

    resp_retrieve = client.post("/retrieve", json=retrieve_payload)
    assert resp_retrieve.status_code == 200

    data = resp_retrieve.json()
    assert "chunks" in data
    assert len(data["chunks"]) == 1

    chunk = data["chunks"][0]
    assert chunk["text"] == "Article 1 content."
    assert chunk["provenance"]["law_iri"].endswith("Law_KSA_PDPL_2023")
    assert chunk["provenance"]["article_number"] == "1"


def test_retrieve_respects_reasoner_status_map(monkeypatch, qdrant_running) -> None:
    """
    Retrieval should honor live reasoner statuses, dropping chunks that belong
    to superseded laws even if the indexed payload said Active.
    """

    vector_client, _ = _build_vector_client(monkeypatch)
    client, rag_service = _build_rag_client(monkeypatch)

    upsert_payloads = [
        {
            "id": "ksa_active",
            "text": "Current KSA privacy rule.",
            "payload": {
                "law_iri": "law:ksa:privacy",
                "article_number": "1",
                "topic": "DataPrivacy",
                "jurisdiction": "KSA",
                "status": "Active",
                "page_number": 1,
                "pageindex_node_id": "node-ksa-1",
                "source_uri": "KSA_PDPL.txt",
            },
        },
        {
            "id": "ksa_superseded",
            "text": "Old rule that should be filtered by status map.",
            "payload": {
                "law_iri": "law:ksa:oldprivacy",
                "article_number": "2",
                "topic": "DataPrivacy",
                "jurisdiction": "KSA",
                "status": "Active",
                "page_number": 2,
                "pageindex_node_id": "node-ksa-2",
                "source_uri": "KSA_PDPL.txt",
            },
        },
    ]
    for payload in upsert_payloads:
        resp = vector_client.post("/upsert", json=payload)
        assert resp.status_code == 200

    monkeypatch.setattr(rag_service, "httpx", _VectorServiceHttpx(vector_client))

    retrieve_payload = {
        "query": "privacy",
        "topic": "DataPrivacy",
        "jurisdiction": "KSA",
        "max_chunks": 5,
        "law_statuses": [
            {"law_iri": "law:ksa:privacy", "status": "Active"},
            {"law_iri": "law:ksa:oldprivacy", "status": "Superseded"},
        ],
    }

    resp = client.post("/retrieve", json=retrieve_payload)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["chunks"]) == 1
    assert data["chunks"][0]["provenance"]["law_iri"] == "law:ksa:privacy"
