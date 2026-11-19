from __future__ import annotations

import pytest

from services.common.models import NLUResult
from services.common.sparql_builder import (
    SPARQLError,
    build_candidate_query,
    execute_sparql,
    parse_sparql_result,
)


def _nlu(topic=None, jurisdiction=None, intent="legal_query", constraints=None) -> NLUResult:
    return NLUResult(
        topic=topic,
        jurisdiction=jurisdiction,
        intent=intent,
        risk=[],
        constraints=constraints or {},
    )


# ---------------------------------------------------------------------------
# build_candidate_query tests
# ---------------------------------------------------------------------------


def test_build_candidate_query_empty_nlu_is_syntactically_valid() -> None:
    """NLU with no topic or jurisdiction produces a valid SPARQL SELECT skeleton."""
    nlu = _nlu()
    query = build_candidate_query(nlu)

    assert "SELECT DISTINCT ?law ?article ?articleNum" in query
    assert "WHERE {" in query
    assert "?law a :Law" in query
    assert "FILTER NOT EXISTS" in query


def test_build_candidate_query_jurisdiction_clause_present() -> None:
    """KSA jurisdiction is injected as a :belongsToJurisdiction filter."""
    nlu = _nlu(jurisdiction="KSA")
    query = build_candidate_query(nlu)

    assert ":belongsToJurisdiction :KSA" in query


def test_build_candidate_query_no_jurisdiction_clause_when_absent() -> None:
    """No jurisdiction in NLU → no :belongsToJurisdiction clause."""
    nlu = _nlu(jurisdiction=None)
    query = build_candidate_query(nlu)

    assert ":belongsToJurisdiction" not in query


def test_build_candidate_query_status_filter_clause_present() -> None:
    """Default status filter produces a :hasStatus :Active clause."""
    nlu = _nlu()
    query = build_candidate_query(nlu)

    assert ":hasStatus :Active" in query


def test_build_candidate_query_custom_status_filter() -> None:
    """Custom status_filter list is reflected in the output query."""
    nlu = _nlu()
    query = build_candidate_query(nlu, status_filter=["Deprecated"])

    assert ":hasStatus :Deprecated" in query
    assert ":hasStatus :Active" not in query


def test_build_candidate_query_status_queries_both_graphs() -> None:
    """Status clause covers both the default graph and the named statusGraph."""
    nlu = _nlu()
    query = build_candidate_query(nlu)

    assert "GRAPH" in query
    assert "statusGraph" in query


def test_build_candidate_query_single_topic_no_union() -> None:
    """A single topic produces a simple coversTopic clause without UNION."""
    nlu = _nlu(topic="DataPrivacy")
    query = build_candidate_query(nlu)

    assert ":coversTopic :DataPrivacy" in query


def test_build_candidate_query_multi_topic_produces_union() -> None:
    """Passing multiple topics via the ``topics`` kwarg generates a UNION clause."""
    nlu = _nlu(topic=None)
    query = build_candidate_query(nlu, topics=["DataPrivacy", "Consent"])

    assert "UNION" in query
    assert ":coversTopic :DataPrivacy" in query
    assert ":coversTopic :Consent" in query


def test_build_candidate_query_unknown_topic_omitted() -> None:
    """An unrecognised topic code is silently dropped from the query."""
    nlu = _nlu(topic="NotATopicInOntology")
    query = build_candidate_query(nlu)

    assert "NotATopicInOntology" not in query
    # No coversTopic clause at all
    assert ":coversTopic" not in query


def test_build_candidate_query_article_optional_clause() -> None:
    """The OPTIONAL article discovery clause is always present."""
    nlu = _nlu()
    query = build_candidate_query(nlu)

    assert "OPTIONAL" in query
    assert ":hasStatement ?article" in query


def test_build_candidate_query_filters_explicit_article_number() -> None:
    """Explicit article lookups narrow SPARQL article discovery to that section."""
    nlu = _nlu(
        jurisdiction="US_HIPAA",
        intent="article_lookup",
        constraints={"article_number": "13402"},
    )
    query = build_candidate_query(nlu)

    assert ":hasStatement ?article" in query
    assert ':articleNumber ?declaredArticleNum' in query
    assert 'FILTER(STR(?articleNum) = "13402")' in query


# ---------------------------------------------------------------------------
# parse_sparql_result tests
# ---------------------------------------------------------------------------


def test_parse_sparql_result_empty_bindings() -> None:
    """Empty binding list produces empty result sets."""
    result = parse_sparql_result([])

    assert result["approved_law_iris"] == []
    assert result["approved_article_iris"] == []
    assert result["approved_article_numbers"] == []
    assert result["excluded_iris"] == []


def test_parse_sparql_result_law_iri_extracted() -> None:
    """Law IRI is extracted from the ``law`` binding."""
    bindings = [
        {
            "law": {
                "type": "uri",
                "value": "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996",
            }
        }
    ]
    result = parse_sparql_result(bindings)

    assert result["approved_law_iris"] == [
        "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996"
    ]


def test_parse_sparql_result_article_numbers_as_strings() -> None:
    """Article numbers are returned as strings, including dotted forms like '164.312'."""
    bindings = [
        {
            "law": {"type": "uri", "value": "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996"},
            "article": {"type": "uri", "value": "http://example.org/legalauditor#Article_US_HIPAA_164"},
            "articleNum": {"type": "literal", "value": "164.312"},
        }
    ]
    result = parse_sparql_result(bindings)

    assert result["approved_article_numbers"] == ["164.312"]
    assert isinstance(result["approved_article_numbers"][0], str)


def test_parse_sparql_result_deduplicates_law_iris() -> None:
    """Duplicate law IRIs across bindings (different articles) are deduplicated."""
    law_iri = "http://example.org/legalauditor#Law_KSA_PDPL_2023"
    bindings = [
        {
            "law": {"type": "uri", "value": law_iri},
            "article": {"type": "uri", "value": "http://example.org/legalauditor#Article_KSA_5"},
            "articleNum": {"type": "literal", "value": "5"},
        },
        {
            "law": {"type": "uri", "value": law_iri},
            "article": {"type": "uri", "value": "http://example.org/legalauditor#Article_KSA_6"},
            "articleNum": {"type": "literal", "value": "6"},
        },
    ]
    result = parse_sparql_result(bindings)

    assert result["approved_law_iris"].count(law_iri) == 1
    assert len(result["approved_article_numbers"]) == 2


def test_parse_sparql_result_missing_optional_fields() -> None:
    """Optional article/articleNum fields absent from a binding are handled gracefully."""
    bindings = [
        {"law": {"type": "uri", "value": "http://example.org/legalauditor#Law_EU_GDPR_2018"}}
    ]
    result = parse_sparql_result(bindings)

    assert len(result["approved_law_iris"]) == 1
    assert result["approved_article_iris"] == []
    assert result["approved_article_numbers"] == []


# ---------------------------------------------------------------------------
# execute_sparql error handling test
# ---------------------------------------------------------------------------


def test_execute_sparql_raises_sparql_error_on_non_200(monkeypatch) -> None:
    """execute_sparql raises SPARQLError when GraphDB returns a non-200 status."""
    import services.common.sparql_builder as sb

    def fake_post(url, data=None, headers=None, timeout=None):
        class Resp:
            status_code = 500
            text = "Internal Server Error"

        return Resp()

    monkeypatch.setattr(sb.httpx, "post", fake_post)

    with pytest.raises(SPARQLError) as exc_info:
        execute_sparql("SELECT ?x WHERE { ?x a :Law . }")

    assert exc_info.value.status_code == 500


def test_execute_sparql_raises_sparql_error_on_network_failure(monkeypatch) -> None:
    """execute_sparql wraps connection errors in SPARQLError."""
    import services.common.sparql_builder as sb

    def fake_post(url, data=None, headers=None, timeout=None):
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(sb.httpx, "post", fake_post)

    with pytest.raises(SPARQLError) as exc_info:
        execute_sparql("SELECT ?x WHERE { ?x a :Law . }")

    assert exc_info.value.status_code == 0


def test_execute_sparql_returns_bindings_on_success(monkeypatch) -> None:
    """execute_sparql extracts the bindings list from a well-formed GraphDB response."""
    import services.common.sparql_builder as sb

    fake_bindings = [
        {"law": {"type": "uri", "value": "http://example.org/legalauditor#Law_KSA"}}
    ]

    def fake_post(url, data=None, headers=None, timeout=None):
        import json

        class Resp:
            status_code = 200

            def json(self_inner):
                return {"results": {"bindings": fake_bindings}}

        return Resp()

    monkeypatch.setattr(sb.httpx, "post", fake_post)

    result = execute_sparql("SELECT ?law WHERE { ?law a :Law . }")
    assert result == fake_bindings
