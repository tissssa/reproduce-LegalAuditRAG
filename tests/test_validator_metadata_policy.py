from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("pyshacl")

from services.common import ChunkProvenance, LegalMetadata, LLMResponse, NLUResult, RAGChunk, ReasonerStatus, ValidationRequest
from services.validator_service import app


def test_validator_metadata_policy_blocks_wrong_jurisdiction() -> None:
    req = ValidationRequest(
        user_query="What does GDPR require for breach notification?",
        nlu_result=NLUResult(topic="DataBreach", jurisdiction="EU", intent="legal_query"),
        llm_response=LLMResponse(
            answer="HIPAA breach notification applies.",
            citations=["http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009#art-13402"],
        ),
        law_statuses=[
            ReasonerStatus(
                law_iri="http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009",
                status="Active",
            )
        ],
        retrieved_chunks=[
            RAGChunk(
                id="hitech-13402",
                text="HITECH breach notification.",
                provenance=ChunkProvenance(
                    law_iri="http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009",
                    article_number="13402",
                    legal_metadata=LegalMetadata(jurisdiction="US_HIPAA", lifecycle_status="Active"),
                ),
            )
        ],
    )

    response = TestClient(app).post("/validate", json=req.model_dump())

    assert response.status_code == 200
    assert "WrongJurisdictionEvidence" in response.json()["violated_rules"]
