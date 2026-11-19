from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional

import httpx

from services.common.models import NLUResult
from services.common.ontology_config import BASE_IRI, JURISDICTIONS, TOPICS

logger = logging.getLogger(__name__)

GRAPHDB_URL = os.getenv("GRAPHDB_URL", "http://localhost:7200")
GRAPHDB_REPOSITORY_ID = os.getenv("GRAPHDB_REPOSITORY_ID", "legal-auditor")
GRAPHDB_TIMEOUT_SECONDS = float(os.getenv("GRAPHDB_TIMEOUT_SECONDS", "10.0"))
STATUS_GRAPH_IRI = os.getenv(
    "REASONER_STATUS_GRAPH_IRI",
    "http://example.org/legalauditor/statusGraph",
)


def _literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


class SPARQLError(Exception):
    """Raised when GraphDB returns a non-200 response or is unreachable."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(f"SPARQL error {status_code}: {message}")


def build_candidate_query(
    nlu: NLUResult,
    status_filter: Optional[List[str]] = None,
    topics: Optional[List[str]] = None,
) -> str:
    """
    Build a SPARQL SELECT query for candidate law and article IRIs.

    Filters are applied only when present:
    - Jurisdiction: restricts to a single jurisdiction
    - Topic: single topic adds one clause; multiple topics produce UNION
    - Status: queries both the default graph and the named status graph
      (so results are correct whether or not Phase 1 priming has run)

    ``?law`` results exclude Article subclass instances so that only top-level
    Law/PublicLaw/Regulation individuals appear as law candidates.
    Article IRIs are surfaced via an OPTIONAL ``hasStatement`` clause.
    """
    if status_filter is None:
        status_filter = ["Active"]

    # Resolve topics: caller may pass explicit list; fall back to nlu.topic
    if topics is None and nlu.topic:
        topics = [nlu.topic]

    raw_article_number = (nlu.constraints or {}).get("article_number")
    article_number = (
        raw_article_number.strip()
        if isinstance(raw_article_number, str) and raw_article_number.strip()
        else None
    )

    where_parts: List[str] = [
        "  ?law a :Law .",
        "  FILTER NOT EXISTS { ?law a :Article . }",
    ]

    # Jurisdiction filter
    jur = nlu.jurisdiction
    if jur and jur in JURISDICTIONS:
        where_parts.append(f"  ?law :belongsToJurisdiction :{jur} .")

    # Topic filter — single topic or UNION for multiple
    if topics:
        valid_topics = [t for t in topics if t in TOPICS]
        if len(valid_topics) == 1:
            where_parts.append(f"  ?law :coversTopic :{valid_topics[0]} .")
        elif len(valid_topics) > 1:
            clauses = "\n    UNION\n".join(
                f"    {{ ?law :coversTopic :{t} . }}" for t in valid_topics
            )
            where_parts.append(f"  {{\n{clauses}\n  }}")

    # Status filter — UNION across default graph and named status graph
    if status_filter:
        status_clauses = "\n    UNION\n".join(
            f"    {{ ?law :hasStatus :{s} . }}\n"
            f"    UNION\n"
            f"    {{ GRAPH <{STATUS_GRAPH_IRI}> {{ ?law :hasStatus :{s} . }} }}"
            for s in status_filter
        )
        # Wrap multi-status entries in their own UNION group
        if len(status_filter) == 1:
            s = status_filter[0]
            status_block = (
                f"  {{\n"
                f"    {{ ?law :hasStatus :{s} . }}\n"
                f"    UNION\n"
                f"    {{ GRAPH <{STATUS_GRAPH_IRI}> {{ ?law :hasStatus :{s} . }} }}\n"
                f"  }}"
            )
        else:
            parts = []
            for s in status_filter:
                parts.append(
                    f"    {{ ?law :hasStatus :{s} . }}\n"
                    f"    UNION\n"
                    f"    {{ GRAPH <{STATUS_GRAPH_IRI}> {{ ?law :hasStatus :{s} . }} }}"
                )
            inner = "\n    UNION\n".join(parts)
            status_block = f"  {{\n{inner}\n  }}"
        where_parts.append(status_block)

    article_clause = (
        "    ?law :hasStatement ?article .\n"
        "    ?article a :Article .\n"
        "    OPTIONAL { ?article :articleNumber ?declaredArticleNum . }\n"
        '    BIND(COALESCE(STR(?declaredArticleNum), REPLACE(STR(?article), ".*_", "")) AS ?articleNum)\n'
    )
    if article_number:
        where_parts.append(
            "  {\n"
            f"{article_clause}"
            f'    FILTER(STR(?articleNum) = "{_literal(article_number)}")\n'
            "  }"
        )
    else:
        where_parts.append(
            "  OPTIONAL {\n"
            f"{article_clause}"
            "  }"
        )

    where_body = "\n".join(where_parts)

    return (
        f"PREFIX : <{BASE_IRI}>\n"
        f"PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n\n"
        f"SELECT DISTINCT ?law ?article ?articleNum\n"
        f"WHERE {{\n"
        f"{where_body}\n"
        f"}}"
    )


def execute_sparql(query: str) -> List[Dict]:
    """
    POST a SPARQL SELECT query to GraphDB and return the raw bindings list.

    Raises ``SPARQLError`` on network failure or non-200 HTTP status.
    The caller is responsible for catching ``SPARQLError`` and deciding
    whether to fall through (network error) or block (semantic empty result).
    """
    url = f"{GRAPHDB_URL.rstrip('/')}/repositories/{GRAPHDB_REPOSITORY_ID}"
    try:
        resp = httpx.post(
            url,
            data={"query": query},
            headers={"Accept": "application/sparql-results+json"},
            timeout=GRAPHDB_TIMEOUT_SECONDS,
        )
    except Exception as exc:
        logger.error("Failed to contact GraphDB at %s: %s", url, exc)
        raise SPARQLError(0, str(exc)) from exc

    if resp.status_code != 200:
        raise SPARQLError(resp.status_code, resp.text[:500])

    try:
        data = resp.json()
    except Exception as exc:
        raise SPARQLError(200, f"Invalid JSON response: {exc}") from exc

    return data.get("results", {}).get("bindings", [])


def parse_sparql_result(bindings: List[Dict]) -> Dict:
    """
    Extract categorised IRI sets from raw SPARQL bindings.

    All article numbers are returned as strings (e.g. ``"164.312"``, ``"5"``).
    ``excluded_iris`` is always empty here — the gateway populates it after
    intersecting with the live reasoner status map.
    """
    law_iris: List[str] = []
    article_iris: List[str] = []
    article_numbers: List[str] = []
    seen_laws: set = set()
    seen_articles: set = set()
    seen_nums: set = set()

    for binding in bindings:
        law_val = binding.get("law", {})
        law_iri = law_val.get("value", "") if isinstance(law_val, dict) else ""
        if law_iri and law_iri not in seen_laws:
            seen_laws.add(law_iri)
            law_iris.append(law_iri)

        article_val = binding.get("article", {})
        article_iri = article_val.get("value", "") if isinstance(article_val, dict) else ""
        if article_iri and article_iri not in seen_articles:
            seen_articles.add(article_iri)
            article_iris.append(article_iri)

        num_val = binding.get("articleNum", {})
        num = num_val.get("value", "") if isinstance(num_val, dict) else ""
        if num and num not in seen_nums:
            seen_nums.add(num)
            article_numbers.append(num)

    return {
        "approved_law_iris": law_iris,
        "approved_article_iris": article_iris,
        "approved_article_numbers": article_numbers,
        "excluded_iris": [],  # populated by gateway after reasoner intersection
    }


__all__ = [
    "SPARQLError",
    "build_candidate_query",
    "execute_sparql",
    "parse_sparql_result",
]
