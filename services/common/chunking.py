from __future__ import annotations

import os
import re
from typing import Dict, List


_WS_RE = re.compile(r"\s+")

CHUNK_MIN_TOKENS = max(40, int(os.getenv("CHUNK_MIN_TOKENS", "120")))
CHUNK_MAX_TOKENS = max(CHUNK_MIN_TOKENS, int(os.getenv("CHUNK_MAX_TOKENS", "220")))
CHUNK_OVERLAP_TOKENS = int(os.getenv("CHUNK_OVERLAP_TOKENS", "30"))
if CHUNK_OVERLAP_TOKENS < 0:
    CHUNK_OVERLAP_TOKENS = 0
if CHUNK_OVERLAP_TOKENS > 80:
    CHUNK_OVERLAP_TOKENS = 80


def _normalize(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip())


def _tokenize(text: str) -> List[str]:
    return [tok for tok in _normalize(text).split(" ") if tok]


def _split_paragraphs(text: str) -> List[str]:
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    raw = [p.strip() for p in re.split(r"\n\s*\n+", normalized) if p.strip()]
    if len(raw) > 1:
        return raw

    # Fallback: treat each non-empty line as a paragraph if no blank-line blocks exist.
    lines = [line.strip() for line in normalized.split("\n") if line.strip()]
    return lines if len(lines) > 1 else [normalized]


def _window_token_ranges(num_tokens: int) -> List[tuple[int, int]]:
    if num_tokens <= 0:
        return []
    if num_tokens <= CHUNK_MAX_TOKENS:
        return [(0, num_tokens)]

    ranges: List[tuple[int, int]] = []
    start = 0
    while start < num_tokens:
        end = min(num_tokens, start + CHUNK_MAX_TOKENS)

        # Avoid tiny final tail by stretching the last chunk backward.
        tail = num_tokens - end
        if 0 < tail < CHUNK_MIN_TOKENS:
            start = max(0, num_tokens - CHUNK_MAX_TOKENS)
            end = num_tokens

        ranges.append((start, end))
        if end >= num_tokens:
            break

        start = max(0, end - CHUNK_OVERLAP_TOKENS)
    return ranges


def build_hierarchical_article_chunks(
    *,
    law_iri: str,
    article_number: str,
    article_title: str,
    article_text: str,
    topic: str,
    jurisdiction: str,
    status: str,
) -> List[Dict[str, object]]:
    """
    Build one article-level chunk plus paragraph-oriented subchunks.

    Subchunks are token windows (target 120-220 tokens with overlap) built from
    article paragraphs, while preserving the article heading in each subchunk.
    """

    title = (article_title or f"Article {article_number}").strip()
    body = (article_text or "").strip()
    if not body:
        return []

    if body.lower().startswith(title.lower()):
        article_full_text = body
    else:
        article_full_text = f"{title}\n{body}".strip()

    chunks: List[Dict[str, object]] = [
        {
            "id": f"{law_iri}#art-{article_number}",
            "law_iri": law_iri,
            "article_number": article_number,
            "article_title": title,
            "topic": topic,
            "jurisdiction": jurisdiction,
            "status": status,
            "paragraph_idx": 0,
            "text": article_full_text,
        }
    ]

    paragraphs = _split_paragraphs(body)
    if not paragraphs:
        return chunks

    all_tokens: List[str] = []
    token_para_idx: List[int] = []
    for idx, paragraph in enumerate(paragraphs, start=1):
        ptoks = _tokenize(paragraph)
        if not ptoks:
            continue
        all_tokens.extend(ptoks)
        token_para_idx.extend([idx] * len(ptoks))

    if not all_tokens:
        return chunks

    for start, end in _window_token_ranges(len(all_tokens)):
        window_tokens = all_tokens[start:end]
        if not window_tokens:
            continue
        paragraph_idx = int(token_para_idx[start]) if start < len(token_para_idx) else 1
        window_text = " ".join(window_tokens).strip()
        if not window_text:
            continue
        chunks.append(
            {
                "id": f"{law_iri}#art-{article_number}#p-{paragraph_idx:03d}-t{start}",
                "law_iri": law_iri,
                "article_number": article_number,
                "article_title": title,
                "topic": topic,
                "jurisdiction": jurisdiction,
                "status": status,
                "paragraph_idx": paragraph_idx,
                "text": f"{title}\n{window_text}".strip(),
            }
        )

    return chunks


__all__ = [
    "build_hierarchical_article_chunks",
    "CHUNK_MIN_TOKENS",
    "CHUNK_MAX_TOKENS",
    "CHUNK_OVERLAP_TOKENS",
]
