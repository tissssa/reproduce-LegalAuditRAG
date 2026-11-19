from __future__ import annotations

import logging
import os
import re
from typing import List, Optional

import numpy as np
import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field

from services.common import (
    ChunkProvenance,
    LegalMetadata,
    ReasonerStatus,
    RAGChunk,
    RAGRetrievalRequest,
    RAGRetrievalResponse,
)
from services.common.legal_metadata import classify_legal_metadata, metadata_from_payload, reload_profiles
from services.common.vector_config import EMBEDDING_VERSION

logger = logging.getLogger(__name__)

try:  # Optional FAISS integration
    import faiss  # type: ignore[import-untyped]
except Exception:  # pragma: no cover - optional dependency
    faiss = None  # type: ignore[assignment]

VECTOR_SERVICE_URL = os.getenv("VECTOR_URL", "http://localhost:8008")
USE_VECTOR_RAG = os.getenv("USE_VECTOR_RAG", "true").lower() == "true"
STATUS_FALLBACK_ALLOW_UNKNOWN = (
    os.getenv("STATUS_FALLBACK_ALLOW_UNKNOWN", "false").lower() == "true"
)


class IndexChunk(BaseModel):
    """Chunk to be indexed by the RAG service."""

    id: str = Field(..., description="Stable identifier for the chunk.")
    law_iri: str = Field(..., description="IRI of the law this chunk belongs to.")
    article_number: Optional[str] = Field(
        None, description="Article or section identifier within the law."
    )
    article_title: Optional[str] = Field(
        None,
        description="Article heading/title used to anchor subchunks.",
    )
    topic: Optional[str] = Field(
        None,
        description="Ontology topic for this chunk (e.g. 'DataPrivacy').",
    )
    topics: List[str] = Field(
        default_factory=list,
        description="All ontology topics for this chunk.",
    )
    jurisdiction: Optional[str] = Field(
        None,
        description="Jurisdiction label (e.g. 'KSA', 'EU', 'ALL').",
    )
    status: str = Field(
        "Active",
        description="Lifecycle status for the law or article ('Active', 'Superseded', etc.).",
    )
    paragraph_idx: Optional[int] = Field(
        None,
        description="Paragraph index for hierarchical subchunks (0 = full article chunk).",
    )
    legal_metadata: LegalMetadata = Field(
        default_factory=LegalMetadata,
        description="Structured law-agnostic metadata for this indexed chunk.",
    )
    text: str = Field(..., description="Plaintext content of the chunk.")


class IndexRequest(BaseModel):
    """Request payload for indexing a batch of chunks."""

    chunks: List[IndexChunk] = Field(
        default_factory=list,
        description="Chunks to index for later retrieval.",
    )


class DeleteByLawIrisRequest(BaseModel):
    law_iris: List[str] = Field(
        default_factory=list,
        description="Law IRIs whose chunks should be deleted from in-process index.",
    )


class RAGIndex:
    """
    Lightweight vector index backed by FAISS when available.

    - Embeddings use a simple hashed bag-of-words representation.
    - When `faiss` is not installed, a NumPy-based brute-force search is used.
    """

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self.chunks: List[IndexChunk] = []
        self._vectors = np.zeros((0, dim), dtype="float32")
        self._index = None

    @staticmethod
    def chunk_text(text: str, max_tokens: int = 256) -> List[str]:
        """
        Split a document into contiguous chunks of at most `max_tokens` tokens.

        Tokens are approximated by whitespace-separated words for simplicity.
        """

        tokens = text.split()
        if not tokens:
            return []
        chunks: List[str] = []
        for i in range(0, len(tokens), max_tokens):
            chunk_tokens = tokens[i : i + max_tokens]
            chunks.append(" ".join(chunk_tokens))
        return chunks

    def _embed(self, text: str) -> np.ndarray:
        """
        Compute a deterministic fixed-size embedding for the given text.

        This uses a hashed bag-of-words representation. It is not meant to be
        semantically rich, but it is fully local and fast, which keeps tests
        deterministic and avoids external model dependencies.
        """

        vec = np.zeros(self.dim, dtype="float32")
        for token in re.findall(r"\w+", text.lower()):
            h = hash(token) % self.dim
            vec[h] += 1.0

        norm = np.linalg.norm(vec)
        if norm > 0:
            vec /= norm
        return vec

    def add_chunks(self, chunks: List[IndexChunk]) -> None:
        """Add chunks to the index and mark the FAISS index as dirty.

        Chunks with an ``id`` that already exists are replaced (upsert
        semantics) so that re-ingestion does not create duplicates.
        """

        if not chunks:
            return

        # Build a set of existing IDs for fast lookup.
        existing_ids: dict[str, int] = {}
        for idx, c in enumerate(self.chunks):
            if c.id:
                existing_ids[c.id] = idx

        new_chunks: List[IndexChunk] = []
        for c in chunks:
            if c.id and c.id in existing_ids:
                # Replace existing chunk in-place.
                old_idx = existing_ids[c.id]
                self.chunks[old_idx] = c
                self._vectors[old_idx] = self._embed(c.text)
            else:
                new_chunks.append(c)
                if c.id:
                    existing_ids[c.id] = len(self.chunks) + len(new_chunks) - 1

        if new_chunks:
            self.chunks.extend(new_chunks)
            new_vectors = np.stack([self._embed(c.text) for c in new_chunks])
            if self._vectors.size == 0:
                self._vectors = new_vectors
            else:
                self._vectors = np.vstack([self._vectors, new_vectors])

        self._index = None

    def remove_by_law_iris(self, law_iris: List[str]) -> int:
        """
        Remove all chunks belonging to the provided law IRIs.
        """

        if not law_iris or not self.chunks:
            return 0

        target = set(law_iris)
        keep_chunks = [c for c in self.chunks if c.law_iri not in target]
        deleted = len(self.chunks) - len(keep_chunks)
        if deleted <= 0:
            return 0

        self.chunks = keep_chunks
        if self.chunks:
            self._vectors = np.stack([self._embed(c.text) for c in self.chunks])
        else:
            self._vectors = np.zeros((0, self.dim), dtype="float32")
        self._index = None
        return deleted

    def _ensure_index(self) -> None:
        """Build the FAISS index if available and if not already built."""

        if self._index is not None:
            return
        if self._vectors.shape[0] == 0:
            return

        if faiss is not None:
            index = faiss.IndexFlatIP(self.dim)  # type: ignore[attr-defined]
            index.add(self._vectors)  # type: ignore[call-arg]
            self._index = index
        else:
            # Fallback marker to signal that brute-force search should be used
            self._index = "numpy"

    def _filter_indices(
        self,
        topic: Optional[str],
        jurisdiction: Optional[str],
        law_iris: Optional[List[str]] = None,
        article_number: Optional[str] = None,
        status_map: Optional[dict[str, str]] = None,
    ) -> List[int]:
        """
        Return indices of chunks that satisfy ontology-based filters:
        - status == 'Active' (using live status map when provided)
        - topic matches (if provided)
        - jurisdiction matches (if provided), with 'ALL' treated as wildcard.
        """

        indices: List[int] = []
        law_iris_set = set(law_iris) if law_iris else None
        status_map = status_map or {}
        for idx, chunk in enumerate(self.chunks):
            effective_status = status_map.get(chunk.law_iri, chunk.status)
            if effective_status != "Active":
                if effective_status is None and STATUS_FALLBACK_ALLOW_UNKNOWN:
                    pass
                else:
                    continue
            if topic and topic != "UnknownTopic":
                chunk_topics = chunk.topics or ([chunk.topic] if chunk.topic else [])
                if chunk_topics and topic not in chunk_topics:
                    continue
            if jurisdiction and chunk.jurisdiction:
                if chunk.jurisdiction not in {jurisdiction, "ALL"}:
                    continue
            if law_iris_set is not None and chunk.law_iri not in law_iris_set:
                continue
            if article_number and chunk.article_number:
                if chunk.article_number != article_number:
                    continue
            indices.append(idx)
        return indices

    def search(
        self,
        query: Optional[str],
        topic: Optional[str],
        jurisdiction: Optional[str],
        k: int = 10,
        law_iris: Optional[List[str]] = None,
        article_number: Optional[str] = None,
        status_map: Optional[dict[str, str]] = None,
    ) -> List[IndexChunk]:
        """
        Retrieve up to `k` chunks, filtered by ontology and ordered by similarity.

        When no `query` is provided, this falls back to returning filtered chunks
        in index order.
        """

        if not self.chunks:
            return []

        allowed_indices = self._filter_indices(
            topic=topic,
            jurisdiction=jurisdiction,
            law_iris=law_iris,
            article_number=article_number,
            status_map=status_map,
        )
        if not allowed_indices:
            return []

        if not query:
            return [self.chunks[i] for i in allowed_indices[:k]]

        self._ensure_index()
        q_vec = self._embed(query).reshape(1, -1)

        if faiss is not None and self._index is not None and self._index != "numpy":
            distances, indices = self._index.search(q_vec, len(self.chunks))  # type: ignore[assignment]
            ranked = [int(i) for i in indices[0]]
        else:
            scores = self._vectors.dot(q_vec.T).ravel()
            ranked = list(np.argsort(scores)[::-1])

        selected: List[IndexChunk] = []
        for idx in ranked:
            if idx in allowed_indices:
                selected.append(self.chunks[idx])
                if len(selected) >= k:
                    break

        return selected


rag_index = RAGIndex()

app = FastAPI(
    title="Legal Auditor RAG Service",
    version="0.1.0",
    description=(
        "Retrieval-Augmented Generation (RAG) service responsible for chunking, "
        "indexing and ontology-based retrieval of legal text snippets."
    ),
)


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> dict:
    """Reload dynamic law-profile metadata helpers."""

    reload_profiles()
    return {"status": "ok", "profiles": "reloaded"}


@app.get("/health")
def health() -> dict:
    """Simple health check endpoint."""

    data = {"status": "ok", "indexed_chunks": len(rag_index.chunks)}
    if USE_VECTOR_RAG:
        data["vector_service_url"] = VECTOR_SERVICE_URL
        data["embedding_version"] = EMBEDDING_VERSION
    return data


@app.post("/index")
def index_chunks(request: IndexRequest) -> dict:
    """
    Index a batch of chunks for later retrieval.

    This endpoint is intentionally minimal; in a full system it would be fed by
    a document ingestion pipeline aligned with the ontology.
    """

    before = len(rag_index.chunks)
    rag_index.add_chunks(request.chunks)
    after = len(rag_index.chunks)
    return {"indexed_chunks": after, "new_chunks": after - before}


@app.post("/delete_by_law_iris")
def delete_by_law_iris(request: DeleteByLawIrisRequest) -> dict:
    """
    Delete chunks by law IRI from in-process RAG index.
    """

    law_iris = [iri.strip() for iri in request.law_iris if iri and iri.strip()]
    deleted = rag_index.remove_by_law_iris(law_iris)
    return {"deleted_chunks": deleted, "remaining_chunks": len(rag_index.chunks)}


@app.post("/retrieve", response_model=RAGRetrievalResponse)
def retrieve(request: RAGRetrievalRequest) -> RAGRetrievalResponse:
    """
    Retrieve relevant chunks for the given topic and jurisdiction.

    The optional `query` field can be used to refine retrieval with lexical
    similarity; otherwise only ontology-based filters are applied.
    """

    status_map = {s.law_iri: s.status for s in request.law_statuses} if request.law_statuses else {}

    # When USE_VECTOR_RAG is enabled, delegate retrieval to the vector-service
    # so that we use the shared `laws` collection populated at ingestion time.
    if USE_VECTOR_RAG:
        topic_filter = request.topic
        if topic_filter in (None, "UnknownTopic"):
            topic_filter = None

        allowed_law_iris: Optional[List[str]] = None
        if status_map:
            allowed = {iri for iri, status in status_map.items() if status == "Active"}
            if request.law_iris:
                allowed &= set(request.law_iris)
            if request.law_iris and not allowed:
                return RAGRetrievalResponse(chunks=[])
            allowed_law_iris = list(allowed) if allowed else None
        elif request.law_iris:
            allowed_law_iris = list(request.law_iris)

        filters: dict = {"embedding_version": EMBEDDING_VERSION}
        if not request.disable_ontology_filters:
            filters.update(
                {
                    "jurisdiction": request.jurisdiction,
                    "status": "Active",
                    "article_number": request.article_number,
                }
            )
            if topic_filter:
                filters["topic"] = topic_filter
            if allowed_law_iris:
                filters["law_iris"] = allowed_law_iris
            elif request.law_iris:
                filters["law_iris"] = request.law_iris

        body = {
            "query": request.query or "",
            "top_k": request.max_chunks,
            "filters": filters,
        }

        try:
            resp = httpx.post(
                f"{VECTOR_SERVICE_URL.rstrip('/')}/search",
                json=body,
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.error("RAG retrieval failed contacting vector-service: %s", exc)
            return RAGRetrievalResponse(chunks=[])

        if resp.status_code != 200:
            logger.error(
                "Vector-service /search error %s: %s", resp.status_code, resp.text
            )
            return RAGRetrievalResponse(chunks=[])

        data = resp.json()
        hits = data.get("hits", [])

        rag_chunks: List[RAGChunk] = []
        for hit in hits:
            payload = hit.get("payload") or {}
            law_iri = payload.get("law_iri")
            article_number = payload.get("article_number")
            source_uri = payload.get("source_uri")
            text = payload.get("text") or ""

            if not law_iri or not text:
                continue

            provenance = ChunkProvenance(
                law_iri=law_iri,
                article_number=article_number,
                source_uri=source_uri,
                legal_metadata=metadata_from_payload(payload),
            )
            rag_chunks.append(
                RAGChunk(
                    id=hit.get("id", ""),
                    text=text,
                    provenance=provenance,
                )
            )

        return RAGRetrievalResponse(chunks=rag_chunks)

    if not USE_VECTOR_RAG:
        raise RuntimeError("USE_VECTOR_RAG must be enabled to use the Qdrant backend.")

    # Legacy in-process RAG index path (disabled).
    chunks = rag_index.search(
        query=request.query,
        topic=request.topic,
        jurisdiction=request.jurisdiction,
        k=request.max_chunks,
        law_iris=request.law_iris,
        article_number=request.article_number,
        status_map=status_map or None,
    )

    rag_chunks: List[RAGChunk] = []
    for chunk in chunks:
        provenance = ChunkProvenance(
            law_iri=chunk.law_iri,
            article_number=chunk.article_number,
            source_uri=None,
            legal_metadata=chunk.legal_metadata or classify_legal_metadata(
                title=chunk.article_title or "",
                text=chunk.text,
                law_hint=chunk.law_iri,
                jurisdiction_hint=chunk.jurisdiction,
                article_number_hint=chunk.article_number,
                topic_hint=chunk.topic,
                status_hint=chunk.status,
            ),
        )
        rag_chunks.append(
            RAGChunk(
                id=chunk.id,
                text=chunk.text,
                provenance=provenance,
            )
        )

    return RAGRetrievalResponse(chunks=rag_chunks)


__all__ = [
    "app",
    "rag_index",
    "RAGIndex",
    "IndexChunk",
    "IndexRequest",
]
