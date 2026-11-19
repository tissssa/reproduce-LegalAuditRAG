from __future__ import annotations

import logging
import hashlib
import math
import os
import re
import uuid
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common.legal_metadata import (
    normalize_jurisdiction as _profile_normalize_jurisdiction,
    reload_profiles,
)
from services.common.vector_config import (
    EMBEDDING_MODEL_ID,
    EMBEDDING_VERSION,
    VECTOR_COLLECTION_NAME,
)

logger = logging.getLogger(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_EMBED_MODEL = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-large")
EMBED_BACKEND = os.getenv("EMBED_BACKEND", "deterministic").strip().lower()
EMBED_QUERY_PREFIX = os.getenv("VECTOR_EMBED_QUERY_PREFIX", "query: ")
EMBED_DOC_PREFIX = os.getenv("VECTOR_EMBED_DOC_PREFIX", "passage: ")
EMBED_USE_PREFIX = os.getenv("VECTOR_EMBED_USE_PREFIX", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
STAGE1_LIMIT = max(10, int(os.getenv("VECTOR_STAGE1_LIMIT", "50")))
BM25_K1 = float(os.getenv("VECTOR_BM25_K1", "1.5"))
BM25_B = float(os.getenv("VECTOR_BM25_B", "0.75"))
RRF_K = int(os.getenv("VECTOR_RRF_K", "60"))
FINAL_CROSS_ENCODER_WEIGHT = float(os.getenv("VECTOR_FINAL_CROSS_ENCODER_WEIGHT", "0.55"))
FINAL_DENSE_WEIGHT = float(os.getenv("VECTOR_FINAL_DENSE_WEIGHT", "0.25"))
FINAL_BM25_WEIGHT = float(os.getenv("VECTOR_FINAL_BM25_WEIGHT", "0.20"))
METADATA_BOOST_ARTICLE_MATCH = float(
    os.getenv("VECTOR_METADATA_BOOST_ARTICLE_MATCH", "0.10")
)
METADATA_BOOST_TOPIC_MATCH = float(
    os.getenv("VECTOR_METADATA_BOOST_TOPIC_MATCH", "0.04")
)
METADATA_BOOST_JURISDICTION_MATCH = float(
    os.getenv("VECTOR_METADATA_BOOST_JURISDICTION_MATCH", "0.04")
)
METADATA_BOOST_EXACT_PHRASE = float(
    os.getenv("VECTOR_METADATA_BOOST_EXACT_PHRASE", "0.05")
)
METADATA_HIGH_CONFIDENCE_THRESHOLD = float(
    os.getenv("VECTOR_METADATA_HIGH_CONFIDENCE_THRESHOLD", "0.85")
)
RETRIEVAL_FALLBACK_JURISDICTION_PENALTY = float(
    os.getenv("VECTOR_RETRIEVAL_FALLBACK_PENALTY", "0.04")
)
RERANK_TOP_K = max(3, int(os.getenv("VECTOR_RERANK_TOP_K", "5")))
LEXICAL_SCAN_LIMIT = max(50, int(os.getenv("VECTOR_LEXICAL_SCAN_LIMIT", "500")))
LEXICAL_SCAN_PAGE_SIZE = max(20, int(os.getenv("VECTOR_LEXICAL_SCAN_PAGE_SIZE", "100")))
CROSS_ENCODER_ENABLED = os.getenv("VECTOR_CROSS_ENCODER_ENABLED", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
CROSS_ENCODER_MODEL_ID = os.getenv(
    "VECTOR_CROSS_ENCODER_MODEL_ID",
    "BAAI/bge-reranker-v2-m3",
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ARTICLE_REF_RE = re.compile(r"\b(?:article|art\.?|section|sec\.?)\s+(\d+)\b", re.IGNORECASE)
_QUOTED_PHRASE_RE = re.compile(r"\"([^\"]{4,200})\"")


class VectorPayload(BaseModel):
    """Metadata stored alongside each embedding."""

    law_iri: str
    article_number: Optional[str] = None
    jurisdiction: Optional[str] = None
    topic: Optional[str] = None
    topics: List[str] = Field(default_factory=list)
    article_title: Optional[str] = None
    paragraph_idx: Optional[int] = None
    status: str = "Active"
    page_number: Optional[int] = None
    pageindex_node_id: Optional[str] = None
    source_uri: Optional[str] = None
    text: Optional[str] = None
    chunk_id: Optional[str] = None
    embedding_model: str = EMBEDDING_MODEL_ID
    embedding_version: str = EMBEDDING_VERSION
    canonical_citation: Optional[str] = None
    metadata_jurisdiction: Optional[str] = None
    law_family: Optional[str] = None
    legal_instrument: Optional[str] = None
    article_or_section_number: Optional[str] = None
    legal_topic: Optional[str] = None
    legal_function: Optional[str] = None
    lifecycle_status: Optional[str] = None
    metadata_confidence: float = 0.0
    metadata_source: Optional[str] = None


class UpsertRequest(BaseModel):
    """Request payload for upserting a single vector."""

    id: str = Field(..., description="Stable identifier for the chunk.")
    text: str = Field(..., description="Plaintext content to embed.")
    payload: VectorPayload


class UpsertResponse(BaseModel):
    """Response after upserting a vector."""

    collection: str
    id: str
    embedding_model: str
    embedding_version: str


class SearchFilters(BaseModel):
    """Optional filters applied during similarity search."""

    law_iris: Optional[List[str]] = None
    jurisdiction: Optional[str] = None
    topic: Optional[str] = None
    status: Optional[str] = "Active"
    article_number: Optional[str] = None
    law_family: Optional[str] = None
    legal_topic: Optional[str] = None
    legal_function: Optional[str] = None
    embedding_version: Optional[str] = EMBEDDING_VERSION


class SearchRequest(BaseModel):
    """Similarity search request."""

    query: str = Field(..., description="Free-text query to embed and search for.")
    top_k: int = Field(
        10,
        ge=1,
        le=100,
        description="Maximum number of results to return.",
    )
    filters: SearchFilters = Field(
        default_factory=SearchFilters,
        description="Metadata filters applied before ranking.",
    )


class SearchHit(BaseModel):
    """Single search hit with score and payload."""

    id: str
    score: float
    payload: VectorPayload


class SearchResponse(BaseModel):
    """Search response containing ranked hits."""

    collection: str
    hits: List[SearchHit] = Field(default_factory=list)


class DeleteByLawIrisRequest(BaseModel):
    law_iris: List[str] = Field(
        default_factory=list,
        description="Law IRIs whose vectors should be deleted.",
    )


class DeleteByLawIrisResponse(BaseModel):
    collection: str
    deleted: int


def _normalize_dense_score(score: float) -> float:
    # Cosine scores are usually in [-1, 1]. Normalize to [0, 1].
    normalized = (float(score) + 1.0) / 2.0
    if normalized < 0.0:
        return 0.0
    if normalized > 1.0:
        return 1.0
    return normalized


def _tokenize(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2}


def _extract_article_refs(query: str) -> set[str]:
    return {m.group(1) for m in _ARTICLE_REF_RE.finditer(query or "")}


def _tokenize_list(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2]


def _normalize_minmax(values: List[float]) -> List[float]:
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    if hi <= lo:
        return [0.5 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


def _query_jurisdiction_mentions(query: str) -> set[str]:
    lowered = (query or "").lower()
    result: set[str] = set()
    if any(key in lowered for key in ("ksa", "saudi", "kingdom")):
        result.add("KSA")
    if any(key in lowered for key in ("gdpr", "eu", "european")):
        result.add("EU")
    if any(key in lowered for key in ("us", "usa", "united states", "hipaa")):
        result.update({"US", "US_HIPAA"})
    return result


def _normalize_jurisdiction(value: Optional[str]) -> Optional[str]:
    return _profile_normalize_jurisdiction(value)


def _topic_tokens(topic: Optional[str]) -> set[str]:
    if not topic:
        return set()
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", topic)
    return _tokenize(expanded)


def _metadata_boost(query: str, payload: VectorPayload) -> float:
    boost = 0.0
    metadata_confidence_factor = max(0.25, min(float(payload.metadata_confidence or 0.0), 1.0))
    wanted_articles = _extract_article_refs(query)
    if wanted_articles and payload.article_number and str(payload.article_number) in wanted_articles:
        boost += METADATA_BOOST_ARTICLE_MATCH
        if payload.paragraph_idx == 0:
            boost += 0.06

    topic_toks = _topic_tokens(payload.legal_topic or payload.topic)
    query_toks = _tokenize(query)
    if topic_toks and query_toks.intersection(topic_toks):
        topic_factor = metadata_confidence_factor if payload.legal_topic else 1.0
        boost += METADATA_BOOST_TOPIC_MATCH * topic_factor
    if payload.legal_function:
        function_toks = _topic_tokens(payload.legal_function)
        if function_toks and query_toks.intersection(function_toks):
            boost += METADATA_BOOST_TOPIC_MATCH * 1.5 * metadata_confidence_factor
    if payload.canonical_citation and payload.canonical_citation.lower() in (query or "").lower():
        boost += METADATA_BOOST_ARTICLE_MATCH * metadata_confidence_factor

    query_juris = _query_jurisdiction_mentions(query)
    payload_jurisdiction = _normalize_jurisdiction(payload.metadata_jurisdiction or payload.jurisdiction)
    if query_juris and payload_jurisdiction and payload_jurisdiction in query_juris:
        jurisdiction_factor = metadata_confidence_factor if payload.metadata_jurisdiction and not payload.jurisdiction else 1.0
        boost += METADATA_BOOST_JURISDICTION_MATCH * jurisdiction_factor

    text_lower = (payload.text or "").lower()
    for match in _QUOTED_PHRASE_RE.finditer(query or ""):
        phrase = match.group(1).strip().lower()
        if phrase and phrase in text_lower:
            boost += METADATA_BOOST_EXACT_PHRASE
            break
    return boost


def _bm25_scores(
    query: str,
    docs: Dict[str, List[str]],
) -> Dict[str, float]:
    """
    Compute BM25 scores for a query across pre-tokenized documents.
    """

    query_terms = _tokenize_list(query)
    if not query_terms or not docs:
        return {}

    doc_count = len(docs)
    avg_doc_len = (
        sum(len(tokens) for tokens in docs.values()) / float(doc_count)
        if doc_count
        else 0.0
    )
    if avg_doc_len <= 0.0:
        return {}

    term_doc_freq: Dict[str, int] = {}
    query_term_set = set(query_terms)
    for tokens in docs.values():
        present = set(tokens).intersection(query_term_set)
        for term in present:
            term_doc_freq[term] = term_doc_freq.get(term, 0) + 1

    scores: Dict[str, float] = {}
    for doc_id, tokens in docs.items():
        tf = Counter(tokens)
        doc_len = max(1, len(tokens))
        score = 0.0
        for term in query_terms:
            freq = tf.get(term, 0)
            if freq <= 0:
                continue
            df = term_doc_freq.get(term, 0)
            idf = math.log(1.0 + ((doc_count - df + 0.5) / (df + 0.5)))
            denom = freq + BM25_K1 * (1.0 - BM25_B + BM25_B * (doc_len / avg_doc_len))
            score += idf * ((freq * (BM25_K1 + 1.0)) / max(1e-9, denom))
        if score > 0.0:
            scores[doc_id] = score
    return scores


def _rrf_fuse_rank(
    dense_ranked_ids: List[str],
    bm25_ranked_ids: List[str],
) -> Dict[str, float]:
    fused: Dict[str, float] = {}
    for rank, cid in enumerate(dense_ranked_ids, start=1):
        fused[cid] = fused.get(cid, 0.0) + (1.0 / (RRF_K + rank))
    for rank, cid in enumerate(bm25_ranked_ids, start=1):
        fused[cid] = fused.get(cid, 0.0) + (1.0 / (RRF_K + rank))
    return fused


def _format_for_embedding(text: str, *, is_query: bool) -> str:
    if not EMBED_USE_PREFIX:
        return text
    prefix = EMBED_QUERY_PREFIX if is_query else EMBED_DOC_PREFIX
    return f"{prefix}{text}"


_ST_MODEL = None
_CROSS_ENCODER = None
_CROSS_ENCODER_DISABLED = False


def _get_sentence_transformer() -> Any:
    global _ST_MODEL
    if _ST_MODEL is not None:
        return _ST_MODEL

    try:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-untyped]
    except Exception as exc:  # pragma: no cover - import specific
        raise RuntimeError(
            "sentence-transformers is required for EMBED_BACKEND=sentence_transformers"
        ) from exc

    model = SentenceTransformer(EMBEDDING_MODEL_ID)
    _ST_MODEL = model
    return model


def _embed_sentence_transformers(text: str) -> np.ndarray:
    model = _get_sentence_transformer()
    vec = model.encode(text, normalize_embeddings=True)
    return np.asarray(vec, dtype="float32")


def _embed_openai(text: str) -> np.ndarray:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is required for EMBED_BACKEND=openai")

    url = f"{OPENAI_BASE_URL.rstrip('/')}/embeddings"
    payload = {"model": OPENAI_EMBED_MODEL, "input": text}
    headers = {"Authorization": f"Bearer {OPENAI_API_KEY}"}
    resp = httpx.post(url, json=payload, headers=headers, timeout=30.0)
    resp.raise_for_status()
    data = resp.json()
    embedding = data["data"][0]["embedding"]
    vec = np.asarray(embedding, dtype="float32")
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec /= norm
    return vec


def _embed_deterministic(text: str) -> np.ndarray:
    """
    Deterministic local embedding backend for tests and offline checks.

    It produces a normalized hashed bag-of-words vector without downloading
    external model files. Production deployments should use a real embedding
    backend such as sentence_transformers or openai.
    """

    dim = max(8, int(os.getenv("VECTOR_TEST_EMBED_DIM", "384")))
    vec = np.zeros(dim, dtype="float32")
    tokens = _tokenize_list(text)
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:8], "big") % dim
        vec[bucket] += 1.0
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec /= norm
    return vec


def _embed_text(text: str) -> np.ndarray:
    """
    Embed text into a fixed-size vector using a real embedding backend.
    """
    content = text or ""

    if EMBED_BACKEND in {"deterministic", "test"}:
        return _embed_deterministic(content)
    if EMBED_BACKEND == "openai":
        return _embed_openai(content)
    if EMBED_BACKEND == "sentence_transformers":
        return _embed_sentence_transformers(content)

    raise RuntimeError(
        f"Unsupported EMBED_BACKEND '{EMBED_BACKEND}'. "
        "Use 'openai', 'sentence_transformers', or 'deterministic'."
    )


def _embed_query(text: str) -> np.ndarray:
    return _embed_text(_format_for_embedding(text, is_query=True))


def _embed_document(text: str) -> np.ndarray:
    return _embed_text(_format_for_embedding(text, is_query=False))


def _get_cross_encoder() -> Any:
    global _CROSS_ENCODER, _CROSS_ENCODER_DISABLED
    if _CROSS_ENCODER_DISABLED:
        return None
    if _CROSS_ENCODER is not None:
        return _CROSS_ENCODER
    if not CROSS_ENCODER_ENABLED:
        _CROSS_ENCODER_DISABLED = True
        return None

    try:
        from sentence_transformers import CrossEncoder  # type: ignore[import-untyped]
    except Exception:
        _CROSS_ENCODER_DISABLED = True
        return None

    try:
        _CROSS_ENCODER = CrossEncoder(CROSS_ENCODER_MODEL_ID, max_length=512)
    except Exception as exc:
        logger.warning("Cross-encoder disabled: failed to load %s (%s)", CROSS_ENCODER_MODEL_ID, exc)
        _CROSS_ENCODER_DISABLED = True
        _CROSS_ENCODER = None
    return _CROSS_ENCODER


def _cross_encoder_scores(query: str, docs: List[str]) -> List[float]:
    if not docs:
        return []
    model = _get_cross_encoder()
    if model is None:
        return [0.0 for _ in docs]
    pairs = [(query, doc) for doc in docs]
    try:
        raw = model.predict(pairs)  # type: ignore[no-untyped-call]
        return [float(v) for v in raw]
    except Exception as exc:
        logger.warning("Cross-encoder rerank failed, falling back to dense+BM25: %s", exc)
        return [0.0 for _ in docs]


def _payload_matches_filters(payload: VectorPayload, filters: SearchFilters) -> bool:
    if filters.status:
        effective_status = payload.status if payload.status else payload.lifecycle_status
        if effective_status and effective_status != filters.status:
            return False
    if filters.law_iris and payload.law_iri not in set(filters.law_iris):
        return False
    if filters.jurisdiction:
        expected_jurisdiction = _normalize_jurisdiction(filters.jurisdiction)
        primary_jurisdiction = _normalize_jurisdiction(payload.jurisdiction)
        metadata_jurisdiction = _normalize_jurisdiction(payload.metadata_jurisdiction)
        metadata_is_authoritative = payload.metadata_confidence >= METADATA_HIGH_CONFIDENCE_THRESHOLD
        if primary_jurisdiction and primary_jurisdiction != expected_jurisdiction:
            return False
        if (
            not primary_jurisdiction
            and metadata_jurisdiction
            and metadata_is_authoritative
            and metadata_jurisdiction != expected_jurisdiction
        ):
            return False
    if filters.topic:
        metadata_is_authoritative = payload.metadata_confidence >= METADATA_HIGH_CONFIDENCE_THRESHOLD
        metadata_topic_matches = (
            bool(payload.legal_topic)
            and metadata_is_authoritative
            and payload.legal_topic == filters.topic
        )
        if payload.topics:
            if filters.topic not in payload.topics and not metadata_topic_matches:
                return False
        elif payload.topic and payload.topic != filters.topic and not metadata_topic_matches:
            return False
    metadata_is_authoritative = payload.metadata_confidence >= METADATA_HIGH_CONFIDENCE_THRESHOLD
    if (
        filters.legal_topic
        and payload.legal_topic
        and metadata_is_authoritative
        and payload.legal_topic != filters.legal_topic
    ):
        return False
    if (
        filters.legal_function
        and payload.legal_function
        and metadata_is_authoritative
        and payload.legal_function != filters.legal_function
    ):
        return False
    if (
        filters.law_family
        and payload.law_family
        and metadata_is_authoritative
        and payload.law_family != filters.law_family
    ):
        return False
    if filters.article_number and payload.article_number and payload.article_number != filters.article_number:
        return False
    if filters.embedding_version and payload.embedding_version:
        if payload.embedding_version != filters.embedding_version:
            return False
    return True


class HybridCorpusIndex:
    """
    In-memory lexical corpus mirror used for BM25 and metadata-aware reranking.

    The canonical vectors remain in Qdrant; this mirror stores text + payload
    for lexical retrieval and hybrid fusion.
    """

    def __init__(self) -> None:
        self._docs: Dict[str, Tuple[VectorPayload, str, List[str]]] = {}

    def upsert(self, chunk_id: str, payload: VectorPayload, text: str) -> None:
        normalized_text = (text or payload.text or "").strip()
        tokens = _tokenize_list(
            " ".join(
                part
                for part in (
                    payload.article_title or "",
                    normalized_text,
                    payload.topic or "",
                    payload.legal_topic or "",
                    payload.legal_function or "",
                    payload.canonical_citation or "",
                )
                if part
            )
        )
        self._docs[chunk_id] = (payload, normalized_text, tokens)

    def delete_by_law_iris(self, law_iris: List[str]) -> int:
        if not law_iris:
            return 0
        target = set(law_iris)
        to_delete = [cid for cid, (payload, _, _) in self._docs.items() if payload.law_iri in target]
        for cid in to_delete:
            self._docs.pop(cid, None)
        return len(to_delete)

    def bm25_search(
        self,
        query: str,
        filters: SearchFilters,
        limit: int,
    ) -> List[tuple[str, float, VectorPayload, str]]:
        filtered: Dict[str, Tuple[VectorPayload, str, List[str]]] = {}
        for cid, entry in self._docs.items():
            payload, text, tokens = entry
            if not _payload_matches_filters(payload, filters):
                continue
            filtered[cid] = (payload, text, tokens)

        token_map = {cid: tokens for cid, (_, _, tokens) in filtered.items()}
        bm25 = _bm25_scores(query, token_map)
        ranked = sorted(bm25.items(), key=lambda item: item[1], reverse=True)
        out: List[tuple[str, float, VectorPayload, str]] = []
        for cid, score in ranked[:limit]:
            payload, text, _ = filtered[cid]
            out.append((cid, score, payload, text))
        return out


hybrid_corpus = HybridCorpusIndex()


def _hybrid_fuse_and_rerank(
    query: str,
    dense_candidates: List[tuple[str, float, VectorPayload, str]],
    bm25_candidates: List[tuple[str, float, VectorPayload, str]],
    top_k: int,
) -> List[SearchHit]:
    if top_k <= 0:
        return []

    dense_ranked = sorted(dense_candidates, key=lambda item: item[1], reverse=True)
    bm25_ranked = sorted(bm25_candidates, key=lambda item: item[1], reverse=True)

    dense_norm_by_id: Dict[str, float] = {}
    bm25_norm_by_id: Dict[str, float] = {}
    payload_by_id: Dict[str, VectorPayload] = {}
    text_by_id: Dict[str, str] = {}

    for cid, dense_score, payload, text in dense_ranked:
        dense_norm_by_id[cid] = _normalize_dense_score(dense_score)
        payload_by_id[cid] = payload
        text_by_id[cid] = text or payload.text or ""

    if bm25_ranked:
        bm25_raw = [score for _, score, _, _ in bm25_ranked]
        bm25_norm = _normalize_minmax(bm25_raw)
        for idx, (cid, _, payload, text) in enumerate(bm25_ranked):
            bm25_norm_by_id[cid] = bm25_norm[idx]
            payload_by_id[cid] = payload
            text_by_id[cid] = text or payload.text or ""

    rrf_scores = _rrf_fuse_rank(
        dense_ranked_ids=[cid for cid, _, _, _ in dense_ranked],
        bm25_ranked_ids=[cid for cid, _, _, _ in bm25_ranked],
    )
    if not rrf_scores:
        return []

    stage1_ids = [
        cid
        for cid, _ in sorted(rrf_scores.items(), key=lambda item: item[1], reverse=True)[:STAGE1_LIMIT]
    ]

    stage1_texts = [text_by_id.get(cid, "") for cid in stage1_ids]
    ce_raw = _cross_encoder_scores(query, stage1_texts)
    ce_norm = _normalize_minmax(ce_raw)

    scored: List[tuple[str, float]] = []
    for idx, cid in enumerate(stage1_ids):
        payload = payload_by_id[cid]
        dense_n = dense_norm_by_id.get(cid, 0.0)
        bm25_n = bm25_norm_by_id.get(cid, 0.0)
        ce_n = ce_norm[idx] if idx < len(ce_norm) else 0.0
        meta = _metadata_boost(query, payload)
        final = (
            (FINAL_CROSS_ENCODER_WEIGHT * ce_n)
            + (FINAL_DENSE_WEIGHT * dense_n)
            + (FINAL_BM25_WEIGHT * bm25_n)
            + meta
        )
        scored.append((cid, final))

    scored.sort(key=lambda item: item[1], reverse=True)
    score_map = {cid: score for cid, score in scored}

    requested = max(1, top_k)
    capped = requested if requested <= 2 else min(requested, RERANK_TOP_K)
    final_ids = [cid for cid, _ in scored[:capped]]

    hits: List[SearchHit] = []
    for cid in final_ids:
        payload = payload_by_id[cid]
        score = score_map.get(cid, 0.0)
        hits.append(SearchHit(id=cid, score=float(score), payload=payload))
    return hits


class InMemoryVectorStore:
    """
    Minimal in-memory vector store used for tests only.

    Production deployments must use Qdrant. This in-memory store remains for
    unit tests or local experiments that explicitly opt out of Qdrant.
    """

    def __init__(self) -> None:
        self._dim: Optional[int] = None
        self._ids: List[str] = []
        self._payloads: List[VectorPayload] = []
        self._vectors = np.zeros((0, 0), dtype="float32")

    def upsert(self, vid: str, text: str, payload: VectorPayload) -> None:
        vec = _embed_document(text)
        if self._dim is None:
            self._dim = int(vec.shape[0])
            self._vectors = np.zeros((0, self._dim), dtype="float32")
        elif vec.shape[0] != self._dim:
            raise ValueError("Inconsistent embedding dimension for vector-store.")

        payload.chunk_id = payload.chunk_id or vid
        payload.text = payload.text or text
        hybrid_corpus.upsert(payload.chunk_id, payload, text)

        if vid in self._ids:
            idx = self._ids.index(vid)
            self._payloads[idx] = payload
            self._vectors[idx] = vec
            return

        self._ids.append(vid)
        self._payloads.append(payload)
        self._vectors = np.vstack([self._vectors, vec.reshape(1, -1)])

    def search(self, query: str, filters: SearchFilters, top_k: int) -> List[SearchHit]:
        if self._vectors.size == 0:
            return []

        hits = self._raw_search(query, filters, top_k)
        if filters.jurisdiction and len(hits) < max(1, top_k // 2):
            fallback_filters = filters.model_copy(update={"jurisdiction": None})
            fallback_hits = self._raw_search(query, fallback_filters, top_k)
            primary_ids = {h.id for h in hits}
            extra = [
                SearchHit(
                    id=h.id,
                    score=max(0.0, h.score - RETRIEVAL_FALLBACK_JURISDICTION_PENALTY),
                    payload=h.payload,
                )
                for h in fallback_hits
                if h.id not in primary_ids
            ]
            combined = hits + extra
            combined.sort(key=lambda h: h.score, reverse=True)
            hits = combined[:top_k]
        return hits

    def _raw_search(self, query: str, filters: SearchFilters, top_k: int) -> List[SearchHit]:
        if self._vectors.size == 0:
            return []

        q_vec = _embed_query(query).reshape(1, -1)
        scores = (self._vectors @ q_vec.T).ravel()

        dense_candidates: List[tuple[str, float, VectorPayload, str]] = []
        for idx, (vid, payload) in enumerate(zip(self._ids, self._payloads)):
            if not _payload_matches_filters(payload, filters):
                continue

            dense_score = float(scores[idx])
            if math.isnan(dense_score):
                continue
            chunk_id = payload.chunk_id or vid
            dense_candidates.append((chunk_id, dense_score, payload, payload.text or ""))

        dense_candidates.sort(key=lambda item: item[1], reverse=True)
        dense_candidates = dense_candidates[:STAGE1_LIMIT]
        bm25_candidates = hybrid_corpus.bm25_search(query, filters, STAGE1_LIMIT)
        return _hybrid_fuse_and_rerank(query, dense_candidates, bm25_candidates, top_k)

    def delete_by_law_iris(self, law_iris: List[str]) -> int:
        if not law_iris:
            return 0
        target = set(law_iris)
        keep_idx = [
            i for i, payload in enumerate(self._payloads) if payload.law_iri not in target
        ]
        deleted = len(self._payloads) - len(keep_idx)
        if deleted <= 0:
            return 0

        hybrid_corpus.delete_by_law_iris(law_iris)

        self._ids = [self._ids[i] for i in keep_idx]
        self._payloads = [self._payloads[i] for i in keep_idx]
        if keep_idx:
            self._vectors = self._vectors[keep_idx, :]
        else:
            self._vectors = np.zeros((0, self._dim or 0), dtype="float32")
        return deleted


class QdrantVectorStore:
    """
    Qdrant-backed vector store implementation.

    Uses `qdrant-client` to store vectors in a shared `laws` collection.
    """

    def __init__(self) -> None:
        from qdrant_client import QdrantClient  # type: ignore[import-untyped]
        from qdrant_client import models as qm  # type: ignore[import-untyped]

        base_url = os.getenv("QDRANT_URL", "http://localhost:6333")
        self._client = QdrantClient(url=base_url)
        self._models = qm
        self._collection = os.getenv("QDRANT_COLLECTION", VECTOR_COLLECTION_NAME)
        self._recreate_on_dim_mismatch = os.getenv(
            "QDRANT_RECREATE_ON_DIM_MISMATCH",
            "true",
        ).strip().lower() in {"1", "true", "yes", "on"}
        self._dim: Optional[int] = None
        self._base_url = base_url.rstrip("/")

    def _collection_vector_size(self) -> Optional[int]:
        try:
            info = self._client.get_collection(self._collection)
        except Exception:
            return None

        vectors = getattr(getattr(info, "config", None), "params", None)
        if vectors is None:
            return None
        vectors = getattr(vectors, "vectors", None)
        if vectors is None:
            return None
        if hasattr(vectors, "size"):
            return int(vectors.size)
        if isinstance(vectors, dict):
            if "size" in vectors:
                return int(vectors["size"])
            for value in vectors.values():
                if hasattr(value, "size"):
                    return int(value.size)
        return None

    def _ensure_collection(self, dim: int) -> None:
        if self._dim == dim:
            return
        qm = self._models
        collections = self._client.get_collections()
        existing = {c.name for c in collections.collections}
        needs_create = self._collection not in existing
        if self._collection in existing:
            existing_dim = self._collection_vector_size()
            if existing_dim is not None and existing_dim != dim:
                if self._recreate_on_dim_mismatch:
                    logger.warning(
                        "Recreating Qdrant collection %s: dimension mismatch (expected %d, got %d).",
                        self._collection,
                        existing_dim,
                        dim,
                    )
                    self._client.delete_collection(self._collection)
                    needs_create = True
                else:
                    raise RuntimeError(
                        f"Qdrant collection {self._collection} dimension mismatch "
                        f"(expected {existing_dim}, got {dim})."
                    )
        if needs_create:
            try:
                self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config=qm.VectorParams(
                        size=dim,
                        distance=qm.Distance.COSINE,
                    ),
                )
            except Exception as exc:
                # Qdrant returns 409 if another startup/upsert worker created
                # the collection after get_collections() was read. Treat that
                # as success; any real dimension mismatch is checked above.
                if "already exists" not in str(exc).lower() and "409" not in str(exc):
                    raise
                logger.info("Qdrant collection %s already exists; continuing.", self._collection)
        self._dim = dim

    def upsert(self, vid: str, text: str, payload: VectorPayload) -> None:
        vec = _embed_document(text)
        dim = int(vec.shape[0])
        self._ensure_collection(dim)
        qm = self._models

        if payload.text is None:
            payload.text = text
        payload.chunk_id = payload.chunk_id or vid
        hybrid_corpus.upsert(payload.chunk_id, payload, text)

        # Qdrant only accepts integer or UUID point IDs; derive a stable UUID
        # from the provided chunk identifier.
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, vid))

        self._client.upsert(
            collection_name=self._collection,
            points=[
                qm.PointStruct(
                    id=point_id,
                    vector=vec.tolist(),
                    payload=payload.model_dump(mode="json"),
                )
            ],
        )

    def search(self, query: str, filters: SearchFilters, top_k: int) -> List[SearchHit]:
        hits = self._raw_search(query, filters, top_k)
        if filters.jurisdiction and len(hits) < max(1, top_k // 2):
            fallback_filters = filters.model_copy(update={"jurisdiction": None})
            fallback_hits = self._raw_search(query, fallback_filters, top_k)
            primary_ids = {h.id for h in hits}
            extra = [
                SearchHit(
                    id=h.id,
                    score=max(0.0, h.score - RETRIEVAL_FALLBACK_JURISDICTION_PENALTY),
                    payload=h.payload,
                )
                for h in fallback_hits
                if h.id not in primary_ids
            ]
            combined = hits + extra
            combined.sort(key=lambda h: h.score, reverse=True)
            hits = combined[:top_k]
        return hits

    def _raw_search(self, query: str, filters: SearchFilters, top_k: int) -> List[SearchHit]:
        if not query.strip():
            return []

        vec = _embed_query(query)
        if self._dim is None:
            return []

        must: List[Dict[str, Any]] = []

        if filters.law_iris:
            must.append(
                {
                    "key": "law_iri",
                    "match": {"any": filters.law_iris},
                }
            )
        # Jurisdiction and status are applied client-side by
        # _payload_matches_filters(). Keeping them out of the server-side Qdrant
        # filter preserves metadata-confidence behavior and lifecycle_status
        # fallback for payloads whose primary fields are missing or stale.
        if filters.topic:
            must.append(
                {
                    "should": [
                        {"key": "topic", "match": {"value": filters.topic}},
                        {"key": "topics", "match": {"any": [filters.topic]}},
                    ]
                }
            )
        if filters.article_number:
            must.append(
                {
                    "key": "article_number",
                    "match": {"value": filters.article_number},
                }
            )
        if filters.embedding_version:
            must.append(
                {
                    "key": "embedding_version",
                    "match": {"value": filters.embedding_version},
                }
            )

        qfilter: Optional[Dict[str, Any]] = {"must": must} if must else None

        candidate_limit = max(STAGE1_LIMIT, top_k)
        if filters.jurisdiction or filters.status:
            candidate_limit = max(candidate_limit, top_k * 5)
        body: Dict[str, Any] = {
            "vector": vec.tolist(),
            "limit": candidate_limit,
            "with_payload": True,
        }
        if qfilter:
            body["filter"] = qfilter

        url = f"{self._base_url}/collections/{self._collection}/points/search"
        resp = httpx.post(url, json=body, timeout=30.0)
        resp.raise_for_status()
        data = resp.json()
        results = data.get("result", []) or data.get("points", [])

        dense_candidates: List[tuple[str, float, VectorPayload, str]] = []
        for r in results:
            payload_raw: Dict[str, Any] = dict(r.get("payload") or {})
            payload_obj = VectorPayload.model_validate(payload_raw)
            if not _payload_matches_filters(payload_obj, filters):
                continue
            dense_score = float(r.get("score", 0.0))
            chunk_id = payload_obj.chunk_id or str(r.get("id"))
            text = payload_obj.text or ""
            dense_candidates.append((chunk_id, dense_score, payload_obj, text))

        bm25_candidates = hybrid_corpus.bm25_search(query, filters, STAGE1_LIMIT)
        if not bm25_candidates:
            bm25_candidates = self._lexical_candidates_via_scroll(
                query=query,
                filters=filters,
                qfilter=qfilter,
                limit=STAGE1_LIMIT,
            )
        return _hybrid_fuse_and_rerank(query, dense_candidates, bm25_candidates, top_k)

    def delete_by_law_iris(self, law_iris: List[str]) -> int:
        if not law_iris:
            return 0

        hybrid_corpus.delete_by_law_iris(law_iris)

        body = {
            "filter": {
                "must": [
                    {
                        "key": "law_iri",
                        "match": {"any": law_iris},
                    }
                ]
            }
        }
        url = f"{self._base_url}/collections/{self._collection}/points/delete?wait=true"
        resp = httpx.post(url, json=body, timeout=30.0)
        resp.raise_for_status()

        # Qdrant delete API does not always return a direct count.
        # Treat successful call as at least one delete attempt.
        return len(law_iris)

    def _lexical_candidates_via_scroll(
        self,
        *,
        query: str,
        filters: SearchFilters,
        qfilter: Optional[Dict[str, Any]],
        limit: int,
    ) -> List[tuple[str, float, VectorPayload, str]]:
        """
        Build BM25 candidates directly from persisted Qdrant payloads.

        This is a resilience path for cases where in-process lexical mirror
        data was lost (e.g. service restart) but vectors remain in Qdrant.
        """

        scan_limit = max(limit, min(LEXICAL_SCAN_LIMIT, STAGE1_LIMIT * 20))
        page_size = min(LEXICAL_SCAN_PAGE_SIZE, scan_limit)
        if page_size <= 0:
            return []

        collected: Dict[str, tuple[VectorPayload, str, List[str]]] = {}
        next_offset: Any = None

        while len(collected) < scan_limit:
            body: Dict[str, Any] = {
                "limit": page_size,
                "with_payload": True,
            }
            if qfilter:
                body["filter"] = qfilter
            if next_offset is not None:
                body["offset"] = next_offset

            url = f"{self._base_url}/collections/{self._collection}/points/scroll"
            try:
                resp = httpx.post(url, json=body, timeout=30.0)
                resp.raise_for_status()
            except Exception as exc:
                logger.warning("Qdrant lexical scroll failed: %s", exc)
                break

            payload = resp.json().get("result", {})
            points = payload.get("points", []) if isinstance(payload, dict) else []
            if not points:
                break

            for point in points:
                raw = dict(point.get("payload") or {})
                try:
                    payload_obj = VectorPayload.model_validate(raw)
                except Exception:
                    continue
                if not _payload_matches_filters(payload_obj, filters):
                    continue
                text = (payload_obj.text or "").strip()
                if not text:
                    continue
                cid = payload_obj.chunk_id or str(point.get("id", ""))
                if not cid:
                    continue
                tokens = _tokenize_list(
                    " ".join(
                        part
                        for part in (
                            payload_obj.article_title or "",
                            text,
                            payload_obj.topic or "",
                        )
                        if part
                    )
                )
                if not tokens:
                    continue
                collected[cid] = (payload_obj, text, tokens)
                if len(collected) >= scan_limit:
                    break

            if len(collected) >= scan_limit:
                break
            next_offset = payload.get("next_page_offset") if isinstance(payload, dict) else None
            if next_offset is None:
                break

        token_map = {cid: toks for cid, (_, _, toks) in collected.items()}
        bm25 = _bm25_scores(query, token_map)
        ranked = sorted(bm25.items(), key=lambda item: item[1], reverse=True)

        out: List[tuple[str, float, VectorPayload, str]] = []
        for cid, score in ranked[:limit]:
            payload_obj, text, _ = collected[cid]
            out.append((cid, score, payload_obj, text))
        return out


def _build_vector_store() -> Any:
    backend = os.getenv("VECTOR_BACKEND", "qdrant").strip().lower()
    if backend in {"memory", "inmemory", "test"}:
        return InMemoryVectorStore()
    if backend != "qdrant":
        raise RuntimeError(
            "VECTOR_BACKEND must be set to 'qdrant' for production-grade retrieval."
        )
    try:
        return QdrantVectorStore()
    except Exception as exc:  # pragma: no cover - backend-specific
        logger.error("Failed to initialise Qdrant backend: %s", exc)
        raise


vector_store = _build_vector_store()

app = FastAPI(
    title="Legal Auditor Vector Service",
    version="0.1.0",
    description=(
        "Vector backend that provides a stable API for upserting and searching "
        "law/article embeddings. This deployment requires Qdrant as the "
        "backing vector store."
    ),
)


@app.get("/health")
def health() -> Dict[str, Any]:
    """Basic health endpoint with configuration details."""

    return {
        "status": "ok",
        "collection": VECTOR_COLLECTION_NAME,
        "embedding_model": EMBEDDING_MODEL_ID,
        "embedding_version": EMBEDDING_VERSION,
        "backend": os.getenv("VECTOR_BACKEND", "qdrant"),
        "embedding_backend": EMBED_BACKEND,
        "stage1_limit": STAGE1_LIMIT,
        "rerank_top_k": RERANK_TOP_K,
        "lexical_scan_limit": LEXICAL_SCAN_LIMIT,
        "cross_encoder_enabled": CROSS_ENCODER_ENABLED,
        "cross_encoder_model": CROSS_ENCODER_MODEL_ID,
    }


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> Dict[str, Any]:
    """Reload dynamic law-profile aliases used by retrieval normalization."""

    reload_profiles()
    return {"status": "ok", "profiles": "reloaded"}


@app.post("/upsert", response_model=UpsertResponse)
def upsert_vector(request: UpsertRequest) -> UpsertResponse:
    """
    Upsert a single vector into the shared collection.

    In the current implementation this stores the embedding in-memory. The API
    is intentionally narrow so that a future adapter can route the call to
    Qdrant or Chroma using the same request model.
    """

    if not request.text or not str(request.text).strip():
        raise HTTPException(
            status_code=400,
            detail="Cannot upsert vector with empty text content.",
        )

    # Ensure the stored payload has a copy of the raw text so that callers
    # (e.g. the RAG service) can reconstruct full chunks without needing a
    # separate content store.
    if request.payload.text is None:
        request.payload.text = request.text
    if request.payload.chunk_id is None:
        request.payload.chunk_id = request.id

    vector_store.upsert(request.id, request.text, request.payload)

    return UpsertResponse(
        collection=VECTOR_COLLECTION_NAME,
        id=request.id,
        embedding_model=request.payload.embedding_model,
        embedding_version=request.payload.embedding_version,
    )


@app.post("/search", response_model=SearchResponse)
def search_vectors(request: SearchRequest) -> SearchResponse:
    """
    Perform a similarity search over the shared collection.

    Filters are applied before ranking based on the payload fields so that
    ontology-aligned constraints (jurisdiction, topic, law_iri, status) can be
    enforced at retrieval time.
    """

    hits = vector_store.search(
        query=request.query,
        filters=request.filters,
        top_k=request.top_k,
    )
    return SearchResponse(collection=VECTOR_COLLECTION_NAME, hits=hits)


@app.post("/delete_by_law_iris", response_model=DeleteByLawIrisResponse)
def delete_by_law_iris(request: DeleteByLawIrisRequest) -> DeleteByLawIrisResponse:
    """
    Delete vectors for a set of law IRIs.
    """

    law_iris = [iri.strip() for iri in request.law_iris if iri and iri.strip()]
    deleted = vector_store.delete_by_law_iris(law_iris)
    return DeleteByLawIrisResponse(
        collection=VECTOR_COLLECTION_NAME,
        deleted=deleted,
    )


__all__ = [
    "app",
]
