from __future__ import annotations

import os
from typing import Dict

import httpx
from rdflib import Graph  # type: ignore[import-untyped]


INGESTION_GRAPH_IRI = os.getenv(
    "INGESTION_GRAPH_IRI",
    "http://example.org/legalauditor/ingestionGraph",
)


def law_graph_to_sparql(graph: Graph, graph_iri: str = INGESTION_GRAPH_IRI) -> str:
  """
  Convert a law graph into a SPARQL INSERT DATA statement for a named graph.
  """

  lines = [
    "INSERT DATA {",
    f"  GRAPH <{graph_iri}> {{",
  ]

  for s, p, o in graph:
    lines.append(f"    {s.n3()} {p.n3()} {o.n3()} .")

  lines.append("  }")
  lines.append("}")
  return "\n".join(lines)


def push_law_graph_to_graphdb(
  graph: Graph,
  graphdb_url: str,
  repository_id: str,
  graph_iri: str = INGESTION_GRAPH_IRI,
  timeout_seconds: float = 30.0,
) -> Dict[str, object]:
  """
  Push the given law graph into GraphDB using SPARQL Update.

  Returns a small result payload describing the HTTP call outcome.
  """

  sparql = law_graph_to_sparql(graph, graph_iri=graph_iri)
  url = f"{graphdb_url.rstrip('/')}/repositories/{repository_id}/statements"

  response = httpx.post(
    url,
    data=sparql.encode("utf-8"),
    headers={"Content-Type": "application/sparql-update"},
    timeout=timeout_seconds,
  )

  return {
    "url": url,
    "status_code": response.status_code,
    "ok": response.status_code in (200, 204),
  }


__all__ = ["law_graph_to_sparql", "push_law_graph_to_graphdb", "INGESTION_GRAPH_IRI"]
