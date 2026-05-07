from __future__ import annotations

from services.common.law_resolution import resolve_law_iris_from_query
from services.common.ontology_config import law_iri


def test_resolve_pdpl_law_iri_for_ksa() -> None:
    query = "List the content of Article 1 from the Personal Data Protection Law of Saudi Arabia."
    iris = resolve_law_iris_from_query(query, jurisdiction="KSA")

    expected = law_iri("KSA", "PDPL_2023")
    assert expected in iris


def test_resolve_pdpl_law_iri_without_explicit_jurisdiction() -> None:
    query = "Under the Personal Data Protection Law, what does Article 1 say?"
    iris = resolve_law_iris_from_query(query, jurisdiction=None)

    expected = law_iri("KSA", "PDPL_2023")
    assert expected in iris

