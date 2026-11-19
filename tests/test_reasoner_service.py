from __future__ import annotations

from datetime import datetime, timedelta
from fastapi.testclient import TestClient

from services.common import ReasonerStatus, ReasonerStatusSnapshot
from services.reasoner_service import (
    engine,
    app,
    build_status_insert_query,
    push_statuses_to_graphdb,
)


def test_health_endpoint() -> None:
  """
  The health endpoint should respond with a JSON payload and HTTP 200,
  including readiness fields added in Phase 1.
  """

  client = TestClient(app)
  response = client.get("/health")
  assert response.status_code == 200
  data = response.json()
  assert data["status"] == "ok"
  assert "ready" in data
  assert isinstance(data["ready"], bool)
  assert "status_count" in data
  assert isinstance(data["status_count"], int)


def test_build_status_insert_query_basic() -> None:
  """
  build_status_insert_query should emit a DELETE+INSERT SPARQL Update so that
  stale status triples are cleared before new ones are written.
  """

  snapshot = ReasonerStatusSnapshot(
      statuses=[
          ReasonerStatus(
              law_iri="http://example.org/legalauditor#Law1",
              status="Active",
          )
      ]
  )

  query = build_status_insert_query(
      snapshot=snapshot,
      base_iri="http://example.org/legalauditor#",
      graph_iri="http://example.org/legalauditor/statusGraph",
  )

  assert "DELETE" in query
  assert "INSERT DATA" in query
  assert "GRAPH <http://example.org/legalauditor/statusGraph>" in query
  assert "<http://example.org/legalauditor#Law1>" in query
  assert ":hasStatus :Active" in query


def test_push_statuses_to_graphdb_uses_expected_url(monkeypatch) -> None:
  """
  push_statuses_to_graphdb should call the GraphDB statements endpoint and
  correctly interpret a 204 response as success.
  """

  calls = {}

  def fake_post(url, data=None, headers=None, timeout=None):  # type: ignore[override]
    calls["url"] = url
    calls["data"] = data
    calls["headers"] = headers
    calls["timeout"] = timeout

    class Resp:
      status_code = 204
      text = ""

    return Resp()

  monkeypatch.setattr("services.reasoner_service.httpx.post", fake_post)

  snapshot = ReasonerStatusSnapshot(
      statuses=[
          ReasonerStatus(
              law_iri="http://example.org/legalauditor#Law1",
              status="Active",
          )
      ]
  )

  result = push_statuses_to_graphdb(snapshot)

  assert calls["url"].endswith("/repositories/legal-auditor/statements")
  assert calls["headers"]["Content-Type"] == "application/sparql-update"
  assert result["ok"] is True


def test_status_for_law_applies_temporal_rules() -> None:
  """
  The reasoner should downgrade statuses based on effective/expiry dates.
  """

  today = datetime.utcnow().date()
  future = today + timedelta(days=5)
  past = today - timedelta(days=5)

  class DummyLaw:
    def __init__(self, name, effective=None, expiry=None, status_name=None):
      self.name = name
      self.hasEffectiveDate = [effective] if effective else []
      self.hasExpiryDate = [expiry] if expiry else []
      self.hasStatus = [type("S", (), {"name": status_name})()] if status_name else []

  # Not yet effective -> Unknown
  future_law = DummyLaw("FutureLaw", effective=future, status_name="Active")
  future_status = engine._status_for_law(future_law, today)
  assert future_status.status == "Unknown"

  # Expired -> Deprecated even if previously Active
  expired_law = DummyLaw("ExpiredLaw", expiry=past, status_name="Active")
  expired_status = engine._status_for_law(expired_law, today)
  assert expired_status.status == "Deprecated"


# ---------------------------------------------------------------------------
# Phase 1.5 — explicit Python precedence unit tests
# ---------------------------------------------------------------------------

class _DummyLaw:
  """Minimal stub for ReasonerEngine._status_for_law precedence tests."""

  def __init__(
    self,
    name: str,
    effective=None,
    expiry=None,
    superseded_by=None,
  ):
    self.name = name
    self.iri = f"http://example.org/legalauditor#{name}"
    self.hasEffectiveDate = [effective] if effective else []
    self.hasExpiryDate = [expiry] if expiry else []
    self.isSupersededBy = superseded_by if superseded_by is not None else []


def test_precedence_superseded_by_property() -> None:
  """(a) law with isSupersededBy → Superseded, regardless of other dates."""
  today = datetime.utcnow().date()
  law = _DummyLaw("LawA", superseded_by=["http://example.org/legalauditor#LawB"])
  assert engine._status_for_law(law, today).status == "Superseded"


def test_precedence_deprecated_by_expiry() -> None:
  """(b) law with hasExpiryDate in the past → Deprecated."""
  today = datetime.utcnow().date()
  past = today - timedelta(days=10)
  law = _DummyLaw("LawB", expiry=past)
  assert engine._status_for_law(law, today).status == "Deprecated"


def test_precedence_superseded_wins_over_expired() -> None:
  """(c) law with both isSupersededBy and past hasExpiryDate → Superseded wins."""
  today = datetime.utcnow().date()
  past = today - timedelta(days=10)
  law = _DummyLaw(
    "LawC",
    expiry=past,
    superseded_by=["http://example.org/legalauditor#LawD"],
  )
  assert engine._status_for_law(law, today).status == "Superseded"


def test_precedence_active_with_past_effective_date() -> None:
  """(d) law with hasEffectiveDate in the past and no supersession → Active."""
  today = datetime.utcnow().date()
  past_effective = today - timedelta(days=365)
  law = _DummyLaw("LawE", effective=past_effective)
  assert engine._status_for_law(law, today).status == "Active"


def test_precedence_active_with_explicit_status_without_dates() -> None:
  """A law with explicit hasStatus Active and no date metadata remains Active."""
  today = datetime.utcnow().date()

  class DummyLaw:
    name = "LawExplicitActive"
    iri = "http://example.org/legalauditor#LawExplicitActive"
    hasEffectiveDate = []
    hasExpiryDate = []
    isSupersededBy = []
    hasStatus = [type("S", (), {"name": "Active"})()]

  assert engine._status_for_law(DummyLaw(), today).status == "Active"
