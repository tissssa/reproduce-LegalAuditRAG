from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from services.common import LLMResponse, ValidationRequest, ValidationResult
import services.audit_service as audit_service


def _make_validation_request() -> ValidationRequest:
    from services.common import NLUResult, ReasonerStatus

    nlu = NLUResult(
        topic="DataPrivacy",
        jurisdiction="KSA",
        intent="legal_query",
        risk=[],
        constraints={},
    )
    llm_resp = LLMResponse(
        answer="Some legal answer.",
        citations=["http://example.org/legalauditor#Law1#art-1"],
        validity="valid",
        raw_model_info={},
    )
    status = ReasonerStatus(
        law_iri="http://example.org/legalauditor#Law1#art-1",
        status="Active",
    )
    validation = ValidationResult(allowed=True, reasons=[], violated_rules=[])
    return ValidationRequest(
        user_query="What is the law?",
        nlu_result=nlu,
        llm_response=llm_resp,
        law_statuses=[status],
    ), validation


def test_create_and_retrieve_audit_entry(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "audit_test.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()

    # Build API payload based on AuditCreateRequest / AuditEntry fields
    payload = {
        "user_query": req.user_query,
        "sparql_query": None,
        "sparql_result": None,
        "law_iris": [s.law_iri for s in req.law_statuses],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
    }

    resp_create = client.post("/audit", json=payload)
    assert resp_create.status_code == 200
    create_data = resp_create.json()

    entry_hash = create_data["hash"]
    assert entry_hash

    resp_get = client.get(f"/audit/{entry_hash}")
    assert resp_get.status_code == 200

    entry = resp_get.json()
    assert entry["user_query"] == req.user_query
    assert entry["law_iris"] == [s.law_iri for s in req.law_statuses]


def test_list_audit_entries_returns_latest_first(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "audit_test_2.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    payload = {
        "user_query": req.user_query,
        "sparql_query": None,
        "sparql_result": None,
        "law_iris": [s.law_iri for s in req.law_statuses],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
    }

    # Create two distinct entries so hashes differ
    resp1 = client.post("/audit", json=payload)
    assert resp1.status_code == 200
    payload["user_query"] = "What is the updated law?"
    resp2 = client.post("/audit", json=payload)
    assert resp2.status_code == 200

    resp_list = client.get("/audit?limit=2")
    assert resp_list.status_code == 200
    entries = resp_list.json()

    assert len(entries) == 2
    # The most recently created entry should come first
    assert entries[0]["timestamp"] >= entries[1]["timestamp"]


def test_duplicate_audit_entry_is_ignored(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "audit_test_3.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    payload = {
        "user_query": req.user_query,
        "sparql_query": None,
        "sparql_result": None,
        "law_iris": [s.law_iri for s in req.law_statuses],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
    }

    resp1 = client.post("/audit", json=payload)
    assert resp1.status_code == 200
    data1 = resp1.json()

    # Second call with identical payload should be treated as a no-op,
    # returning the same hash and id instead of an error.
    resp2 = client.post("/audit", json=payload)
    assert resp2.status_code == 200
    data2 = resp2.json()

    assert data1["hash"] == data2["hash"]
    assert data1["id"] == data2["id"]


def test_new_fields_stored_and_retrieved(tmp_path, monkeypatch) -> None:
    """New Phase 3 fields are persisted in entry_json and returned via /trace."""
    db_path = tmp_path / "audit_test_4.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    nlu_dict = req.nlu_result.model_dump()
    payload = {
        "user_query": req.user_query,
        "sparql_query": "SELECT ?law WHERE { ?law a :Law }",
        "sparql_result": {"bindings": [{"law": {"type": "uri", "value": "http://example.org/legalauditor#Law1"}}]},
        "law_iris": [s.law_iri for s in req.law_statuses],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
        "nlu_result": nlu_dict,
        "approved_iris": ["http://example.org/legalauditor#Law1"],
        "excluded_iris": ["http://example.org/legalauditor#OldLaw"],
        "stage_timings_ms": {"nlu_ms": 12.5, "rag_ms": 88.0, "llm_ms": 340.0},
    }

    resp_create = client.post("/audit", json=payload)
    assert resp_create.status_code == 200
    entry_hash = resp_create.json()["hash"]

    # Verify via /audit/{hash}
    entry = client.get(f"/audit/{entry_hash}").json()
    assert entry["nlu_result"] is not None
    assert entry["nlu_result"]["topic"] == "DataPrivacy"
    assert entry["sparql_query"] == "SELECT ?law WHERE { ?law a :Law }"
    assert entry["approved_iris"] == ["http://example.org/legalauditor#Law1"]
    assert entry["excluded_iris"] == ["http://example.org/legalauditor#OldLaw"]
    assert entry["stage_timings_ms"]["nlu_ms"] == 12.5

    # Verify /audit/{hash}/trace returns the same structured data
    trace = client.get(f"/audit/{entry_hash}/trace").json()
    assert trace["approved_iris"] == ["http://example.org/legalauditor#Law1"]
    assert trace["stage_timings_ms"]["rag_ms"] == 88.0


def test_trace_endpoint_returns_404_for_unknown_hash(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "audit_test_5.db"
    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    resp = client.get("/audit/deadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef/trace")
    assert resp.status_code == 404


def test_hash_changes_when_sparql_result_changes(tmp_path, monkeypatch) -> None:
    """Changing sparql_result (a signed field) must produce a different hash."""
    db_path = tmp_path / "audit_test_6.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    base_payload = {
        "user_query": req.user_query,
        "sparql_query": "SELECT ?law WHERE { ?law a :Law }",
        "sparql_result": None,
        "law_iris": [],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
    }

    resp1 = client.post("/audit", json=base_payload)
    assert resp1.status_code == 200
    hash1 = resp1.json()["hash"]

    payload_with_result = dict(base_payload)
    payload_with_result["sparql_result"] = {
        "bindings": [{"law": {"type": "uri", "value": "http://example.org/legalauditor#Law2"}}]
    }
    resp2 = client.post("/audit", json=payload_with_result)
    assert resp2.status_code == 200
    hash2 = resp2.json()["hash"]

    assert hash1 != hash2


def test_hash_changes_when_nlu_result_changes(tmp_path, monkeypatch) -> None:
    """Changing nlu_result (a signed field) must produce a different hash."""
    db_path = tmp_path / "audit_test_7.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    nlu_dict = req.nlu_result.model_dump()
    base_payload = {
        "user_query": req.user_query,
        "sparql_query": None,
        "sparql_result": None,
        "law_iris": [],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
        "nlu_result": None,
    }

    resp1 = client.post("/audit", json=base_payload)
    assert resp1.status_code == 200
    hash1 = resp1.json()["hash"]

    payload_with_nlu = dict(base_payload)
    payload_with_nlu["nlu_result"] = nlu_dict
    resp2 = client.post("/audit", json=payload_with_nlu)
    assert resp2.status_code == 200
    hash2 = resp2.json()["hash"]

    assert hash1 != hash2


def test_hash_changes_when_approved_iris_changes(tmp_path, monkeypatch) -> None:
    """Changing approved_iris (a signed field) must produce a different hash."""
    db_path = tmp_path / "audit_test_8.db"

    monkeypatch.setattr(audit_service, "get_db_path", lambda: db_path)
    audit_service.ensure_db()
    client = TestClient(audit_service.app)

    req, validation = _make_validation_request()
    base_payload = {
        "user_query": req.user_query,
        "sparql_query": None,
        "sparql_result": None,
        "law_iris": [],
        "llm_response": req.llm_response.model_dump(),
        "validation_result": validation.model_dump(),
        "meta": {},
        "approved_iris": None,
    }

    resp1 = client.post("/audit", json=base_payload)
    assert resp1.status_code == 200
    hash1 = resp1.json()["hash"]

    payload_with_approved = dict(base_payload)
    payload_with_approved["approved_iris"] = ["http://example.org/legalauditor#Law1"]
    resp2 = client.post("/audit", json=payload_with_approved)
    assert resp2.status_code == 200
    hash2 = resp2.json()["hash"]

    assert hash1 != hash2
