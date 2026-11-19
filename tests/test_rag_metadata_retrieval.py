from __future__ import annotations

from fastapi.testclient import TestClient

from services import rag_service
from services.common.vector_config import EMBEDDING_VERSION


class _FakeVectorHttpx:
    def post(self, url, json=None, timeout=None):  # type: ignore[override]
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "hits": [
                        {
                            "id": "gdpr-33",
                            "payload": {
                                "text": "Breach notification to the supervisory authority.",
                                "law_iri": "http://example.org/legalauditor#Law_EU_GDPR",
                                "article_number": "33",
                                "source_uri": "gdpr.txt",
                                "jurisdiction": "EU",
                                "status": "Active",
                                "canonical_citation": "GDPR Article 33",
                                "metadata_jurisdiction": "EU",
                                "law_family": "GDPR",
                                "legal_topic": "DataBreach",
                                "legal_function": "breach_notification_authority",
                                "lifecycle_status": "Active",
                                "metadata_confidence": 0.95,
                                "metadata_source": "profile_rule",
                            },
                        }
                    ]
                }

        assert json["filters"]["embedding_version"] == EMBEDDING_VERSION
        return Resp()


def test_rag_retrieval_returns_metadata_in_provenance(monkeypatch) -> None:
    monkeypatch.setattr(rag_service, "USE_VECTOR_RAG", True)
    monkeypatch.setattr(rag_service, "httpx", _FakeVectorHttpx())
    client = TestClient(rag_service.app)

    resp = client.post(
        "/retrieve",
        json={
            "query": "What does GDPR Article 33 require?",
            "topic": "DataBreach",
            "jurisdiction": "EU",
            "max_chunks": 1,
        },
    )

    assert resp.status_code == 200
    metadata = resp.json()["chunks"][0]["provenance"]["legal_metadata"]
    assert metadata["canonical_citation"] == "GDPR Article 33"
    assert metadata["legal_function"] == "breach_notification_authority"
    assert metadata["metadata_confidence"] == 0.95
