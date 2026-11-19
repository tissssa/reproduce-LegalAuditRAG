from __future__ import annotations

"""
Helpers to export article chunks from the ontology for indexing into RAG/vector.

This module reads Article individuals from the ontology, extracts their text,
jurisdiction, topic, status, and associated law IRI, and prepares payloads
usable by the RAG and vector services.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional

from rdflib import Graph, Namespace
from rdflib.namespace import RDF  # type: ignore[import-untyped]

from services.common.chunking import build_hierarchical_article_chunks
from services.common.legal_metadata import classify_legal_metadata
from services.common.models import LegalMetadata
from services.common.vector_config import EMBEDDING_VERSION

BASE_IRI = "http://example.org/legalauditor#"
NS = Namespace(BASE_IRI)


@dataclass
class ArticleChunk:
    id: str
    law_iri: str
    article_number: Optional[str]
    article_title: Optional[str]
    topic: Optional[str]
    jurisdiction: Optional[str]
    status: str
    paragraph_idx: Optional[int]
    text: str
    topics: List[str] = field(default_factory=list)
    source_uri: Optional[str] = None
    legal_metadata: LegalMetadata = field(default_factory=LegalMetadata)


def _local_name(uri: str) -> str:
    return uri.split("#")[-1] if "#" in uri else uri.rsplit("/", 1)[-1]


def _derive_law_iri(article_uri: str) -> Optional[str]:
    """
    Derive a Law IRI from an Article local name when explicit hasStatement
    links are absent. Example: Article_KSA_PDPL_2023_1 -> Law_KSA_PDPL_2023.
    """

    local = _local_name(article_uri)
    parts = local.split("_")
    if len(parts) < 3:
        return None
    # drop the "Article" prefix and the trailing article number
    law_local = "Law_" + "_".join(parts[1:-1])
    return f"{BASE_IRI}{law_local}"


def extract_article_chunks_from_ontology(ontology_path: Path) -> List[ArticleChunk]:
    """
    Parse the ontology file and return ArticleChunk objects for each Article.
    """

    graph = Graph()
    graph.parse(ontology_path.as_posix(), format="turtle")

    chunks: List[ArticleChunk] = []

    for article in graph.subjects(RDF.type, NS.Article):
        article_uri = str(article)
        text = None
        for lit in graph.objects(article, NS.textContent):
            text = str(lit)
            break
        if not text or not text.strip():
            continue

        jurisdiction = None
        for juris in graph.objects(article, NS.belongsToJurisdiction):
            jurisdiction = _local_name(str(juris))
            break

        topics_list: List[str] = [
            _local_name(str(t)) for t in graph.objects(article, NS.coversTopic)
        ]
        topic = topics_list[0] if topics_list else None

        law_iri: Optional[str] = None
        # Prefer explicit hasStatement relationship from Law to Article
        for law in graph.subjects(NS.hasStatement, article):
            law_iri = str(law)
            break
        if law_iri is None:
            law_iri = _derive_law_iri(article_uri)
        if law_iri is None:
            # Cannot associate article with a law, skip it.
            continue

        article_number = None
        local = _local_name(article_uri)
        parts = local.split("_")
        if parts:
            article_number = parts[-1]

        article_title = None
        for t in graph.objects(article, NS.title):
            article_title = str(t).strip()
            break

        status = "Active"
        for st in graph.objects(law_iri, NS.hasStatus):  # type: ignore[arg-type]
            status = _local_name(str(st))
            break

        metadata_payload: dict[str, str] = {}
        property_map = {
            "canonical_citation": NS.hasCanonicalCitation,
            "law_family": NS.hasLawFamily,
            "legal_instrument": NS.hasLegalInstrument,
            "article_or_section_number": NS.hasArticleOrSectionNumber,
            "legal_topic": NS.hasLegalTopic,
            "legal_function": NS.hasLegalFunction,
            "jurisdiction": NS.hasJurisdiction,
            "lifecycle_status": NS.hasLifecycleStatus,
            "metadata_source": NS.hasMetadataSource,
        }
        for field_name, predicate in property_map.items():
            value = next(graph.objects(article, predicate), None)
            if value is not None:
                metadata_payload[field_name] = str(value)
        confidence_value = next(graph.objects(article, NS.hasMetadataConfidence), None)
        try:
            metadata_confidence = float(str(confidence_value)) if confidence_value is not None else 0.0
        except ValueError:
            metadata_confidence = 0.0
        legal_metadata = LegalMetadata(
            canonical_citation=metadata_payload.get("canonical_citation"),
            jurisdiction=metadata_payload.get("jurisdiction") or jurisdiction,
            law_family=metadata_payload.get("law_family"),
            legal_instrument=metadata_payload.get("legal_instrument"),
            article_or_section_number=metadata_payload.get("article_or_section_number") or article_number,
            legal_topic=metadata_payload.get("legal_topic") or topic,
            legal_function=metadata_payload.get("legal_function"),
            lifecycle_status=metadata_payload.get("lifecycle_status") or status,
            metadata_confidence=metadata_confidence,
            metadata_source=metadata_payload.get("metadata_source"),
        )
        if legal_metadata.metadata_confidence <= 0.0:
            legal_metadata = classify_legal_metadata(
                title=article_title or "",
                text=text,
                law_hint=law_iri,
                jurisdiction_hint=jurisdiction,
                article_number_hint=article_number,
                topic_hint=topic,
                status_hint=status,
            )

        if not article_number:
            canonical_id = f"{law_iri}#{local}"
            chunk_text = text.strip()
            if article_title and not chunk_text.lower().startswith(article_title.lower()):
                chunk_text = f"{article_title}\n{chunk_text}".strip()
            chunks.append(
                ArticleChunk(
                    id=canonical_id,
                    law_iri=law_iri,
                    article_number=None,
                    article_title=article_title,
                    topic=topic,
                    jurisdiction=jurisdiction,
                    status=status,
                    paragraph_idx=0,
                    text=chunk_text,
                    topics=topics_list,
                    legal_metadata=legal_metadata,
                )
            )
            continue

        hierarchical = build_hierarchical_article_chunks(
            law_iri=law_iri,
            article_number=article_number,
            article_title=article_title or f"Article {article_number}",
            article_text=text.strip(),
            topic=topic or "DataPrivacy",
            jurisdiction=jurisdiction or "UNK",
            status=status,
        )
        for item in hierarchical:
            chunks.append(
                ArticleChunk(
                    id=str(item["id"]),
                    law_iri=str(item["law_iri"]),
                    article_number=str(item["article_number"]),
                    article_title=str(item.get("article_title") or ""),
                    topic=str(item.get("topic") or ""),
                    jurisdiction=str(item.get("jurisdiction") or ""),
                    status=str(item.get("status") or "Active"),
                    paragraph_idx=int(item.get("paragraph_idx") or 0),
                    text=str(item.get("text") or ""),
                    topics=topics_list,
                    legal_metadata=legal_metadata,
                )
            )

    return chunks


def build_rag_index_payload(chunks: Iterable[ArticleChunk]) -> dict:
    return {
        "chunks": [
            {
                "id": c.id,
                "law_iri": c.law_iri,
                "article_number": c.article_number,
                "article_title": c.article_title,
                "topic": c.topic,
                "topics": c.topics,
                "jurisdiction": c.jurisdiction,
                "status": c.status,
                "paragraph_idx": c.paragraph_idx,
                "text": c.text,
                "legal_metadata": c.legal_metadata.model_dump(mode="json"),
            }
            for c in chunks
        ]
    }


def build_vector_upsert_payloads(chunks: Iterable[ArticleChunk]) -> List[dict]:
    payloads: List[dict] = []
    for c in chunks:
        payloads.append(
            {
                "id": c.id,
                "text": c.text,
                "payload": {
                    "law_iri": c.law_iri,
                    "article_number": c.article_number,
                    "article_title": c.article_title,
                    "jurisdiction": c.jurisdiction,
                    "topic": c.topic,
                    "topics": c.topics,
                    "status": c.status,
                    "paragraph_idx": c.paragraph_idx,
                    "page_number": None,
                    "pageindex_node_id": f"{c.law_iri}#art-{c.article_number or ''}",
                    "source_uri": c.source_uri,
                    "embedding_version": EMBEDDING_VERSION,
                    "canonical_citation": c.legal_metadata.canonical_citation,
                    "metadata_jurisdiction": c.legal_metadata.jurisdiction,
                    "law_family": c.legal_metadata.law_family,
                    "legal_instrument": c.legal_metadata.legal_instrument,
                    "article_or_section_number": c.legal_metadata.article_or_section_number,
                    "legal_topic": c.legal_metadata.legal_topic,
                    "legal_function": c.legal_metadata.legal_function,
                    "lifecycle_status": c.legal_metadata.lifecycle_status,
                    "metadata_confidence": c.legal_metadata.metadata_confidence,
                    "metadata_source": c.legal_metadata.metadata_source,
                },
            }
        )
    return payloads


__all__ = [
    "ArticleChunk",
    "extract_article_chunks_from_ontology",
    "build_rag_index_payload",
    "build_vector_upsert_payloads",
]
