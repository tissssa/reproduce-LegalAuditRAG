from __future__ import annotations

import os

os.environ.setdefault("VECTOR_BACKEND", "test")

from services.vector_service import (
    QdrantVectorStore,
    SearchFilters,
    VectorPayload,
    _metadata_boost,
    _payload_matches_filters,
)


def test_vector_filter_uses_high_confidence_metadata_jurisdiction_when_primary_missing() -> None:
    payload = VectorPayload(
        law_iri="http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009",
        jurisdiction=None,
        metadata_jurisdiction="US_HIPAA",
        topic="HealthPrivacy",
        legal_topic="DataBreach",
        metadata_confidence=0.95,
        status="Active",
    )

    assert _payload_matches_filters(payload, SearchFilters(jurisdiction="US", topic="DataBreach"))
    assert not _payload_matches_filters(payload, SearchFilters(jurisdiction="EU", topic="DataBreach"))


def test_vector_filter_does_not_hard_exclude_on_low_confidence_metadata() -> None:
    payload = VectorPayload(
        law_iri="http://example.org/legalauditor#Law_Unknown",
        jurisdiction=None,
        metadata_jurisdiction="US_HIPAA",
        legal_topic="DataBreach",
        metadata_confidence=0.35,
        status="Active",
    )

    assert _payload_matches_filters(payload, SearchFilters(jurisdiction="EU", legal_topic="Consent"))


def test_vector_metadata_boost_uses_legal_function_and_citation() -> None:
    payload = VectorPayload(
        law_iri="http://example.org/legalauditor#Law_EU_GDPR",
        jurisdiction="EU",
        topic="DataPrivacy",
        legal_topic="DataBreach",
        legal_function="breach_notification_authority",
        canonical_citation="GDPR Article 33",
        text="Personal data breach notification to the supervisory authority.",
    )

    boost = _metadata_boost("What does GDPR Article 33 require for breach notification?", payload)

    assert boost > 0.0


def test_vector_normalization_uses_profile_aliases() -> None:
    payload = VectorPayload(
        law_iri="http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009",
        jurisdiction="US_HIPAA",
        metadata_confidence=0.95,
        status="Active",
    )

    assert _payload_matches_filters(payload, SearchFilters(jurisdiction="USA"))


def test_qdrant_raw_search_leaves_jurisdiction_and_status_to_client_filter(monkeypatch) -> None:
    bodies: list[dict] = []
    store = object.__new__(QdrantVectorStore)
    store._dim = 2
    store._base_url = "http://qdrant"
    store._collection = "laws"

    monkeypatch.setattr("services.vector_service._embed_query", lambda query: __import__("numpy").array([0.1, 0.2]))
    monkeypatch.setattr("services.vector_service.hybrid_corpus.bm25_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(store, "_lexical_candidates_via_scroll", lambda **kwargs: [])

    class Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"result": []}

    def fake_post(url, json, timeout):
        bodies.append(json)
        return Resp()

    monkeypatch.setattr("services.vector_service.httpx.post", fake_post)

    store._raw_search(
        "GDPR breach notice",
        SearchFilters(jurisdiction="EU", status="Active", topic="DataBreach"),
        top_k=5,
    )

    must = bodies[0].get("filter", {}).get("must", [])
    serialized = str(must)
    assert '"jurisdiction"' not in serialized and "'jurisdiction'" not in serialized
    assert '"status"' not in serialized and "'status'" not in serialized
