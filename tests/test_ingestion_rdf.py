from __future__ import annotations

from pathlib import Path

from rdflib import RDF, Graph, Literal, Namespace, URIRef  # type: ignore[import-untyped]

from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw
from services.common.ingestion_rdf import build_law_graph, merge_law_graph_into_ontology
from services.common.ontology_config import (
    BASE_IRI,
    JURISDICTIONS,
    TOPICS,
)


def test_build_law_graph_uses_expected_iris_and_types() -> None:
    law = ExtractedLaw(
        country_code="KSA",
        law_id="PDPL",
        title="Personal Data Protection Law",
        articles=[
            ExtractedArticle(
                country_code="KSA",
                law_id="PDPL",
                article_number="1",
                title="Article 1",
                text="Rules about personal data.",
                topics=["DataPrivacy"],
            )
        ],
        lifecycle_status="Superseded",
        superseded_by_law_ids=["HITECH_2009"],
    )

    g = build_law_graph([law])

    # All subjects should be in the ontology namespace.
    for subj in set(g.subjects()):
        assert str(subj).startswith(BASE_IRI)

    # Law and article types should use the ontology classes.
    law_types = {
        str(o)
        for o in g.objects(
            subject=None, predicate=RDF.type  # type: ignore[arg-type]
        )
    }
    assert f"{BASE_IRI}Law" in law_types
    assert f"{BASE_IRI}Article" in law_types

    # Jurisdiction and topic IRIs should appear in the graph.
    ksa_iri = JURISDICTIONS["KSA"].iri
    dp_iri = TOPICS["DataPrivacy"].iri

    assert any(str(o) == ksa_iri for o in g.objects())
    assert any(str(o) == dp_iri for o in g.objects())

    onto = Namespace(BASE_IRI)
    article_uri = URIRef(f"{BASE_IRI}Article_KSA_PDPL_1")
    assert (article_uri, onto.articleNumber, Literal("1")) in g


def test_build_law_graph_marks_known_inactive_eval_laws() -> None:
    onto = Namespace(BASE_IRI)
    hipaa_1996 = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="201",
                title="Section 201",
                text="Original HIPAA 1996 text.",
                topics=["HealthPrivacy"],
            )
        ],
        lifecycle_status="Superseded",
        superseded_by_law_ids=["HITECH_2009"],
    )
    test_privacy = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_TEST_PRIVACY_2021",
        title="HIPAA Test Privacy 2021",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_TEST_PRIVACY_2021",
                article_number="1",
                title="Expired HIPAA Test Privacy Provision",
                text="Expired HIPAA test privacy provisions.",
                topics=["HealthPrivacy"],
            )
        ],
        expiry_date="2024-12-31",
    )

    g = build_law_graph([hipaa_1996, test_privacy])

    hipaa_iri = URIRef(f"{BASE_IRI}Law_US_HIPAA_HIPAA_1996")
    hitech_iri = URIRef(f"{BASE_IRI}Law_US_HIPAA_HITECH_2009")
    test_iri = URIRef(f"{BASE_IRI}Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021")

    assert (hipaa_iri, onto.hasStatus, onto.Superseded) in g
    assert (hipaa_iri, onto.isSupersededBy, hitech_iri) in g
    assert (test_iri, onto.hasStatus, onto.Deprecated) in g


def test_merge_law_graph_into_ontology_creates_new_individuals(tmp_path) -> None:
    # Copy the project ontology into a temp location to avoid modifying the
    # real ontology file during tests.
    project_root = Path(__file__).resolve().parents[1]
    source_ontology = project_root / "LegalRuleOntology.ttl"
    tmp_ontology = tmp_path / "LegalRuleOntology.ttl"
    tmp_ontology.write_text(source_ontology.read_text(encoding="utf-8"), encoding="utf-8")

    law = ExtractedLaw(
        country_code="KSA",
        law_id="INGEST_TEST",
        title="Ingested Test Law",
        articles=[
            ExtractedArticle(
                country_code="KSA",
                law_id="INGEST_TEST",
                article_number="1",
                title="Article 1",
                text="Test article text.",
                topics=["DataPrivacy"],
            )
        ],
        effective_date="2025-01-01",
    )

    law_graph = build_law_graph([law])
    merge_law_graph_into_ontology(tmp_ontology, law_graph)

    # Reload the merged ontology and ensure the new law/article IRIs are present.
    g = Graph()
    g.parse(tmp_ontology.as_posix(), format="turtle")

    law_iris = {str(s) for s in g.subjects(RDF.type, None)}
    assert any("INGEST_TEST" in iri for iri in law_iris)
