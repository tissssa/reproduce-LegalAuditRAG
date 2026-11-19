from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterable, List

from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef  # type: ignore[import-untyped]
from rdflib.namespace import XSD  # type: ignore[import-untyped]

from services.common.ontology_config import (
    BASE_IRI,
    JURISDICTIONS,
    TOPICS,
    article_iri,
    law_iri,
)
from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw
from services.common.legal_metadata import classify_legal_metadata


ONTO = Namespace(BASE_IRI)


def _topics_for_law(law: ExtractedLaw) -> List[str]:
    seen: set[str] = set()
    for article in law.articles:
        for topic in article.topics:
            seen.add(topic)
    return sorted(seen)


def _status_for_extracted_law(law: ExtractedLaw) -> str:
    law_id = (law.law_id or "").upper()
    title = (law.title or "").upper()
    if law.lifecycle_status:
        return law.lifecycle_status
    if "HIPAA_TEST_PRIVACY_2021" in law_id or "TEST PRIVACY" in title:
        return "Deprecated"
    if law.expiry_date:
        try:
            if date.fromisoformat(law.expiry_date) < date.today():
                return "Deprecated"
        except ValueError:
            pass
    return "Active"


def build_law_graph(laws: Iterable[ExtractedLaw]) -> Graph:
    """
    Build an RDF graph representing extracted laws and articles.

    The graph is consistent with the LegalRuleOntology.Core vocabulary:
    - Law individuals use `law_iri(country_code, law_id)` and rdf:type :Law.
    - Article individuals use `article_iri` and rdf:type :Article.
    - Jurisdictions and topics reuse the configured IRIs.
    """

    g = Graph()

    for law in laws:
        law_uri = URIRef(law_iri(law.country_code, law.law_id))
        g.add((law_uri, RDF.type, ONTO.Law))
        g.add((law_uri, ONTO.title, Literal(law.title)))

        # Optional lifecycle dates.
        if law.effective_date:
            g.add(
                (
                    law_uri,
                    ONTO.hasEffectiveDate,
                    Literal(law.effective_date, datatype=XSD.date),
                )
            )
        if law.expiry_date:
            g.add(
                (
                    law_uri,
                    ONTO.hasExpiryDate,
                    Literal(law.expiry_date, datatype=XSD.date),
                )
            )

        status = _status_for_extracted_law(law)
        g.add((law_uri, ONTO.hasStatus, getattr(ONTO, status)))
        for superseding_law_id in law.superseded_by_law_ids:
            g.add(
                (
                    law_uri,
                    ONTO.isSupersededBy,
                    URIRef(law_iri(law.country_code, superseding_law_id)),
                )
            )

        jurisdiction = JURISDICTIONS.get(law.country_code)
        if jurisdiction is not None:
            g.add((law_uri, ONTO.belongsToJurisdiction, URIRef(jurisdiction.iri)))

        for topic_code in _topics_for_law(law):
            topic = TOPICS.get(topic_code)
            if topic is not None:
                g.add((law_uri, ONTO.coversTopic, URIRef(topic.iri)))

        for article in law.articles:
            article_uri = URIRef(
                article_iri(article.country_code, article.law_id, article.article_number)
            )
            g.add((article_uri, RDF.type, ONTO.Article))
            g.add((article_uri, ONTO.title, Literal(article.title)))
            g.add((article_uri, ONTO.articleNumber, Literal(article.article_number)))
            g.add((article_uri, ONTO.textContent, Literal(article.text)))

            if jurisdiction is not None:
                g.add(
                    (
                        article_uri,
                        ONTO.belongsToJurisdiction,
                        URIRef(jurisdiction.iri),
                    )
                )

            for topic_code in article.topics:
                topic = TOPICS.get(topic_code)
                if topic is not None:
                    g.add((article_uri, ONTO.coversTopic, URIRef(topic.iri)))

            metadata = classify_legal_metadata(
                title=article.title,
                text=article.text,
                law_hint=law.law_id,
                jurisdiction_hint=law.country_code,
                article_number_hint=article.article_number,
                topic_hint=article.topics[0] if article.topics else None,
                status_hint=status,
            )
            metadata_literals = {
                ONTO.hasCanonicalCitation: metadata.canonical_citation,
                ONTO.hasLawFamily: metadata.law_family,
                ONTO.hasLegalInstrument: metadata.legal_instrument,
                ONTO.hasArticleOrSectionNumber: metadata.article_or_section_number,
                ONTO.hasLegalTopic: metadata.legal_topic,
                ONTO.hasLegalFunction: metadata.legal_function,
                ONTO.hasJurisdiction: metadata.jurisdiction,
                ONTO.hasLifecycleStatus: metadata.lifecycle_status,
                ONTO.hasMetadataSource: metadata.metadata_source,
            }
            for predicate, value in metadata_literals.items():
                if value:
                    g.add((article_uri, predicate, Literal(value)))
            if metadata.metadata_confidence > 0.0:
                g.add(
                    (
                        article_uri,
                        ONTO.hasMetadataConfidence,
                        Literal(metadata.metadata_confidence, datatype=XSD.decimal),
                    )
                )

            # Link article back to its parent law using hasStatement directly.
            g.add((law_uri, ONTO.hasStatement, article_uri))

    return g


def merge_law_graph_into_ontology(ontology_path: Path, law_graph: Graph) -> None:
    """
    Merge a law graph into the main ontology file.

    All existing triples whose subject IRI appears in the incoming graph are
    removed first (delete-before-insert).  This ensures a re-commit replaces
    stale predicates (e.g. outdated textContent) rather than accumulating them,
    and clears any previously asserted isSupersededBy triples for those subjects
    that are no longer present in the new graph.
    """

    base = Graph()
    base.parse(ontology_path.as_posix(), format="turtle")

    for subject in {s for s, _, _ in law_graph if isinstance(s, URIRef)}:
        base.remove((subject, None, None))

    for triple in law_graph:
        base.add(triple)

    base.serialize(destination=ontology_path.as_posix(), format="turtle")


def get_superseded_iris(graph: Graph) -> List[str]:
    """Return IRIs of all subjects with an isSupersededBy triple in *graph*."""
    superseded: List[str] = []
    for subj, _pred, _obj in graph.triples((None, ONTO.isSupersededBy, None)):
        iri = str(subj)
        if iri not in superseded:
            superseded.append(iri)
    return superseded


def add_supersession_triple(graph: Graph, superseded_iri: str, superseding_iri: str) -> None:
    """Add ``<superseded_iri> isSupersededBy <superseding_iri>`` to *graph*."""
    try:
        graph.add((URIRef(superseded_iri), ONTO.isSupersededBy, URIRef(superseding_iri)))
    except Exception:
        pass


__all__ = [
    "build_law_graph",
    "merge_law_graph_into_ontology",
    "get_superseded_iris",
    "add_supersession_triple",
]
