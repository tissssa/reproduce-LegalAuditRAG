from __future__ import annotations

from fastapi.testclient import TestClient

from services.common import ChunkProvenance, LegalMetadata, LLMRequest, RAGChunk
from services.llm_service import (
    app,
    build_ingestion_repair_prompt,
    build_ingestion_verification_prompt,
    build_prompt,
)


def _make_chunk(chunk_id: str, iri: str, article: str, text: str) -> RAGChunk:
    prov = ChunkProvenance(
        law_iri=iri,
        article_number=article,
        source_uri=None,
    )
    return RAGChunk(id=chunk_id, text=text, provenance=prov)


def test_build_prompt_contains_key_sections() -> None:
    chunk = _make_chunk(
        "c1",
        "http://example.org/legalauditor#Law1",
        "1",
        "This is an excerpt about data privacy.",
    )

    req = LLMRequest(
        user_query="What are the data privacy rules?",
        topic="DataPrivacy",
        jurisdiction="KSA",
        risk=["pii_request"],
        context_chunks=[chunk],
        law_statuses=[],
    )

    prompt = build_prompt(req)

    assert "You are a legal assistant." in prompt
    assert "Topic: DataPrivacy" in prompt
    assert "Jurisdiction: KSA" in prompt
    assert "Risk flags" in prompt
    assert "http://example.org/legalauditor#Law1" in prompt
    assert "never rely on outdated or superseded laws".split(" ")[0] in prompt.lower()


def test_generate_endpoint_injects_citations(monkeypatch) -> None:
    """
    Ensure that the /generate endpoint:
    - Calls the underlying LLM (mocked)
    - Returns citations derived from the context chunks
    - Produces a response matching the LLMResponse schema
    """

    from services import llm_service

    def fake_call_provider(prompt: str, **kwargs) -> str:  # type: ignore[override]
        assert "You are a legal assistant." in prompt
        return "This is a mocked legal answer with citations."

    monkeypatch.setattr(llm_service, "call_llm_provider", fake_call_provider)

    client = TestClient(app)

    chunk = _make_chunk(
        "c1",
        "http://example.org/legalauditor#Law1",
        "1",
        "This is an excerpt about data privacy.",
    )

    payload = {
        "user_query": "Explain data privacy obligations in KSA.",
        "topic": "DataPrivacy",
        "jurisdiction": "KSA",
        "risk": [],
        "context_chunks": [
            {
                "id": chunk.id,
                "text": chunk.text,
                "provenance": {
                    "law_iri": chunk.provenance.law_iri,
                    "article_number": chunk.provenance.article_number,
                    "source_uri": chunk.provenance.source_uri,
                },
            }
        ],
        "law_statuses": [],
    }

    response = client.post("/generate", json=payload)

    assert response.status_code == 200
    data = response.json()

    assert data["answer"].startswith("This is a mocked legal answer")
    assert data["citations"] == ["http://example.org/legalauditor#Law1#art-1"]
    assert data["validity"] == "tentative"
    assert isinstance(data["raw_model_info"], dict)


def test_call_gemini_uses_api_key_header_and_parses_text(monkeypatch) -> None:
    from services import llm_service

    calls: dict = {}

    class Resp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Gemini answer."}],
                        }
                    }
                ]
            }

    def fake_post(url, json=None, headers=None, timeout=None):  # type: ignore[override]
        calls["url"] = url
        calls["json"] = json
        calls["headers"] = headers
        calls["timeout"] = timeout
        return Resp()

    monkeypatch.setattr(llm_service, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(llm_service.httpx, "post", fake_post)

    answer = llm_service.call_gemini(
        "hello",
        model="gemini-test",
        timeout_seconds=7,
        json_mode=True,
        options={"temperature": 0, "num_predict": 64},
    )

    assert answer == "Gemini answer."
    assert calls["url"].endswith("/v1beta/models/gemini-test:generateContent")
    assert calls["headers"]["x-goog-api-key"] == "test-gemini-key"
    assert calls["timeout"] == 7
    assert calls["json"]["contents"][0]["parts"][0]["text"] == "hello"
    assert calls["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert calls["json"]["generationConfig"]["maxOutputTokens"] == 64


def test_build_prompt_requires_explicit_control_contrast() -> None:
    chunk = _make_chunk(
        "hitech-13402",
        "http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009",
        "13402",
        "Section 13402 requires breach notification for unsecured protected health information.",
    )

    prompt = build_prompt(
        LLMRequest(
            user_query=(
                "Is HIPAA 1996 still the active source for breach notification duties, "
                "or does HITECH 2009 control?"
            ),
            topic="HealthPrivacy",
            jurisdiction="US_HIPAA",
            risk=[],
            context_chunks=[chunk],
            law_statuses=[],
        )
    )

    assert "begin with a direct contrast sentence" in prompt
    assert "Name the controlling source first" in prompt
    assert "not controlling for the specific duty" in prompt


def test_build_prompt_includes_structured_legal_metadata() -> None:
    chunk = RAGChunk(
        id="gdpr-33",
        text="The controller shall notify the supervisory authority of a personal data breach.",
        provenance=ChunkProvenance(
            law_iri="http://example.org/legalauditor#Law_EU_GDPR",
            article_number="33",
            legal_metadata=LegalMetadata(
                canonical_citation="GDPR Article 33",
                jurisdiction="EU",
                law_family="GDPR",
                legal_instrument="General Data Protection Regulation",
                legal_topic="DataBreach",
                legal_function="breach_notification_authority",
                lifecycle_status="Active",
            ),
        ),
    )

    prompt = build_prompt(
        LLMRequest(
            user_query="What does GDPR Article 33 require?",
            topic="DataBreach",
            jurisdiction="EU",
            risk=[],
            context_chunks=[chunk],
            law_statuses=[],
        )
    )

    assert "Citation: GDPR Article 33" in prompt
    assert "Source IRI: http://example.org/legalauditor#Law_EU_GDPR#art-33" in prompt
    assert "Law family: GDPR" in prompt
    assert "Legal function: breach_notification_authority" in prompt
    assert "Lifecycle status: Active" in prompt


def test_ingestion_verify_endpoint_accepts_valid_articles(monkeypatch) -> None:
    from services import llm_service

    def fake_call_ollama(prompt: str) -> str:  # type: ignore[override]
        assert "Ontology fields for each Article" in prompt
        return '{"verdict":"pass","items":[{"index":0,"valid":true,"reason":""}]}'

    monkeypatch.setattr(llm_service, "call_ingestion_ollama", fake_call_ollama)

    client = TestClient(app)
    response = client.post(
        "/ingestion/verify",
        json={
            "law_title": "HITECH Act",
            "country_code": "US_HIPAA",
            "law_id": "HITECH_2009",
            "source_excerpt": "Sec. 13402. Notification in the case of breach.",
            "articles": [
                {
                    "index": 0,
                    "country_code": "US_HIPAA",
                    "law_id": "HITECH_2009",
                    "article_number": "13402",
                    "title": "Sec. 13402. Notification in the case of breach.",
                    "text": "A covered entity shall notify each individual.",
                    "topics": ["DataPrivacy"],
                }
            ],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["verdict"] == "pass"
    assert data["items"][0]["valid"] is True


def test_ingestion_verify_endpoint_fails_closed_on_invalid_json(monkeypatch) -> None:
    from services import llm_service

    monkeypatch.setattr(llm_service, "call_ingestion_ollama", lambda prompt: "not json")

    client = TestClient(app)
    response = client.post(
        "/ingestion/verify",
        json={
            "law_title": "HITECH Act",
            "country_code": "US_HIPAA",
            "law_id": "HITECH_2009",
            "articles": [
                {
                    "index": 3,
                    "country_code": "US_HIPAA",
                    "law_id": "HITECH_2009",
                    "article_number": "shall",
                    "title": "section shall apply",
                    "text": "Bad split.",
                    "topics": [],
                }
            ],
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["verdict"] == "fail"
    assert data["items"][0]["index"] == 3
    assert data["items"][0]["valid"] is False


def test_build_ingestion_verification_prompt_includes_ontology_fields() -> None:
    from services.llm_service import IngestionArticleCandidate, IngestionVerificationRequest

    prompt = build_ingestion_verification_prompt(
        IngestionVerificationRequest(
            law_title="HITECH Act",
            country_code="US_HIPAA",
            law_id="HITECH_2009",
            articles=[
                IngestionArticleCandidate(
                    index=0,
                    country_code="US_HIPAA",
                    law_id="HITECH_2009",
                    article_number="13402",
                    title="Section 13402",
                    text="Notification in the case of breach.",
                    topics=["DataPrivacy"],
                )
            ],
        )
    )

    assert "article_number" in prompt
    assert "textContent" in prompt
    assert "Return ONLY JSON" in prompt


def test_ingestion_repair_endpoint_returns_repairable_span(monkeypatch) -> None:
    from services import llm_service

    monkeypatch.setattr(
        llm_service,
        "call_ingestion_ollama",
        lambda prompt: (
            '{"action":"repairable","reason":"body found","article_number":"201",'
            '"title":"Section 201","text":"This section has body text."}'
        ),
    )

    client = TestClient(app)
    response = client.post(
        "/ingestion/repair",
        json={
            "index": 0,
            "law_title": "HIPAA 1996",
            "country_code": "US_HIPAA",
            "law_id": "HIPAA_1996",
            "article_number": "201",
            "title": "Section 201",
            "issue": "missing textContent",
            "raw_context": "Section 201 This section has body text.",
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["action"] == "repairable"
    assert data["text"] == "This section has body text."


def test_build_ingestion_repair_prompt_requires_exact_source_text() -> None:
    from services.llm_service import IngestionRepairRequest

    prompt = build_ingestion_repair_prompt(
        IngestionRepairRequest(
            index=0,
            law_title="HIPAA 1996",
            country_code="US_HIPAA",
            law_id="HIPAA_1996",
            article_number="201",
            title="Section 201",
            issue="missing textContent",
            raw_context="Section 201 Body text.",
        )
    )

    assert "exact copied span" in prompt
    assert "valid_empty_heading" in prompt
    assert "uncertain" in prompt
