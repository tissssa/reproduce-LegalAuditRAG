from __future__ import annotations

from rdflib import Graph, Literal, Namespace, RDF  # type: ignore[import-untyped]

from services.common.ingestion_graphdb import (
    INGESTION_GRAPH_IRI,
    law_graph_to_sparql,
    push_law_graph_to_graphdb,
)


def test_law_graph_to_sparql_builds_delete_insert_with_named_graph() -> None:
    g = Graph()
    ex = Namespace("http://example.org/legalauditor#")
    s = ex["Law_Test"]
    p = RDF.type
    o = ex["Law"]
    g.add((s, p, o))

    sparql = law_graph_to_sparql(g, graph_iri="http://example.org/legalauditor/ingested")

    assert "DELETE" in sparql
    assert "INSERT DATA" in sparql
    assert "GRAPH <http://example.org/legalauditor/ingested>" in sparql
    assert "<http://example.org/legalauditor#Law_Test>" in sparql
    # Subject IRI must appear in the FILTER clause for the delete step.
    assert "FILTER" in sparql


def test_push_law_graph_to_graphdb_uses_expected_url_and_headers(monkeypatch) -> None:
    g = Graph()
    ex = Namespace("http://example.org/legalauditor#")
    g.add((ex["Law_Test"], RDF.type, ex["Law"]))

    calls: dict[str, object] = {}

    def fake_post(url, data=None, headers=None, timeout=None):  # type: ignore[override]
        calls["url"] = url
        calls["data"] = data
        calls["headers"] = headers
        calls["timeout"] = timeout

        class Resp:
            status_code = 204

        return Resp()

    import services.common.ingestion_graphdb as ig

    monkeypatch.setattr(ig.httpx, "post", fake_post)

    result = push_law_graph_to_graphdb(
        g,
        graphdb_url="http://graphdb:7200",
        repository_id="legal-auditor",
        graph_iri=INGESTION_GRAPH_IRI,
        timeout_seconds=5.0,
    )

    assert calls["url"].endswith("/repositories/legal-auditor/statements")
    assert calls["headers"]["Content-Type"] == "application/sparql-update"
    assert result["ok"] is True

