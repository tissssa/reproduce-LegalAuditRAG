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
