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


def test_resolve_hitech_law_iri_for_hitech_query() -> None:
    query = "What does HITECH Section 13402 require for breach notification?"
    iris = resolve_law_iris_from_query(query, jurisdiction="US_HIPAA")

    assert law_iri("US_HIPAA", "HITECH_2009") in iris
    assert law_iri("US_HIPAA", "HIPAA_1996") not in iris


def test_resolve_original_hipaa_law_iri_for_hipaa_query() -> None:
    query = "What did HIPAA 1996 require for insurance portability?"
    iris = resolve_law_iris_from_query(query, jurisdiction="US_HIPAA")

    assert law_iri("US_HIPAA", "HIPAA_1996") in iris
