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
