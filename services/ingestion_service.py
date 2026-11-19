from __future__ import annotations

import json
import logging
import os
import re
import threading
import tempfile
import uuid
from dataclasses import dataclass, field
from io import BytesIO
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from services.common.ingestion_config import get_ingestion_config
from services.common.ingestion_extraction import (
    ExtractedArticle,
    ExtractedLaw,
    detect_topics,
    extract_laws_and_articles,
)
from services.common.ingestion_graphdb import push_law_graph_to_graphdb
from services.common.legal_metadata import (
    LAW_PROFILES,
    _BUILTIN_PROFILES,
    _CONFIG_PATH,
    _profile_from_dict,
    classify_legal_metadata,
    reload_profiles,
)
from services.common.ingestion_rdf import (
    add_supersession_triple,
    build_law_graph,
    get_superseded_iris,
    merge_law_graph_into_ontology,
)
from services.common.chunking import build_hierarchical_article_chunks
from services.common.ontology_config import law_iri
from services.common.ontology_indexer import (
    ArticleChunk,
    build_rag_index_payload,
    build_vector_upsert_payloads,
    extract_article_chunks_from_ontology,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = PROJECT_ROOT / "data" / "docs"
DOCS_INDEX_DIR = PROJECT_ROOT / "data" / "docs_index"
DOCS_INDEX_PATH = DOCS_INDEX_DIR / "index.json"

DOCS_DIR.mkdir(parents=True, exist_ok=True)
DOCS_INDEX_DIR.mkdir(parents=True, exist_ok=True)
PDF_EXTRACTION_BACKEND = os.getenv("PDF_EXTRACTION_BACKEND", "pypdf").strip().lower()
REQUIRE_PDF_UPLOAD = (
    os.getenv("INGESTION_REQUIRE_PDF_UPLOAD", "true").strip().lower()
    in {"1", "true", "yes", "on"}
)
_CID_TOKEN_RE = re.compile(r"\(cid:\d+\)", re.IGNORECASE)
_LEXICAL_WORD_RE = re.compile(r"[A-Za-z]{3,}")


def _load_docs_index() -> Dict[str, Any]:
    if not DOCS_INDEX_PATH.exists():
        return {}
    try:
        with DOCS_INDEX_PATH.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_docs_index(index: Dict[str, Any]) -> None:
    with DOCS_INDEX_PATH.open("w", encoding="utf-8") as f:
        json.dump(index, f, indent=2, sort_keys=True)


def _decode_file_bytes(raw_bytes: bytes) -> str:
    """
    Decode uploaded bytes as text using a permissive fallback strategy.
    """

    if not raw_bytes:
        return ""
    return raw_bytes.decode("utf-8", errors="replace").replace("\x00", "")


def _is_pdf_candidate(file: UploadFile, raw_bytes: bytes) -> bool:
    """
    Accept PDFs by MIME type, filename extension, or magic bytes.
    """

    filename = (file.filename or "").lower()
    content_type = (file.content_type or "").lower()
    if content_type == "application/pdf":
        return True
    if filename.endswith(".pdf"):
        return True
    if raw_bytes[:8].lstrip().startswith(b"%PDF-"):
        return True
    return False


def _extract_pdf_text_with_docling(raw_bytes: bytes, filename: str) -> str:
    """
    Extract text from a PDF with Docling and return markdown/text content.
    """

    try:
        from docling.document_converter import DocumentConverter
    except Exception as exc:
        raise RuntimeError(
            "PDF extraction requires Docling (pip install docling) for local run."
        ) from exc

    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename or "uploaded.pdf").strip("_")
    safe_name = safe_name or "uploaded.pdf"

    converter = DocumentConverter()
    with tempfile.TemporaryDirectory() as tmp_dir:
        source_path = Path(tmp_dir) / safe_name
        source_path.write_bytes(raw_bytes)
        result = converter.convert(str(source_path))

    document = getattr(result, "document", None)
    if document is None:
        raise RuntimeError("Docling did not return a parsed document.")

    if hasattr(document, "export_to_markdown"):
        parsed = getattr(document, "export_to_markdown")()
        if parsed:
            return str(parsed).strip()
    if hasattr(document, "export_to_text"):
        parsed = getattr(document, "export_to_text")()
        if parsed:
            return str(parsed).strip()
    if hasattr(document, "text"):
        parsed = str(getattr(document, "text") or "").strip()
        if parsed:
            return parsed

    raise RuntimeError("Docling parsed document without readable text content.")


def _extract_pdf_text_with_pypdf(raw_bytes: bytes) -> str:
    """
    Extract text from text-based PDFs without network/model dependencies.
    """

    try:
        from pypdf import PdfReader
    except Exception as exc:
        raise RuntimeError("PDF extraction requires pypdf (pip install pypdf).") from exc

    reader = PdfReader(BytesIO(raw_bytes))
    pages: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            pages.append(text.strip())

    parsed = "\n\n".join(pages).strip()
    if not parsed:
        raise RuntimeError("pypdf did not find readable text in this PDF.")
    return parsed


def _extract_pdf_text_with_pdfplumber(raw_bytes: bytes) -> str:
    """
    Extract text preserving intra-page line breaks so article headings that
    do not open a new page are still placed on their own lines.
    """

    try:
        import pdfplumber
    except Exception as exc:
        raise RuntimeError("PDF extraction requires pdfplumber (pip install pdfplumber).") from exc

    pages: list[str] = []
    with pdfplumber.open(BytesIO(raw_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if text.strip():
                pages.append(text.strip())

    parsed = "\n\n".join(pages).strip()
    if not parsed:
        raise RuntimeError("pdfplumber did not find readable text in this PDF.")
    return parsed


def _pdf_extraction_quality_issue(text: str) -> str | None:
    """
    Return a short reason when PDF extraction produced unusable encoded text.

    Some legal PDFs expose glyph codes such as ``(cid:80)(cid:85)`` instead of
    real Unicode text. Letting that through creates bad law IDs and one-article
    ontology commits, so the extractor must fail and try the next backend.
    """

    sample = (text or "")[:20000]
    if not sample.strip():
        return "empty extracted text"

    cid_count = len(_CID_TOKEN_RE.findall(sample))
    if cid_count < 20:
        return None

    lexical_words = [
        word
        for word in _LEXICAL_WORD_RE.findall(sample)
        if word.lower() != "cid"
    ]
    cid_char_ratio = (cid_count * 8) / max(1, len(sample))
    if cid_char_ratio >= 0.20 or len(lexical_words) < max(5, cid_count // 4):
        return (
            "extracted text appears to be CID glyph codes; use an OCR-capable "
            "PDF extractor or a text-based source"
        )
    return None


def _extract_pdf_text(raw_bytes: bytes, filename: str) -> str:
    """
    Parse PDF bytes, trying pdfplumber first (preserves line breaks within
    pages), then pypdf, then docling as a last resort.

    pdfplumber is the preferred backend because it preserves intra-page
    newlines, which lets the article-heading regex work on PDFs where
    multiple articles share a single page.
    """

    errors: list[str] = []
    if PDF_EXTRACTION_BACKEND == "docling":
        extractors = (
            ("docling", lambda: _extract_pdf_text_with_docling(raw_bytes, filename)),
            ("pdfplumber", lambda: _extract_pdf_text_with_pdfplumber(raw_bytes)),
            ("pypdf", lambda: _extract_pdf_text_with_pypdf(raw_bytes)),
        )
    else:
        extractors = (
            ("pdfplumber", lambda: _extract_pdf_text_with_pdfplumber(raw_bytes)),
            ("pypdf", lambda: _extract_pdf_text_with_pypdf(raw_bytes)),
            ("docling", lambda: _extract_pdf_text_with_docling(raw_bytes, filename)),
        )

    for name, extractor in extractors:
        try:
            parsed = extractor()
            quality_issue = _pdf_extraction_quality_issue(parsed)
            if quality_issue:
                raise RuntimeError(quality_issue)
            return parsed
        except Exception as exc:
            logger.warning("PDF extraction with %s failed: %s", name, exc)
            errors.append(f"{name}: {exc}")

    raise RuntimeError("; ".join(errors))


_INVALID_ARTICLE_NUMBER_RE = re.compile(
    r"^(?:shall|apply|applies|general|title|part|subtitle|section|article|the|and|or)$",
    re.IGNORECASE,
)
_MALFORMED_SINGLE_LETTER_SECTION_RE = re.compile(r"^[A-Za-z]$")
_VALID_ARTICLE_NUMBER_RE = re.compile(
    r"^(?:\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?)*(?:\([a-z]\))?|[IVXLCDM]+)$",
    re.IGNORECASE,
)
_UNQUOTED_EMBEDDED_HEADING_RE = re.compile(
    r"(?m)^[ \t]*(?![`'\"\[\u2018\u2019\u201c\u201d])"
    r"(?:Article|Art\.|Section|Sec\.|SEC\.|SECTION)\s+"
    r"\d+[A-Za-z]?(?:[.\-]\d+[A-Za-z]?)*(?:\([a-z]\))?\b"
)
_TOC_STYLE_ARTICLE_RE = re.compile(r"^(?:Sec\.|Art\.)\s+\d", re.IGNORECASE)


def _has_text_content(article: ExtractedArticle) -> bool:
    return bool((article.text or "").strip())


def _normalise_article_number(number: str) -> str:
    return re.sub(r"\s+", "", number or "").strip().upper()


def _article_quality_score(article: ExtractedArticle) -> int:
    """
    Rank duplicate article candidates for the same law/number.

    Longer body text is usually the real section body; short abbreviated
    ``Sec.``/``Art.`` entries are commonly table-of-contents rows.
    """

    title = (article.title or "").strip()
    text = (article.text or "").strip()
    score = len(text)
    if _TOC_STYLE_ARTICLE_RE.match(title) and len(text) < 1500:
        score -= 1000
    if re.match(r"^(?:SEC\.|SECTION|ARTICLE)\s+", title):
        score += 500
    if article.topics:
        score += min(100, len(article.topics) * 10)
    return score


def _deduplicate_articles_by_number(laws: List[ExtractedLaw]) -> List[ExtractedLaw]:
    """
    Keep one article per law/article_number before RDF generation.

    RDF IRIs are derived from country, law ID, and article number. If duplicate
    candidates survive extraction, rdflib merges their attributes into one node,
    which is the Article 101 failure mode seen in HIPAA 1996.
    """

    cleaned: List[ExtractedLaw] = []
    dropped = 0
    for law in laws:
        best_by_number: dict[str, ExtractedArticle] = {}
        order: list[str] = []
        for article in law.articles:
            key = _normalise_article_number(article.article_number)
            if not key:
                key = f"__missing_{len(order)}"
            current = best_by_number.get(key)
            if current is None:
                best_by_number[key] = article
                order.append(key)
                continue

            dropped += 1
            if _article_quality_score(article) > _article_quality_score(current):
                best_by_number[key] = article

        articles = [best_by_number[key] for key in order if key in best_by_number]
        if articles:
            cleaned.append(
                ExtractedLaw(
                    country_code=law.country_code,
                    law_id=law.law_id,
                    title=law.title,
                    articles=articles,
                    effective_date=law.effective_date,
                    expiry_date=law.expiry_date,
                    lifecycle_status=law.lifecycle_status,
                    superseded_by_law_ids=list(law.superseded_by_law_ids),
                )
            )

    if dropped:
        logger.warning("Dropped %d duplicate extracted articles before ontology commit.", dropped)
    return cleaned


_HITECH_ALLOWED_SECTION_RE = re.compile(r"^134(?:0[0-9]|1[0-1]|2[1-4])(?:\([a-z0-9]+\))?$", re.IGNORECASE)
_HITECH_STOP_RE = re.compile(
    r"\b(?:TITLE\s+XIV|STATE\s+FISCAL\s+STABILIZATION|SEC\.\s*14001|SECTION\s+14001)\b",
    re.IGNORECASE,
)


def _filter_articles_for_ingestion_scope(laws: List[ExtractedLaw]) -> List[ExtractedLaw]:
    """
    Remove extraction artifacts and out-of-scope sections before ontology writes.

    The HITECH source is commonly a slice of H.R. 1 / ARRA.  Even when users
    upload the intended range, the last page can include the next title.  Keep
    only HITECH privacy/security provisions (13400-13411 and 13421-13424) and
    reject one-letter OCR/line-wrap artifacts such as ``i`` and ``m``.
    """

    cleaned: List[ExtractedLaw] = []
    dropped_malformed = 0
    dropped_scope = 0
    for law in laws:
        signature = _document_signature_for_law_id(law.law_id)
        allowed_article_patterns = signature.allowed_article_patterns if signature is not None else ()
        stop_patterns = signature.stop_patterns if signature is not None else ()
        articles: list[ExtractedArticle] = []
        for article in law.articles:
            number = (article.article_number or "").strip()
            body = f"{article.title}\n{article.text}"
            if _MALFORMED_SINGLE_LETTER_SECTION_RE.match(number):
                dropped_malformed += 1
                continue
            if allowed_article_patterns and not any(pattern.match(number) for pattern in allowed_article_patterns):
                dropped_scope += 1
                continue
            if any(pattern.search(body) for pattern in stop_patterns):
                dropped_scope += 1
                continue
            articles.append(article)

        if articles:
            cleaned.append(
                ExtractedLaw(
                    country_code=law.country_code,
                    law_id=law.law_id,
                    title=law.title,
                    articles=articles,
                    effective_date=law.effective_date,
                    expiry_date=law.expiry_date,
                    lifecycle_status=law.lifecycle_status,
                    superseded_by_law_ids=list(law.superseded_by_law_ids),
                )
            )

    if dropped_malformed:
        logger.warning("Dropped %d malformed one-letter article/section artifacts.", dropped_malformed)
    if dropped_scope:
        logger.warning("Dropped %d articles outside the detected law profile scope.", dropped_scope)
    return cleaned


def _article_needs_llm_split(article: ExtractedArticle, threshold: int) -> bool:
    """
    Only send likely merged bodies to the LLM splitter.

    Long legal sections can legitimately quote nested ``SEC.`` headings from
    another act. The splitter should run only when the body contains an
    additional unquoted top-level heading, not merely because it is long.
    """

    text = article.text or ""
    if not _has_text_content(article) or len(text) <= threshold:
        return False
    return _UNQUOTED_EMBEDDED_HEADING_RE.search(text) is not None


def _normalise_for_span_match(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _source_contains_span(source_context: str, span: str) -> bool:
    wanted = _normalise_for_span_match(span)
    if not wanted:
        return False
    return wanted in _normalise_for_span_match(source_context)


def _article_context_window(
    source_text: str,
    article: ExtractedArticle,
    window_chars: int = 1200,
) -> str:
    """
    Return raw text windows around matching article/section headings.

    Multiple snippets are included because PDFs often contain the same section
    number in a table of contents and later in the body.
    """

    number = re.escape((article.article_number or "").strip())
    if not number:
        return source_text[: window_chars * 2]

    patterns = [
        rf"\b(?:section|sec\.?|article|art\.?)\s+{number}\b",
        rf"\bSEC\.\s*{number}\b",
        rf"§\s*{number}\b",
    ]
    matches: list[re.Match[str]] = []
    for pattern in patterns:
        matches.extend(re.finditer(pattern, source_text, re.IGNORECASE))

    if not matches:
        title = (article.title or "").strip()
        if title:
            pos = source_text.lower().find(title.lower()[:80])
            if pos >= 0:
                start = max(0, pos - window_chars)
                end = min(len(source_text), pos + window_chars)
                return source_text[start:end]
        return source_text[: window_chars * 2]

    snippets: list[str] = []
    seen: set[tuple[int, int]] = set()
    for match in sorted(matches, key=lambda item: item.start())[:2]:
        start = max(0, match.start() - window_chars)
        end = min(len(source_text), match.end() + window_chars)
        key = (start, end)
        if key in seen:
            continue
        seen.add(key)
        snippets.append(f"--- context around offset {match.start()} ---\n{source_text[start:end]}")
    return "\n\n".join(snippets)


def _repair_empty_article_with_llm(
    *,
    law: ExtractedLaw,
    article: ExtractedArticle,
    index: int,
    source_text: str,
    previous_article_number: str | None,
    next_article_number: str | None,
) -> ExtractedArticle | None:
    cfg = get_ingestion_config()
    raw_context = _article_context_window(source_text, article)
    payload = {
        "index": index,
        "law_title": law.title,
        "country_code": law.country_code,
        "law_id": law.law_id,
        "article_number": article.article_number,
        "title": article.title,
        "issue": "missing textContent",
        "raw_context": raw_context,
        "previous_article_number": previous_article_number,
        "next_article_number": next_article_number,
    }

    try:
        resp = httpx.post(
            f"{cfg.llm_url.rstrip('/')}/ingestion/repair",
            json=payload,
            timeout=float(os.getenv("INGESTION_LLM_REPAIR_TIMEOUT_SECONDS", "75")),
        )
    except Exception as exc:
        if _llm_ingestion_fail_closed():
            raise HTTPException(
                status_code=502,
                detail=f"LLM ingestion repair failed for article {article.article_number}: {exc}",
            ) from exc
        logger.warning("LLM ingestion repair failed open for article %s: %s", article.article_number, exc)
        return None

    if resp.status_code != 200:
        if _llm_ingestion_fail_closed():
            raise HTTPException(
                status_code=502,
                detail=f"LLM ingestion repair service error for article {article.article_number}: {resp.text}",
            )
        logger.warning("LLM ingestion repair failed open with status %s", resp.status_code)
        return None

    data = resp.json()
    action = data.get("action")
    if action == "valid_empty_heading":
        return None
    if action != "repairable":
        logger.warning(
            "Dropping empty article %s after LLM repair action %s: %s",
            article.article_number,
            action,
            data.get("reason") or "",
        )
        return None

    repaired_text = str(data.get("text") or "").strip()
    if not _source_contains_span(raw_context, repaired_text):
        logger.warning(
            "Dropping empty article %s because LLM repair text was not an exact source span: %s",
            article.article_number,
            data.get("reason") or "",
        )
        return None

    repaired_number = str(data.get("article_number") or article.article_number).strip()
    if repaired_number != article.article_number:
        logger.warning(
            "Dropping empty article %s because LLM repair changed article number to %s: %s",
            article.article_number,
            repaired_number,
            data.get("reason") or "",
        )
        return None

    repaired_title = str(data.get("title") or article.title).strip()
    return ExtractedArticle(
        country_code=article.country_code,
        law_id=article.law_id,
        article_number=repaired_number,
        title=repaired_title,
        text=repaired_text,
        topics=article.topics or detect_topics(f"{repaired_title}\n{repaired_text}"),
    )


def _drop_empty_articles(laws: List[ExtractedLaw]) -> List[ExtractedLaw]:
    """
    Remove heading-only article candidates before ontology validation.

    PDF extraction can expose table-of-contents or amendment headings as
    sections with no body. Those are not valid ontology Article instances, but
    they should not block committing the real sections that do have text.
    """

    cleaned: List[ExtractedLaw] = []
    dropped = 0
    for law in laws:
        articles = [article for article in law.articles if _has_text_content(article)]
        dropped += len(law.articles) - len(articles)
        if articles:
            cleaned.append(
                ExtractedLaw(
                    country_code=law.country_code,
                    law_id=law.law_id,
                    title=law.title,
                    articles=articles,
                    effective_date=law.effective_date,
                    expiry_date=law.expiry_date,
                    lifecycle_status=law.lifecycle_status,
                    superseded_by_law_ids=list(law.superseded_by_law_ids),
                )
            )

    if dropped:
        logger.warning("Dropped %d heading-only extracted articles before ingestion validation.", dropped)
    return cleaned


def _repair_or_drop_empty_articles_with_llm(
    laws: List[ExtractedLaw],
    source_text: str,
) -> List[ExtractedLaw]:
    cleaned: List[ExtractedLaw] = []
    dropped = 0
    repaired = 0
    global_index = 0

    for law in laws:
        articles: list[ExtractedArticle] = []
        original_articles = list(law.articles)
        for idx, article in enumerate(original_articles):
            if _has_text_content(article):
                articles.append(article)
                global_index += 1
                continue

            previous_number = original_articles[idx - 1].article_number if idx > 0 else None
            next_number = (
                original_articles[idx + 1].article_number
                if idx + 1 < len(original_articles)
                else None
            )
            repaired_article = _repair_empty_article_with_llm(
                law=law,
                article=article,
                index=global_index,
                source_text=source_text,
                previous_article_number=previous_number,
                next_article_number=next_number,
            )
            global_index += 1
            if repaired_article is None:
                dropped += 1
                continue
            repaired += 1
            articles.append(repaired_article)

        if articles:
            cleaned.append(
                ExtractedLaw(
                    country_code=law.country_code,
                    law_id=law.law_id,
                    title=law.title,
                    articles=articles,
                    effective_date=law.effective_date,
                    expiry_date=law.expiry_date,
                    lifecycle_status=law.lifecycle_status,
                    superseded_by_law_ids=list(law.superseded_by_law_ids),
                )
            )

    if repaired or dropped:
        logger.warning(
            "LLM repaired %d empty extracted articles and confirmed %d as heading-only.",
            repaired,
            dropped,
        )
    return cleaned


def _llm_ingestion_split_enabled() -> bool:
    return _env_flag("INGESTION_LLM_SPLIT_ENABLED", "false")


def _split_merged_article_with_llm(
    *,
    law: ExtractedLaw,
    article: ExtractedArticle,
) -> list[ExtractedArticle] | None:
    """
    Ask the LLM to split a suspiciously long article body that likely contains
    multiple merged articles (e.g. when pypdf stripped intra-page newlines).

    Returns a non-empty list of replacement articles on success, or None to
    leave the original article unchanged.  Every returned article's text is
    validated as an exact substring of the original body before use.
    """
    cfg = get_ingestion_config()
    payload = {
        "law_title": law.title,
        "country_code": law.country_code,
        "law_id": law.law_id,
        "article_number": article.article_number,
        "title": article.title,
        "body": article.text,
    }

    try:
        resp = httpx.post(
            f"{cfg.llm_url.rstrip('/')}/ingestion/split",
            json=payload,
            timeout=float(os.getenv("INGESTION_LLM_SPLIT_TIMEOUT_SECONDS", "120")),
        )
    except Exception as exc:
        if _llm_ingestion_fail_closed():
            raise HTTPException(
                status_code=502,
                detail=f"LLM ingestion split failed for article {article.article_number}: {exc}",
            ) from exc
        logger.warning("LLM ingestion split failed open for article %s: %s", article.article_number, exc)
        return None

    if resp.status_code != 200:
        if _llm_ingestion_fail_closed():
            raise HTTPException(
                status_code=502,
                detail=f"LLM ingestion split service error for article {article.article_number}: {resp.text}",
            )
        logger.warning("LLM ingestion split failed open with status %s", resp.status_code)
        return None

    data = resp.json()
    action = data.get("action")

    if action == "single":
        return None

    if action != "split":
        logger.warning(
            "LLM split returned action=%r for article %s, keeping original",
            action,
            article.article_number,
        )
        return None

    result: list[ExtractedArticle] = []
    for item in data.get("articles") or []:
        art_num = str(item.get("article_number") or "").strip()
        art_title = str(item.get("title") or "").strip()
        art_text = str(item.get("text") or "").strip()

        if not art_num or not art_text:
            logger.warning(
                "LLM split returned empty article_number or text under article %s, skipping item",
                article.article_number,
            )
            continue

        if not _source_contains_span(article.text, art_text):
            logger.warning(
                "LLM split text for sub-article %s was not an exact span of parent %s body, skipping",
                art_num,
                article.article_number,
            )
            continue

        result.append(
            ExtractedArticle(
                country_code=article.country_code,
                law_id=article.law_id,
                article_number=art_num,
                title=art_title or f"Article {art_num}",
                text=art_text,
                topics=detect_topics(f"{art_title}\n{art_text}"),
            )
        )

    if not result:
        logger.warning(
            "LLM split produced no valid sub-articles for %s, keeping original",
            article.article_number,
        )
        return None

    logger.info(
        "LLM split article %s into %d articles: %s",
        article.article_number,
        len(result),
        [a.article_number for a in result],
    )
    return result


def _split_merged_articles_with_llm(laws: List[ExtractedLaw]) -> List[ExtractedLaw]:
    """
    Iterate over all extracted articles.  Any article whose body exceeds the
    configured threshold is sent to the LLM to check whether it contains
    multiple merged articles and should be split.
    """
    threshold = int(os.getenv("INGESTION_LLM_SPLIT_THRESHOLD", "2000"))
    result: List[ExtractedLaw] = []
    total_extra = 0

    for law in laws:
        new_articles: list[ExtractedArticle] = []
        for article in law.articles:
            if _article_needs_llm_split(article, threshold):
                split = _split_merged_article_with_llm(law=law, article=article)
                if split:
                    new_articles.extend(split)
                    total_extra += len(split) - 1
                    continue
            new_articles.append(article)
        result.append(
            ExtractedLaw(
                country_code=law.country_code,
                law_id=law.law_id,
                title=law.title,
                articles=new_articles,
                effective_date=law.effective_date,
                expiry_date=law.expiry_date,
                lifecycle_status=law.lifecycle_status,
                superseded_by_law_ids=list(law.superseded_by_law_ids),
            )
        )

    if total_extra:
        logger.info("LLM body-split produced %d additional articles.", total_extra)
    return result


def _prepare_extracted_laws_for_ingestion(
    laws: List[ExtractedLaw],
    source_text: str,
) -> List[ExtractedLaw]:
    original_article_count = sum(len(law.articles) for law in laws)
    laws = _filter_articles_for_ingestion_scope(laws)
    laws = _deduplicate_articles_by_number(laws)
    if _llm_ingestion_split_enabled():
        laws = _split_merged_articles_with_llm(laws)
        laws = _filter_articles_for_ingestion_scope(laws)
        laws = _deduplicate_articles_by_number(laws)
    if _llm_ingestion_repair_enabled():
        cleaned = _repair_or_drop_empty_articles_with_llm(laws, source_text)
    else:
        cleaned = _drop_empty_articles(laws)
    cleaned = _filter_articles_for_ingestion_scope(cleaned)
    cleaned = _deduplicate_articles_by_number(cleaned)
    if (laws or original_article_count) and not cleaned:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No extractable article text was found after removing heading-only sections.",
                "issues": ["All extracted article candidates were missing textContent or were outside ingestion scope."],
            },
        )
    _verify_extracted_laws_for_ingestion(cleaned, source_text)
    return cleaned


def _basic_article_extraction_issues(laws: List[ExtractedLaw]) -> List[str]:
    issues: List[str] = []
    for law in laws:
        signature = _document_signature_for_law_id(law.law_id)
        allowed_article_patterns = signature.allowed_article_patterns if signature is not None else ()
        stop_patterns = signature.stop_patterns if signature is not None else ()
        if not law.country_code or not law.law_id:
            issues.append(f"{law.title or 'law'} is missing country_code or law_id.")
        seen_numbers: set[str] = set()
        for article in law.articles:
            label = f"{law.law_id} article {article.article_number or '<missing>'}"
            number = (article.article_number or "").strip()
            title = (article.title or "").strip()
            text = (article.text or "").strip()
            if not number:
                issues.append(f"{label} is missing article_number.")
            elif (
                _MALFORMED_SINGLE_LETTER_SECTION_RE.match(number)
                or _INVALID_ARTICLE_NUMBER_RE.match(number)
                or not _VALID_ARTICLE_NUMBER_RE.match(number)
            ):
                issues.append(f"{label} has invalid article_number {number!r}.")
            else:
                normalised_number = _normalise_article_number(number)
                if normalised_number in seen_numbers:
                    issues.append(f"{label} duplicates article_number {number!r}.")
                seen_numbers.add(normalised_number)
            if not title:
                issues.append(f"{label} is missing title.")
            if not text:
                issues.append(f"{label} is missing textContent.")
            if allowed_article_patterns and not any(pattern.match(number) for pattern in allowed_article_patterns):
                issues.append(f"{label} is outside {law.law_id} ingestion scope.")
            if any(pattern.search(f"{title}\n{text}") for pattern in stop_patterns):
                issues.append(f"{label} contains text outside {law.law_id} ingestion scope.")
    return issues


def _verify_extracted_laws_for_ingestion(
    laws: List[ExtractedLaw],
    source_text: str,
) -> None:
    """
    Validate extracted law/article structures before RDF and vector writes.

    Deterministic schema checks always run. When
    ``INGESTION_LLM_VERIFY_ENABLED=true``, the extracted article attributes are
    sent in small batches to the LLM service for semantic boundary validation.
    """

    issues = _basic_article_extraction_issues(laws)
    if issues:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Extracted article structure failed deterministic validation.",
                "issues": issues[:20],
            },
        )

    if not laws or not _llm_ingestion_verify_all_enabled():
        return

    cfg = get_ingestion_config()
    llm_url = cfg.llm_url.rstrip("/")
    batch_size = _llm_ingestion_batch_size()
    source_excerpt = source_text[:4000]

    for law in laws:
        articles = list(law.articles)
        for start in range(0, len(articles), batch_size):
            batch = articles[start : start + batch_size]
            payload = {
                "law_title": law.title,
                "country_code": law.country_code,
                "law_id": law.law_id,
                "source_excerpt": source_excerpt,
                "articles": [
                    {
                        "index": start + offset,
                        "country_code": article.country_code,
                        "law_id": article.law_id,
                        "article_number": article.article_number,
                        "title": article.title,
                        "text": article.text,
                        "topics": article.topics,
                    }
                    for offset, article in enumerate(batch)
                ],
            }
            try:
                resp = httpx.post(
                    f"{llm_url}/ingestion/verify",
                    json=payload,
                    timeout=float(os.getenv("INGESTION_LLM_VERIFY_TIMEOUT_SECONDS", "300")),
                )
            except Exception as exc:
                if _llm_ingestion_fail_closed():
                    raise HTTPException(
                        status_code=502,
                        detail=f"LLM ingestion verification failed: {exc}",
                    ) from exc
                logger.warning("LLM ingestion verification failed open: %s", exc)
                return

            if resp.status_code != 200:
                if _llm_ingestion_fail_closed():
                    raise HTTPException(
                        status_code=502,
                        detail=f"LLM ingestion verification service error: {resp.text}",
                    )
                logger.warning("LLM ingestion verification failed open with status %s", resp.status_code)
                return

            data = resp.json()
            invalid = [
                item
                for item in data.get("items", [])
                if isinstance(item, dict) and item.get("valid") is not True
            ]
            if data.get("verdict") != "pass" or invalid:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "LLM rejected one or more extracted article structures.",
                        "law_id": law.law_id,
                        "invalid_items": invalid[:20],
                    },
                )


class UploadRequest(BaseModel):
    """Payload for uploading raw legal text for ingestion."""

    text: str = Field(..., description="Raw legal text or extracted document contents.")
    jurisdiction_hint: Optional[str] = Field(
        None,
        description="Optional jurisdiction hint (e.g. 'KSA', 'EU').",
    )
    language: Optional[str] = Field(
        None,
        description="Optional language hint (e.g. 'en', 'ar').",
    )
    law_family_hint: Optional[str] = Field(
        None,
        description="Optional law profile/family hint (e.g. 'HIPAA', 'HITECH', 'GDPR').",
    )
    file_path: Optional[str] = Field(
        None,
        description="Filesystem path to the uploaded document, if any.",
    )


class PreviewResponse(BaseModel):
    """Preview of an ingestion session."""

    session_id: str
    text: str
    jurisdiction_hint: Optional[str]
    law_family_hint: Optional[str] = None
    language: Optional[str]
    file_path: Optional[str] = None


class CommitResponse(BaseModel):
    """Response after committing an ingestion session."""

    session_id: str
    reasoner_refreshed: bool
    statuses_synced: bool
    indexed_chunks: Optional[int] = None
    vector_upserts: Optional[int] = None
    message: Optional[str] = None


class IndexResult(BaseModel):
    """Response after indexing a session's articles into RAG/vector."""

    session_id: str
    indexed_chunks: int
    vector_upserts: int
    message: Optional[str] = None


class CommitHints(BaseModel):
    """Optional hints for amendment-aware ingestion during commit."""

    supersedes_law_iri: Optional[str] = Field(None, description="IRI of the law being superseded by this ingestion.")
    supersedes_article_iri: Optional[str] = Field(None, description="IRI of an article being superseded.")
    amendment_of: Optional[str] = Field(None, description="IRI of the law this document amends.")


class SyncResult(BaseModel):
    """Result of a vector index synchronisation operation."""

    deleted: int
    upserted: int
    unchanged: int


class LawProfileRequest(BaseModel):
    """Body for POST /law-profile — create a user-defined law profile."""

    law_family: str = Field(..., description="Short identifier, e.g. 'CCPA'.")
    jurisdiction: str = Field(..., description="Canonical jurisdiction string, e.g. 'US_CCPA'.")
    legal_instrument: str = Field(..., description="Full legal name, e.g. 'California Consumer Privacy Act'.")
    citation_patterns: List[str] = Field(default_factory=list, description="Regex strings for citation detection.")
    provision_map: Dict[str, Any] = Field(default_factory=dict, description="Map of section numbers to ProvisionRule dicts.")
    iri_keywords: List[str] = Field(default_factory=list)
    query_label_aliases: List[str] = Field(default_factory=list)
    jurisdiction_aliases: List[str] = Field(default_factory=list)
    supersession_query_patterns: List[str] = Field(default_factory=list)
    conflict_law_pairs: List[List[str]] = Field(default_factory=list)
    consent_article_numbers: List[str] = Field(default_factory=list)
    document_law_id: Optional[str] = None
    document_strong_patterns: List[str] = Field(default_factory=list)
    document_allowed_article_patterns: List[str] = Field(default_factory=list)
    document_stop_patterns: List[str] = Field(default_factory=list)
    default_lifecycle_status: str = "Active"
    superseded_by_law_ids: List[str] = Field(default_factory=list)


class LawProfileResponse(BaseModel):
    """Serialisable representation of a LawProfile for API responses."""

    law_family: str
    jurisdiction: str
    legal_instrument: str
    citation_patterns: List[str]
    provision_map: Dict[str, Any]
    iri_keywords: List[str]
    query_label_aliases: List[str]
    jurisdiction_aliases: List[str]
    supersession_query_patterns: List[str]
    conflict_law_pairs: List[List[str]]
    consent_article_numbers: List[str]
    document_law_id: Optional[str] = None
    document_strong_patterns: List[str] = Field(default_factory=list)
    document_allowed_article_patterns: List[str] = Field(default_factory=list)
    document_stop_patterns: List[str] = Field(default_factory=list)
    default_lifecycle_status: str = "Active"
    superseded_by_law_ids: List[str] = Field(default_factory=list)
    builtin: bool = False
    is_builtin: bool = False


def _serialise_profile(profile, builtin: bool = False) -> LawProfileResponse:
    return LawProfileResponse(
        law_family=profile.law_family,
        jurisdiction=profile.jurisdiction,
        legal_instrument=profile.legal_instrument,
        citation_patterns=[p.pattern for p in profile.citation_patterns],
        provision_map={
            k: {
                "legal_topic": v.legal_topic,
                "legal_function": v.legal_function,
                "legal_instrument": v.legal_instrument,
            }
            for k, v in profile.provision_map.items()
        },
        iri_keywords=list(profile.iri_keywords),
        query_label_aliases=list(profile.query_label_aliases),
        jurisdiction_aliases=list(profile.jurisdiction_aliases),
        supersession_query_patterns=list(profile.supersession_query_patterns),
        conflict_law_pairs=[list(pair) for pair in profile.conflict_law_pairs],
        consent_article_numbers=sorted(profile.consent_article_numbers),
        document_law_id=profile.document_law_id,
        document_strong_patterns=[p.pattern for p in profile.document_strong_patterns],
        document_allowed_article_patterns=[p.pattern for p in profile.document_allowed_article_patterns],
        document_stop_patterns=[p.pattern for p in profile.document_stop_patterns],
        default_lifecycle_status=profile.default_lifecycle_status,
        superseded_by_law_ids=list(profile.superseded_by_law_ids),
        builtin=builtin,
        is_builtin=builtin,
    )


def _load_raw_user_profiles() -> List[Dict[str, Any]]:
    if not _CONFIG_PATH.exists():
        return []
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_raw_user_profiles(profiles: List[Dict[str, Any]]) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(profiles, indent=2, ensure_ascii=False), encoding="utf-8")


app = FastAPI(
    title="Legal Auditor Ingestion Service",
    version="0.1.0",
    description=(
        "Ingestion service responsible for accepting legal documents, "
        "providing preview structures, and coordinating ontology updates."
    ),
)

default_origins = ["http://localhost:4173"]
extra_origins = get_ingestion_config().gateway_url
if extra_origins and extra_origins not in default_origins:
    default_origins.append(extra_origins)

app.add_middleware(
    CORSMiddleware,
    allow_origins=default_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BOOTSTRAP_ONTOLOGY_INDEX = os.getenv("INGESTION_BOOTSTRAP_ONTOLOGY_INDEX", "true").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
BOOTSTRAP_BATCH_SIZE = int(os.getenv("INGESTION_BOOTSTRAP_BATCH_SIZE", "50"))
REQUIRE_COMPLETE_CHUNKS = (
    os.getenv("INGESTION_REQUIRE_COMPLETE_CHUNKS", "true").lower()
    in {"1", "true", "yes", "on"}
)


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _llm_ingestion_repair_enabled() -> bool:
    return _env_flag("INGESTION_LLM_VERIFY_ENABLED", "false")


def _llm_ingestion_verify_all_enabled() -> bool:
    return _env_flag("INGESTION_LLM_VERIFY_ALL_ENABLED", "false")


def _llm_ingestion_fail_closed() -> bool:
    return _env_flag("INGESTION_LLM_VERIFY_FAIL_CLOSED", "true")


def _llm_ingestion_batch_size() -> int:
    try:
        return max(1, int(os.getenv("INGESTION_LLM_VERIFY_BATCH_SIZE", "8")))
    except ValueError:
        return 8


_SESSIONS: Dict[str, UploadRequest] = {}


@dataclass(frozen=True)
class DocumentProfileSignature:
    law_id: str
    law_family: str
    jurisdiction: str
    lifecycle_status: str
    strong_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    citation_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    article_number_pattern: re.Pattern[str] | None = None
    allowed_article_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    stop_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    filename_patterns: tuple[re.Pattern[str], ...] = field(default_factory=tuple)
    superseded_by_law_ids: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class DocumentProfileMatch:
    law_id: str
    law_family: str
    jurisdiction: str
    lifecycle_status: str
    score: float
    evidence: tuple[str, ...]


_DOCUMENT_PROFILE_SIGNATURES: tuple[DocumentProfileSignature, ...] = (
    DocumentProfileSignature(
        law_id="HIPAA_CFR_164",
        law_family="HIPAA",
        jurisdiction="US_HIPAA",
        lifecycle_status="Active",
        strong_patterns=(
            re.compile(r"\bpart\s+164\b", re.IGNORECASE),
            re.compile(r"\bsubpart\s+[ce]\s+of\s+part\s+164\b", re.IGNORECASE),
            re.compile(r"\bsecurity standards for the protection of electronic protected health information\b", re.IGNORECASE),
            re.compile(r"\bprivacy of individually identifiable health information\b", re.IGNORECASE),
        ),
        citation_patterns=(
            re.compile(r"(?:§|\bsection\b)?\s*164\.\d{3}(?:\([a-z0-9]+\))?", re.IGNORECASE),
        ),
        article_number_pattern=re.compile(r"^164\.\d{3}(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        allowed_article_patterns=(
            re.compile(r"^164\.\d{3}(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        ),
        filename_patterns=(
            re.compile(r"\bcfr\b.*\b164\b|\b164\b.*\bcfr\b", re.IGNORECASE),
        ),
    ),
    DocumentProfileSignature(
        law_id="HIPAA_1996",
        law_family="HIPAA",
        jurisdiction="US_HIPAA",
        lifecycle_status="Superseded",
        strong_patterns=(
            re.compile(r"\bpublic\s+law\s+104\s*[-–±]\s*191\b", re.IGNORECASE),
            re.compile(r"\baug\.?\s+21,\s+1996\b", re.IGNORECASE),
            re.compile(r"\bhealth insurance portability and accountability act of 1996\b", re.IGNORECASE),
            re.compile(r"\b104th\s+congress\b", re.IGNORECASE),
        ),
        citation_patterns=(
            re.compile(r"\bsec(?:tion)?\.?\s+\d{1,5}[a-z]?(?:\([a-z0-9]+\))?", re.IGNORECASE),
        ),
        article_number_pattern=re.compile(r"^\d{1,5}[a-z]?(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        allowed_article_patterns=(
            re.compile(r"^\d{1,5}[a-z]?(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        ),
        filename_patterns=(
            re.compile(r"\bhip+a?a?\b.*\b1996\b|\b1996\b.*\bhip+a?a?\b", re.IGNORECASE),
        ),
        superseded_by_law_ids=("HITECH_2009",),
    ),
    DocumentProfileSignature(
        law_id="HITECH_2009",
        law_family="HITECH",
        jurisdiction="US_HIPAA",
        lifecycle_status="Active",
        strong_patterns=(
            re.compile(r"\bhitech\b", re.IGNORECASE),
            re.compile(r"\bhealth information technology for economic and clinical health\b", re.IGNORECASE),
            re.compile(r"\bamerican recovery and reinvestment act\b", re.IGNORECASE),
            re.compile(r"\bpublic\s+law\s+111\s*[-–]\s*5\b", re.IGNORECASE),
            re.compile(r"\bh\.?\s*r\.?\s*1\b", re.IGNORECASE),
            re.compile(r"\btitle\s+xiii\b", re.IGNORECASE),
        ),
        citation_patterns=(
            re.compile(r"\b(?:sec(?:tion)?\.?\s*)?134(?:0[0-9]|1[0-1]|2[1-4])(?:\([a-z0-9]+\))?\b", re.IGNORECASE),
        ),
        article_number_pattern=re.compile(r"^134(?:0[0-9]|1[0-1]|2[1-4])(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        allowed_article_patterns=(
            re.compile(r"^134(?:0[0-9]|1[0-1]|2[1-4])(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        ),
        stop_patterns=(_HITECH_STOP_RE,),
        filename_patterns=(
            re.compile(r"\bhitech\b|\bhip+a?a?\b.*\b2009\b|\b2009\b.*\bhip+a?a?\b", re.IGNORECASE),
        ),
    ),
    DocumentProfileSignature(
        law_id="GDPR",
        law_family="GDPR",
        jurisdiction="EU",
        lifecycle_status="Active",
        strong_patterns=(
            re.compile(r"\bgeneral data protection regulation\b", re.IGNORECASE),
            re.compile(r"\bregulation\s*\(eu\)\s*2016/679\b", re.IGNORECASE),
            re.compile(r"\bgdpr\b", re.IGNORECASE),
        ),
        citation_patterns=(
            re.compile(r"\barticle\s+\d{1,3}\b", re.IGNORECASE),
            re.compile(r"\bart\.?\s+\d{1,3}\b", re.IGNORECASE),
        ),
        article_number_pattern=re.compile(r"^\d{1,3}(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        allowed_article_patterns=(
            re.compile(r"^\d{1,3}(?:\([a-z0-9]+\))?$", re.IGNORECASE),
        ),
        filename_patterns=(
            re.compile(r"\bgdpr\b", re.IGNORECASE),
        ),
    ),
)


def _normalise_profile_law_id(value: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", (value or "").upper()).strip("_")


def _generic_signature_from_law_profile(profile) -> DocumentProfileSignature:
    law_id = _normalise_profile_law_id(profile.document_law_id or profile.law_family)
    aliases = [
        profile.law_family,
        profile.legal_instrument,
        *list(profile.query_label_aliases),
    ]
    strong_patterns = tuple(profile.document_strong_patterns) or tuple(
        re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
        for alias in aliases
        if alias and len(str(alias).strip()) >= 2
    )
    filename_patterns = tuple(
        re.compile(rf"\b{re.escape(alias)}\b", re.IGNORECASE)
        for alias in [profile.law_family, *list(profile.query_label_aliases)]
        if alias and len(str(alias).strip()) >= 2
    )
    return DocumentProfileSignature(
        law_id=law_id,
        law_family=profile.law_family,
        jurisdiction=profile.jurisdiction,
        strong_patterns=strong_patterns,
        citation_patterns=tuple(profile.citation_patterns),
        article_number_pattern=None,
        allowed_article_patterns=tuple(profile.document_allowed_article_patterns),
        stop_patterns=tuple(profile.document_stop_patterns),
        filename_patterns=filename_patterns,
        lifecycle_status=profile.default_lifecycle_status or "Active",
        superseded_by_law_ids=tuple(profile.superseded_by_law_ids),
    )


def _document_profile_signatures() -> tuple[DocumentProfileSignature, ...]:
    signatures: list[DocumentProfileSignature] = list(_DOCUMENT_PROFILE_SIGNATURES)
    known_law_ids = {signature.law_id.upper() for signature in signatures}
    for profile in LAW_PROFILES:
        law_id = _normalise_profile_law_id(profile.document_law_id or profile.law_family)
        if not law_id or law_id in known_law_ids or profile in _BUILTIN_PROFILES:
            continue
        signatures.append(_generic_signature_from_law_profile(profile))
        known_law_ids.add(law_id)
    return tuple(signatures)


def _document_signature_for_law_id(law_id: str) -> Optional[DocumentProfileSignature]:
    normalized = _normalise_profile_law_id(law_id)
    for signature in _document_profile_signatures():
        if signature.law_id.upper() == normalized:
            return signature
    return None


def _document_profile_hint_score(signature: DocumentProfileSignature, law_family_hint: str, jurisdiction: str) -> float:
    score = 0.0
    normalized_hint = re.sub(r"[^A-Z0-9]+", "_", (law_family_hint or "").upper()).strip("_")
    if normalized_hint == signature.law_id.upper():
        score += 12.0
    elif normalized_hint == signature.law_family.upper():
        # User-selected exact profiles such as HITECH/GDPR should outweigh
        # incidental cross-references. HIPAA is a broad family, so keep it weak
        # and let content distinguish HIPAA public law from HIPAA CFR Part 164.
        score += 1.0 if normalized_hint == "HIPAA" else 12.0
    if jurisdiction and jurisdiction == signature.jurisdiction:
        score += 0.5
    return score


def _score_document_profile(
    signature: DocumentProfileSignature,
    *,
    text: str,
    normalized_filename: str,
    law_family_hint: str,
    jurisdiction: str,
) -> DocumentProfileMatch:
    evidence: list[str] = []
    score = _document_profile_hint_score(signature, law_family_hint, jurisdiction)
    if score:
        evidence.append("hint")

    for pattern in signature.strong_patterns:
        if pattern.search(text):
            score += 5.0
            evidence.append(f"strong:{pattern.pattern}")

    citation_matches = 0
    for pattern in signature.citation_patterns:
        found = pattern.findall(text)
        count = len(found)
        if count:
            citation_matches += count
            score += min(9.0, 3.0 + count * 0.25)
            evidence.append(f"citation:{pattern.pattern}:{count}")

    for pattern in signature.filename_patterns:
        if pattern.search(normalized_filename):
            score += 0.5
            evidence.append(f"filename:{pattern.pattern}")

    if signature.article_number_pattern and citation_matches >= 3:
        score += 2.0
        evidence.append("article-pattern")

    return DocumentProfileMatch(
        law_id=signature.law_id,
        law_family=signature.law_family,
        jurisdiction=signature.jurisdiction,
        lifecycle_status=signature.lifecycle_status,
        score=score,
        evidence=tuple(evidence),
    )


def _detect_document_profile(
    *,
    text: str,
    filename: str = "",
    law_family_hint: str = "",
    jurisdiction_hint: str = "",
) -> Optional[DocumentProfileMatch]:
    content = (text or "")[:12000]
    normalized_filename = re.sub(r"[^a-z0-9]+", " ", (filename or "").lower())
    jurisdiction = (jurisdiction_hint or "").upper()
    matches = sorted(
        (
            _score_document_profile(
                signature,
                text=content,
                normalized_filename=normalized_filename,
                law_family_hint=law_family_hint,
                jurisdiction=jurisdiction,
            )
            for signature in _document_profile_signatures()
        ),
        key=lambda item: item.score,
        reverse=True,
    )
    if not matches or matches[0].score < 5.0:
        return None
    if len(matches) > 1 and matches[0].score - matches[1].score < 2.0:
        logger.warning(
            "Ambiguous law document profile: %s=%.2f vs %s=%.2f",
            matches[0].law_id,
            matches[0].score,
            matches[1].law_id,
            matches[1].score,
        )
        return None
    return matches[0]


def _is_chunk_complete(chunk: Dict[str, Any]) -> bool:
    """
    Ensure the chunk carries jurisdiction, topic, and status before indexing.

    Missing metadata should prevent the chunk from entering the RAG/vector
    indexes to avoid retrieval of incomplete material.
    """

    if not REQUIRE_COMPLETE_CHUNKS:
        return True

    for key in ("jurisdiction", "topic", "status"):
        value = chunk.get(key)
        if value is None:
            return False
        if isinstance(value, str) and not value.strip():
            return False
    return True


def _lifecycle_status_for_law_id(law_id: str) -> str:
    signature = _document_signature_for_law_id(law_id)
    if signature is not None:
        return signature.lifecycle_status
    normalized = (law_id or "").upper()
    if "HIPAA_TEST_PRIVACY_2021" in normalized:
        return "Deprecated"
    return "Active"


def _annotate_laws_with_document_profile(laws: List[ExtractedLaw]) -> List[ExtractedLaw]:
    annotated: list[ExtractedLaw] = []
    for law in laws:
        signature = _document_signature_for_law_id(law.law_id)
        lifecycle_status = law.lifecycle_status or (
            signature.lifecycle_status if signature is not None else _lifecycle_status_for_law_id(law.law_id)
        )
        superseded_by_law_ids = list(law.superseded_by_law_ids)
        if signature is not None:
            for superseding_law_id in signature.superseded_by_law_ids:
                if superseding_law_id not in superseded_by_law_ids:
                    superseded_by_law_ids.append(superseding_law_id)
        annotated.append(
            ExtractedLaw(
                country_code=law.country_code,
                law_id=law.law_id,
                title=law.title,
                articles=law.articles,
                effective_date=law.effective_date,
                expiry_date=law.expiry_date,
                lifecycle_status=lifecycle_status,
                superseded_by_law_ids=superseded_by_law_ids,
            )
        )
    return annotated


def _looks_like_hipaa_cfr_164_document(
    *,
    text_lower: str,
    normalized_filename_lower: str,
    jurisdiction: str,
) -> bool:
    """Detect active HIPAA 45 CFR Part 164 sources at document-routing time."""

    if re.search(r"\b45\s*c\.?f\.?r\.?\s*(?:§|section)?\s*164\.\d{3}\b", text_lower, re.IGNORECASE):
        return True
    if re.search(r"(?:^|[^\w])\s*164\.\d{3}\b", text_lower, re.IGNORECASE):
        return True
    if "part 164" in text_lower:
        return True
    if "security standards for the protection of electronic protected health information" in text_lower:
        return True
    if "privacy of individually identifiable health information" in text_lower:
        return True
    if jurisdiction == "US_HIPAA" and (
        ("privacy rule" in text_lower or "security rule" in text_lower) and "164" in text_lower
    ):
        return True

    return False


def _derive_law_id_for_session(session_id: str, req: UploadRequest) -> str:
    """
    Derive a stable, meaningful law identifier for a session.

    - For KSA PDPL documents, prefer a ``PDPL_<year>`` identifier when the
      year can be inferred from the uploaded filename.
    - Otherwise, if a file path is known, derive an identifier from its stem.
    - Fall back to a session-based identifier.
    """

    default_id = f"SESSION_{session_id.replace('-', '_')}"

    text_lower = (req.text or "").lower()
    jurisdiction = (req.jurisdiction_hint or "").upper()
    filename_lower = Path(req.file_path).name.lower() if req.file_path else ""
    normalized_filename_lower = re.sub(r"[^a-z0-9]+", " ", filename_lower)

    law_family_hint = (req.law_family_hint or "").strip()
    profile_match = _detect_document_profile(
        text=req.text or "",
        filename=filename_lower,
        law_family_hint=law_family_hint,
        jurisdiction_hint=jurisdiction,
    )
    if profile_match is not None:
        logger.info(
            "Detected law profile %s for session %s (score=%.2f, evidence=%s)",
            profile_match.law_id,
            session_id,
            profile_match.score,
            ", ".join(profile_match.evidence[:5]),
        )
        return profile_match.law_id

    law_family_key = re.sub(r"[^A-Z0-9]+", "_", law_family_hint.upper()).strip("_")
    if law_family_key:
        builtin_law_ids = {
            "HITECH": "HITECH_2009",
            "GDPR": "GDPR",
            "PDPL": "PDPL",
        }
        if law_family_key == "HIPAA":
            if _looks_like_hipaa_cfr_164_document(
                text_lower=text_lower,
                normalized_filename_lower=normalized_filename_lower,
                jurisdiction=jurisdiction,
            ):
                return "HIPAA_CFR_164"
            if (
                re.search(r"\b45\s*c\.?f\.?r\.?\s*(?:§|section)?\s*164\.\d{3}\b", text_lower, re.IGNORECASE)
                or "privacy rule" in text_lower
                or "security rule" in text_lower
                or "subpart c of part 164" in text_lower
                or "subpart e of part 164" in text_lower
            ):
                return "HIPAA_CFR_164"
            return "HIPAA_1996"
        if law_family_key in builtin_law_ids:
            return builtin_law_ids[law_family_key]

        for profile in LAW_PROFILES:
            if profile.law_family.upper() == law_family_hint.upper():
                return law_family_key

    # Special handling for the KSA Personal Data Protection Law (PDPL).
    if jurisdiction == "KSA" and "personal data protection law" in text_lower:
        year: Optional[str] = None
        if req.file_path:
            stem = Path(req.file_path).stem
            match = re.search(r"(20\d{2})", stem)
            if match:
                year = match.group(1)
        if year:
            return f"PDPL_{year}"
        return "PDPL"

    # HITECH detection must run before generic HIPAA detection because HITECH
    # text repeatedly mentions HIPAA privacy/security law.
    if (
        "hitech act" in text_lower
        or "health information technology for economic and clinical health" in text_lower
        or "american recovery and reinvestment act" in text_lower
        or "public law 111" in text_lower
        or "section 13401" in text_lower
        or "section 13402" in text_lower
        or "sec. 13401" in text_lower
        or "sec. 13402" in text_lower
        or "hitech" in filename_lower
        or (
            jurisdiction == "US_HIPAA"
            and "2009" in normalized_filename_lower.split()
            and ("hipaa" in normalized_filename_lower or "hippa" in normalized_filename_lower)
        )
    ):
        return "HITECH_2009"

    # HIPAA detection — stable identifier regardless of filename.
    if _looks_like_hipaa_cfr_164_document(
        text_lower=text_lower,
        normalized_filename_lower=normalized_filename_lower,
        jurisdiction=jurisdiction,
    ):
        return "HIPAA_CFR_164"

    if (
        re.search(r"\b45\s*c\.?f\.?r\.?\s*(?:§|section)?\s*164\.\d{3}\b", text_lower, re.IGNORECASE)
        or (
            jurisdiction == "US_HIPAA"
            and ("privacy rule" in text_lower or "security rule" in text_lower)
            and "part 164" in text_lower
        )
    ):
        return "HIPAA_CFR_164"

    if (
        "health insurance portability" in text_lower
        or "hipaa" in text_lower
        or "42 usc" in text_lower
        or (
            jurisdiction == "US_HIPAA"
            and "1996" in normalized_filename_lower.split()
            and ("hipaa" in normalized_filename_lower or "hippa" in normalized_filename_lower)
        )
    ):
        return "HIPAA_1996"

    # GDPR detection (explicit text or filename cues).
    if "gdpr" in text_lower or "general data protection regulation" in text_lower:
        return "GDPR"
    if req.file_path:
        stem_lower = Path(req.file_path).stem.lower()
        if "gdpr" in stem_lower:
            return "GDPR"

    # Generic filename-based identifier for other laws.
    if req.file_path:
        cleaned = _normalise_law_id_from_upload_stem(
            Path(req.file_path).stem,
            jurisdiction_hint=jurisdiction,
        )
        if cleaned:
            return cleaned

    return default_id


def _normalise_law_id_from_upload_stem(
    stem: str,
    *,
    jurisdiction_hint: str = "",
) -> str:
    """
    Convert an uploaded document stem into a stable law id.

    Upload storage names include operational metadata such as jurisdiction
    prefix and UTC timestamp. Those must not become ontology identifiers for
    arbitrary new laws.
    """

    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", stem or "").strip("_")
    if not cleaned:
        return ""

    cleaned = re.sub(r"_20\d{6}T\d{6}Z$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"_\d{8}T\d{6}Z$", "", cleaned, flags=re.IGNORECASE)

    prefixes = []
    hint = (jurisdiction_hint or "").strip("_").upper()
    if hint:
        prefixes.append(hint)
    prefixes.extend(["US_HIPAA", "KSA", "EU", "US", "UNK"])
    for prefix in sorted(set(prefixes), key=len, reverse=True):
        cleaned = re.sub(rf"^{re.escape(prefix)}_", "", cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned.upper()


def _build_chunks_from_laws(laws) -> list[dict]:
    """
    Build chunk payloads from extracted law/article structures.
    """
    chunks = []
    for law in laws:
        law_identifier = law_iri(law.country_code, law.law_id)
        lifecycle_status = law.lifecycle_status or _lifecycle_status_for_law_id(law.law_id)
        for article in law.articles:
            if not article.text or not article.text.strip():
                logger.warning(
                    "Skipping article %s with empty text for law %s",
                    article.article_number,
                    law_identifier,
                )
                continue
            article_title = (article.title or f"Article {article.article_number}").strip()
            article_text = article.text.strip()

            topics = list(article.topics or [])
            if not topics:
                topics = detect_topics(f"{article_title} {article_text}")
            topic = topics[0] if topics else "DataPrivacy"
            legal_metadata = classify_legal_metadata(
                title=article_title,
                text=article_text,
                law_hint=law.law_id,
                jurisdiction_hint=law.country_code,
                article_number_hint=article.article_number,
                topic_hint=topic,
                status_hint=lifecycle_status,
            )

            article_chunks = build_hierarchical_article_chunks(
                law_iri=law_identifier,
                article_number=article.article_number,
                article_title=article_title,
                article_text=article_text,
                topic=topic,
                jurisdiction=law.country_code,
                status=lifecycle_status,
            )

            for candidate in article_chunks:
                candidate["topics"] = topics
                candidate["legal_metadata"] = legal_metadata.model_dump(mode="json")
                if not _is_chunk_complete(candidate):
                    logger.warning(
                        "Skipping chunk %s because required metadata is missing (jurisdiction/topic/status)",
                        candidate.get("id"),
                    )
                    continue
                chunks.append(candidate)
    return chunks


def _index_chunks_into_services(chunks: list[dict], req: UploadRequest) -> tuple[int, int]:
    """
    Send chunks to RAG and vector services.
    Returns (rag_indexed, vector_upserts).
    """

    rag_indexed = 0
    vector_upserts = 0
    if not chunks:
        return rag_indexed, vector_upserts

    cfg = get_ingestion_config()
    rag_url = cfg.rag_url.rstrip("/")
    vector_url = cfg.vector_url.rstrip("/")
    law_iris = sorted({str(c.get("law_iri", "")).strip() for c in chunks if c.get("law_iri")})

    # Clean old index entries for the same laws before upserting fresh chunks.
    # This keeps article-level retrieval consistent after repeated ingestion.
    if law_iris:
        try:
            httpx.post(
                f"{rag_url}/delete_by_law_iris",
                json={"law_iris": law_iris},
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.warning("RAG delete_by_law_iris failed: %s", exc)
        try:
            httpx.post(
                f"{vector_url}/delete_by_law_iris",
                json={"law_iris": law_iris},
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.warning("Vector delete_by_law_iris failed: %s", exc)

    try:
        payload = {"chunks": chunks}
        resp = httpx.post(
            f"{rag_url}/index",
            json=payload,
            timeout=30.0,
        )
        if resp.status_code == 200:
            rag_indexed = len(chunks)
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to index ingested laws into RAG: %s", exc)

    for chunk in chunks:
        try:
            upsert_body = {
                "id": chunk["id"],
                "text": chunk["text"],
                "payload": {
                    "law_iri": chunk["law_iri"],
                    "article_number": chunk["article_number"],
                    "jurisdiction": chunk["jurisdiction"],
                    "topic": chunk["topic"],
                    "article_title": chunk.get("article_title"),
                    "paragraph_idx": chunk.get("paragraph_idx"),
                    "status": chunk["status"],
                    "page_number": None,
                    "pageindex_node_id": f"{chunk['law_iri']}#art-{chunk['article_number']}",
                    "source_uri": req.file_path,
                    **(chunk.get("legal_metadata") or {}),
                },
            }
            resp = httpx.post(
                f"{vector_url}/upsert",
                json=upsert_body,
                timeout=30.0,
            )
            if resp.status_code == 200:
                vector_upserts += 1
        except Exception as exc:  # pragma: no cover - network-specific
            logger.error(
                "Failed to upsert chunk %s into vector-service: %s",
                chunk["id"],
                exc,
            )

    return rag_indexed, vector_upserts


def _delete_superseded_vectors(superseded_iris: List[str]) -> None:
    """Delete RAG/vector entries for the given superseded law IRIs."""
    if not superseded_iris:
        return
    cfg = get_ingestion_config()
    rag_url = cfg.rag_url.rstrip("/")
    vector_url = cfg.vector_url.rstrip("/")
    try:
        httpx.post(
            f"{rag_url}/delete_by_law_iris",
            json={"law_iris": superseded_iris},
            timeout=30.0,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.warning("RAG delete_by_law_iris for superseded laws failed: %s", exc)
    try:
        httpx.post(
            f"{vector_url}/delete_by_law_iris",
            json={"law_iris": superseded_iris},
            timeout=30.0,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.warning("Vector delete_by_law_iris for superseded laws failed: %s", exc)


def _verify_new_chunks_searchable(chunks: list[dict]) -> bool:
    """
    Confirm at least one newly indexed chunk can be retrieved before deleting
    superseded vectors. This is intentionally a count-style check, not a ranking
    quality assertion.
    """

    if not chunks:
        return False

    cfg = get_ingestion_config()
    rag_url = cfg.rag_url.rstrip("/")
    sample = next((c for c in chunks if c.get("law_iri")), chunks[0])
    law_iri_value = str(sample.get("law_iri", "")).strip()
    if not law_iri_value:
        return False

    payload = {
        "query": str(sample.get("text", ""))[:500],
        "topic": sample.get("topic") or "UnknownTopic",
        "jurisdiction": sample.get("jurisdiction"),
        "law_iris": [law_iri_value],
        "article_number": sample.get("article_number"),
        "law_statuses": [{"law_iri": law_iri_value, "status": "Active"}],
        "max_chunks": 1,
    }
    try:
        resp = httpx.post(
            f"{rag_url}/retrieve",
            json=payload,
            timeout=30.0,
        )
        if resp.status_code != 200:
            logger.warning(
                "Post-upsert searchability check failed with status %s",
                resp.status_code,
            )
            return False
        data = resp.json()
        return len(data.get("chunks", [])) > 0 if isinstance(data, dict) else False
    except Exception as exc:  # pragma: no cover - network-specific
        logger.warning("Post-upsert searchability check failed: %s", exc)
        return False


def _do_index_sync() -> SyncResult:
    """
    Delete non-Active law IRIs from RAG/vector indexes and re-upsert Active ones.

    Used both by the POST /index/sync endpoint and as a recovery path when
    vector upserts fail during commit.
    """
    cfg = get_ingestion_config()
    reasoner_url = cfg.reasoner_url.rstrip("/")
    rag_url = cfg.rag_url.rstrip("/")
    vector_url = cfg.vector_url.rstrip("/")

    statuses: Dict[str, str] = {}
    try:
        resp = httpx.get(
            f"{reasoner_url}/statuses",
            params={"force_refresh": False},
            timeout=30.0,
        )
        if resp.status_code == 200:
            payload = resp.json()
            entries = (
                payload.get("statuses", [])
                if isinstance(payload, dict)
                else payload
                if isinstance(payload, list)
                else []
            )
            for entry in entries:
                iri = entry.get("law_iri") or entry.get("iri") or ""
                status = entry.get("status", "")
                if iri:
                    statuses[iri] = status
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to get statuses from reasoner during index sync: %s", exc)

    deleted = 0
    upserted = 0
    non_active_iris = [iri for iri, s in statuses.items() if s != "Active"]
    if non_active_iris:
        try:
            httpx.post(
                f"{rag_url}/delete_by_law_iris",
                json={"law_iris": non_active_iris},
                timeout=30.0,
            )
            httpx.post(
                f"{vector_url}/delete_by_law_iris",
                json={"law_iris": non_active_iris},
                timeout=30.0,
            )
            deleted = len(non_active_iris)
        except Exception as exc:  # pragma: no cover - network-specific
            logger.error("Failed to delete non-Active IRIs during index sync: %s", exc)

    ontology_path = cfg.ontology_file
    if ontology_path.exists():
        try:
            articles = extract_article_chunks_from_ontology(ontology_path)
            active_iris = {iri for iri, s in statuses.items() if s == "Active"}
            active_articles = [a for a in articles if a.law_iri in active_iris] if active_iris else articles
            if active_articles:
                _sync_articles_into_indexes(active_articles)
                upserted = len(active_articles)
        except Exception as exc:  # pragma: no cover - parse/network-specific
            logger.error("Failed to re-upsert Active articles during index sync: %s", exc)

    unchanged = max(0, len(statuses) - deleted)
    return SyncResult(deleted=deleted, upserted=upserted, unchanged=unchanged)


@app.get("/health")
def health() -> Dict[str, Any]:
    """Basic health endpoint."""

    cfg = get_ingestion_config()
    return {
        "status": "ok",
        "ontology_file": str(cfg.ontology_file),
        "gateway_url": cfg.gateway_url,
        "graphdb_url": cfg.graphdb_url,
        "graphdb_repository_id": cfg.graphdb_repository_id,
        "reasoner_url": cfg.reasoner_url,
        "ingestion_url": cfg.ingestion_url,
        "ontology_is_source_of_truth": cfg.ontology_is_source_of_truth,
    }


@app.get("/law-profiles", response_model=List[LawProfileResponse])
def list_law_profiles() -> List[LawProfileResponse]:
    """Return all law profiles — built-in first, then user-defined."""
    builtin_families = {p.law_family for p in _BUILTIN_PROFILES}
    return [_serialise_profile(p, builtin=p.law_family in builtin_families) for p in LAW_PROFILES]


@app.post("/law-profile", response_model=LawProfileResponse, status_code=201)
def create_law_profile(body: LawProfileRequest) -> LawProfileResponse:
    """Create a user-defined law profile and persist it to config/law_profiles.json."""
    builtin_families = {p.law_family for p in _BUILTIN_PROFILES}
    if body.law_family in builtin_families:
        raise HTTPException(status_code=409, detail=f"Built-in profile '{body.law_family}' cannot be overwritten.")

    existing = _load_raw_user_profiles()
    if any(p.get("law_family") == body.law_family for p in existing):
        raise HTTPException(status_code=409, detail=f"Profile '{body.law_family}' already exists.")

    new_entry = body.model_dump()
    existing.append(new_entry)
    _save_raw_user_profiles(existing)
    reload_profiles()

    new_profile = _profile_from_dict(new_entry)
    return _serialise_profile(new_profile, builtin=False)


@app.delete("/law-profile/{law_family}", status_code=200)
def delete_law_profile(law_family: str) -> Dict[str, Any]:
    """Delete a user-defined law profile. Built-in profiles cannot be deleted."""
    builtin_families = {p.law_family for p in _BUILTIN_PROFILES}
    if law_family in builtin_families:
        raise HTTPException(status_code=403, detail=f"Built-in profile '{law_family}' cannot be deleted.")

    existing = _load_raw_user_profiles()
    updated = [p for p in existing if p.get("law_family") != law_family]
    if len(updated) == len(existing):
        raise HTTPException(status_code=404, detail=f"Profile '{law_family}' not found.")

    _save_raw_user_profiles(updated)
    reload_profiles()
    return {"deleted": law_family, "active_profiles": len(LAW_PROFILES)}


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> Dict[str, Any]:
    """Reload ingestion-service profile state from config/law_profiles.json."""

    reload_profiles()
    return {"status": "ok", "active_profiles": len(LAW_PROFILES)}


@app.post("/upload", response_model=PreviewResponse)
async def upload(
    file: Optional[UploadFile] = File(
        None, description="Optional uploaded legal document (text)."
    ),
    text: Optional[str] = Form(
        None, description="Raw legal text (used when no file is provided)."
    ),
    jurisdiction_hint: Optional[str] = Form(
        None, description="Optional jurisdiction hint (e.g. 'KSA', 'EU')."
    ),
    law_family_hint: Optional[str] = Form(
        None, description="Optional law family/profile hint (e.g. 'HIPAA', 'HITECH', 'GDPR')."
    ),
    language: Optional[str] = Form(
        None, description="Optional language hint (e.g. 'en', 'ar')."
    ),
) -> PreviewResponse:
    """
    Start a new ingestion session from an uploaded file or raw text.

    For now this stores the text content and metadata; later stages will attach
    structured law/article extraction results.
    """

    if file is None and (text is None or not text.strip()):
        if REQUIRE_PDF_UPLOAD:
            raise HTTPException(
                status_code=400,
                detail="PDF upload is required. Provide file input with a .pdf document.",
            )
        raise HTTPException(
            status_code=400,
            detail="Either a file or non-empty text must be provided.",
        )

    file_path: Optional[Path] = None
    final_text: str

    if file is not None:
        raw_bytes = await file.read()
        is_pdf = _is_pdf_candidate(file, raw_bytes)
        if REQUIRE_PDF_UPLOAD and not is_pdf:
            raise HTTPException(
                status_code=400,
                detail="Only PDF uploads are supported in the current pipeline.",
            )
        try:
            if is_pdf:
                final_text = _extract_pdf_text(raw_bytes, file.filename or "document.pdf")
            else:
                final_text = _decode_file_bytes(raw_bytes)
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Failed to extract text from uploaded file: {exc}",
            ) from exc

        if not final_text.strip():
            raise HTTPException(
                status_code=400,
                detail="Uploaded file does not contain extractable text.",
            )

        country = (jurisdiction_hint or "UNK").upper()
        base_name = (file.filename or "document").strip() or "document"
        stem = re.sub(r"[^A-Za-z0-9]+", "_", Path(base_name).stem) or "document"
        timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        filename = f"{country}_{stem}_{timestamp}.txt"
        file_path = DOCS_DIR / filename

        with file_path.open("w", encoding="utf-8") as f:
            f.write(final_text)

        index = _load_docs_index()
        index[str(file_path)] = {
            "jurisdiction_hint": jurisdiction_hint,
            "law_family_hint": law_family_hint,
            "language": language,
            "law_iris": [],
        }
        _save_docs_index(index)
    else:
        final_text = text or ""

    session_id = str(uuid.uuid4())
    req = UploadRequest(
        text=final_text,
        jurisdiction_hint=jurisdiction_hint,
        law_family_hint=law_family_hint,
        language=language,
        file_path=str(file_path) if file_path is not None else None,
    )
    _SESSIONS[session_id] = req

    return PreviewResponse(
        session_id=session_id,
        text=req.text,
        jurisdiction_hint=req.jurisdiction_hint,
        law_family_hint=req.law_family_hint,
        language=req.language,
        file_path=req.file_path,
    )


@app.get("/preview/{session_id}", response_model=PreviewResponse)
def preview(session_id: str) -> PreviewResponse:
    """
    Retrieve a preview of the ingestion session.

    Currently this returns the raw text and metadata; future iterations will
    provide a structured breakdown into laws and articles.
    """

    req = _SESSIONS.get(session_id)
    if not req:
        raise HTTPException(status_code=404, detail="Session not found.")

    return PreviewResponse(
        session_id=session_id,
        text=req.text,
        jurisdiction_hint=req.jurisdiction_hint,
        law_family_hint=req.law_family_hint,
        language=req.language,
        file_path=req.file_path,
    )


@app.post("/commit/{session_id}", response_model=CommitResponse)
def commit(
    session_id: str,
    hints: Optional[CommitHints] = Body(default=None),
) -> CommitResponse:
    """
    Commit the ingestion session.

    Accepts optional ``CommitHints`` for amendment-aware ingestion: when hints
    name a superseded law IRI, new vectors are upserted first and the old law's
    vectors are deleted only after a successful upsert, preventing zero-retrieval
    windows.

    ``isSupersededBy`` is an authoritative editorial assertion used by the SWRL
    reasoner to infer ``hasStatus :Superseded``.  It is therefore only written
    when explicitly declared via ``CommitHints``; automatic keyword scanning of
    the uploaded text is intentionally not performed to prevent spurious
    supersession inferences from degrading RAG retrieval.
    """

    req = _SESSIONS.get(session_id)
    if not req:
        raise HTTPException(status_code=404, detail="Session not found.")

    cfg = get_ingestion_config()
    # 1. Extract structured laws/articles from the session text.
    law_id = _derive_law_id_for_session(session_id, req)
    laws = extract_laws_and_articles(
        text=req.text,
        jurisdiction_hint=req.jurisdiction_hint,
        law_id=law_id,
    )
    laws = _annotate_laws_with_document_profile(laws)
    laws = _prepare_extracted_laws_for_ingestion(laws, req.text)

    # Superseded IRIs come only from explicit CommitHints — never from text scanning.
    superseded_iris: List[str] = []
    if hints is not None:
        if hints.supersedes_law_iri:
            superseded_iris.append(hints.supersedes_law_iri)
        if hints.supersedes_article_iri:
            superseded_iris.append(hints.supersedes_article_iri)
        if hints.amendment_of:
            superseded_iris.append(hints.amendment_of)

    if laws:
        # 2. Build RDF graph, record supersession relationships, merge into ontology.
        try:
            law_graph = build_law_graph(laws)

            if superseded_iris:
                new_law_iri_str = law_iri(laws[0].country_code, laws[0].law_id)
                for old_iri in superseded_iris:
                    add_supersession_triple(law_graph, old_iri, new_law_iri_str)

            for old_iri in get_superseded_iris(law_graph):
                if old_iri not in superseded_iris:
                    superseded_iris.append(old_iri)

            merge_law_graph_into_ontology(cfg.ontology_file, law_graph)
        except Exception as exc:  # pragma: no cover - IO/parse specific
            logger.error("Failed to merge ingested laws into ontology: %s", exc)

        # 3. Push the same graph into GraphDB via SPARQL Update.
        try:
            push_law_graph_to_graphdb(
                law_graph,
                graphdb_url=cfg.graphdb_url,
                repository_id=cfg.graphdb_repository_id,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.error("Failed to push ingested laws to GraphDB: %s", exc)

    # 4. Index new articles: upsert first, then delete superseded vectors
    #    to prevent zero-retrieval windows during amendment transitions.
    indexed_chunks = 0
    vector_upserts = 0
    recovery_triggered = False
    try:
        chunks = _build_chunks_from_laws(laws)
        if chunks:
            indexed_chunks, vector_upserts = _index_chunks_into_services(chunks, req)

            # Delete superseded law vectors only after successful upserts are
            # confirmed searchable, preventing zero-retrieval windows.
            if superseded_iris and vector_upserts > 0:
                if _verify_new_chunks_searchable(chunks):
                    _delete_superseded_vectors(superseded_iris)
                else:
                    logger.warning(
                        "Skipping superseded vector deletion for session %s because "
                        "new chunks were not searchable; triggering recovery sync",
                        session_id,
                    )
                    recovery_triggered = True
                    try:
                        _do_index_sync()
                    except Exception as exc:
                        logger.error("Recovery index sync failed: %s", exc)

            # Recovery path: if upserts failed but chunks existed, trigger sync.
            if vector_upserts == 0 and len(chunks) > 0:
                logger.warning(
                    "Vector upserts failed for session %s; triggering recovery sync",
                    session_id,
                )
                recovery_triggered = True
                try:
                    _do_index_sync()
                except Exception as exc:
                    logger.error("Recovery index sync failed: %s", exc)
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to index ingested laws into RAG/vector: %s", exc)

    # 5. Trigger Reasoner refresh and status sync so new laws participate in
    #    lifecycle reasoning and status export.
    reasoner_url = cfg.reasoner_url.rstrip("/")
    refreshed = False
    synced = False
    message_parts = []

    try:
        resp = httpx.get(
            f"{reasoner_url}/statuses",
            params={"force_refresh": True},
            timeout=30.0,
        )
        if resp.status_code == 200:
            refreshed = True
            message_parts.append("Reasoner statuses refreshed.")
        else:
            logger.error("Reasoner refresh failed with status %s", resp.status_code)
            message_parts.append(
                f"Reasoner refresh failed with status {resp.status_code}."
            )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Reasoner refresh request failed: %s", exc)
        message_parts.append("Reasoner refresh request failed.")

    try:
        resp_sync = httpx.post(
            f"{reasoner_url}/statuses/sync",
            timeout=30.0,
        )
        if resp_sync.status_code == 200:
            synced = True
            message_parts.append("Reasoner statuses synced to GraphDB.")
        else:
            logger.error(
                "Reasoner status sync failed with status %s", resp_sync.status_code
            )
            message_parts.append(
                f"Reasoner status sync failed with status {resp_sync.status_code}."
            )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Reasoner status sync request failed: %s", exc)
        message_parts.append("Reasoner status sync request failed.")

    if recovery_triggered:
        message_parts.append("Recovery index sync triggered after vector index update could not be verified.")

    return CommitResponse(
        session_id=session_id,
        reasoner_refreshed=refreshed,
        statuses_synced=synced,
        indexed_chunks=indexed_chunks,
        vector_upserts=vector_upserts,
        message=" ".join(message_parts) if message_parts else None,
    )


@app.post("/commit_ontology/{session_id}", response_model=CommitResponse)
def commit_ontology(session_id: str) -> CommitResponse:
    """
    Commit ingestion session into ontology/GraphDB and refresh reasoner,
    without indexing into RAG/vector.
    """

    req = _SESSIONS.get(session_id)
    if not req:
        raise HTTPException(status_code=404, detail="Session not found.")

    cfg = get_ingestion_config()
    law_id = _derive_law_id_for_session(session_id, req)
    laws = extract_laws_and_articles(
        text=req.text,
        jurisdiction_hint=req.jurisdiction_hint,
        law_id=law_id,
    )
    laws = _annotate_laws_with_document_profile(laws)
    laws = _prepare_extracted_laws_for_ingestion(laws, req.text)

    if laws:
        try:
            law_graph = build_law_graph(laws)
            merge_law_graph_into_ontology(cfg.ontology_file, law_graph)
            push_law_graph_to_graphdb(
                law_graph,
                graphdb_url=cfg.graphdb_url,
                repository_id=cfg.graphdb_repository_id,
            )
        except Exception as exc:  # pragma: no cover
            logger.error("Failed ontology/GraphDB commit: %s", exc)

    # Trigger Reasoner refresh and status sync
    reasoner_url = cfg.reasoner_url.rstrip("/")
    refreshed = False
    synced = False
    message_parts: list[str] = []

    try:
        resp = httpx.get(
            f"{reasoner_url}/statuses",
            params={"force_refresh": True},
            timeout=30.0,
        )
        if resp.status_code == 200:
            refreshed = True
            message_parts.append("Reasoner statuses refreshed.")
        else:
            message_parts.append(f"Reasoner refresh failed with status {resp.status_code}.")
    except Exception as exc:  # pragma: no cover
        message_parts.append(f"Reasoner refresh request failed: {exc}")

    try:
        resp_sync = httpx.post(
            f"{reasoner_url}/statuses/sync",
            timeout=30.0,
        )
        if resp_sync.status_code == 200:
            synced = True
            message_parts.append("Reasoner statuses synced to GraphDB.")
        else:
            message_parts.append(f"Reasoner status sync failed with status {resp_sync.status_code}.")
    except Exception as exc:  # pragma: no cover
        message_parts.append(f"Reasoner status sync request failed: {exc}")

    return CommitResponse(
        session_id=session_id,
        reasoner_refreshed=refreshed,
        statuses_synced=synced,
        message=" ".join(message_parts) if message_parts else None,
    )


@app.post("/index_vectors/{session_id}", response_model=IndexResult)
def index_vectors(session_id: str) -> IndexResult:
    """
    Index a previously uploaded session into RAG/vector without touching ontology.
    """

    req = _SESSIONS.get(session_id)
    if not req:
        raise HTTPException(status_code=404, detail="Session not found.")

    law_id = _derive_law_id_for_session(session_id, req)
    laws = extract_laws_and_articles(
        text=req.text,
        jurisdiction_hint=req.jurisdiction_hint,
        law_id=law_id,
    )
    laws = _annotate_laws_with_document_profile(laws)
    laws = _prepare_extracted_laws_for_ingestion(laws, req.text)

    chunks = _build_chunks_from_laws(laws)
    rag_count = 0
    vec_count = 0
    try:
        rag_count, vec_count = _index_chunks_into_services(chunks, req)
    except Exception as exc:  # pragma: no cover
        logger.error("Indexing session %s into RAG/vector failed: %s", session_id, exc)

    return IndexResult(
        session_id=session_id,
        indexed_chunks=rag_count,
        vector_upserts=vec_count,
        message="Indexed into RAG/vector" if (rag_count or vec_count) else "No chunks indexed",
    )


@app.post("/index/sync", response_model=SyncResult)
def index_sync() -> SyncResult:
    """
    Synchronise vector indexes with current ontology state.

    Queries the Reasoner for live law statuses, deletes vectors for non-Active
    IRIs, and re-upserts vectors for Active IRIs from the ontology. Intended
    both as a manual recovery endpoint and as an automated repair step after
    failed upserts during commit.
    """
    return _do_index_sync()


__all__ = ["app"]
def _sync_articles_into_indexes(chunks: list[ArticleChunk]) -> None:
    """
    Upsert article chunks into the RAG index and vector-service.
    """

    if not chunks:
        return

    cfg = get_ingestion_config()
    rag_url = cfg.rag_url.rstrip("/")
    vector_url = cfg.vector_url.rstrip("/")

    # RAG bulk index
    try:
        payload = build_rag_index_payload(chunks)
        httpx.post(
            f"{rag_url}/index",
            json=payload,
            timeout=30.0,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to index ontology articles into RAG: %s", exc)

    # Vector upserts (best-effort, per-chunk)
    upserts = build_vector_upsert_payloads(chunks)
    for body in upserts:
        try:
            httpx.post(
                f"{vector_url}/upsert",
                json=body,
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.error(
                "Failed to upsert article %s into vector-service: %s",
                body.get("id"),
                exc,
            )


def bootstrap_index_from_ontology() -> None:
    """
    On startup, read existing ontology articles and push them into RAG/vector.
    """

    if not BOOTSTRAP_ONTOLOGY_INDEX:
        logger.info("Ontology bootstrap indexing disabled via env")
        return

    cfg = get_ingestion_config()
    ontology_path = cfg.ontology_file
    if not ontology_path.exists():
        logger.warning("Ontology file not found for bootstrap indexing: %s", ontology_path)
        return

    try:
        articles = extract_article_chunks_from_ontology(ontology_path)
    except Exception as exc:  # pragma: no cover - parse specific
        logger.error("Failed to extract articles from ontology for bootstrap: %s", exc)
        return

    if not articles:
        logger.info("No articles found in ontology for bootstrap indexing")
        return

    logger.info("Bootstrapping %d ontology articles into RAG/vector", len(articles))
    law_iris = sorted({a.law_iri for a in articles if a.law_iri})
    rag_url = cfg.rag_url.rstrip("/")
    vector_url = cfg.vector_url.rstrip("/")
    if law_iris:
        try:
            httpx.post(
                f"{rag_url}/delete_by_law_iris",
                json={"law_iris": law_iris},
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.warning("Bootstrap RAG delete_by_law_iris failed: %s", exc)
        try:
            httpx.post(
                f"{vector_url}/delete_by_law_iris",
                json={"law_iris": law_iris},
                timeout=30.0,
            )
        except Exception as exc:  # pragma: no cover - network-specific
            logger.warning("Bootstrap vector delete_by_law_iris failed: %s", exc)

    # Batch to avoid oversized requests
    batch_size = max(1, BOOTSTRAP_BATCH_SIZE)
    for i in range(0, len(articles), batch_size):
        batch = articles[i : i + batch_size]
        _sync_articles_into_indexes(batch)


@app.on_event("startup")
def _on_startup() -> None:
    if not BOOTSTRAP_ONTOLOGY_INDEX:
        logger.info("Ontology bootstrap indexing is disabled on startup.")
        return

    def _bootstrap_task() -> None:
        try:
            bootstrap_index_from_ontology()
        except Exception:
            logger.exception("Bootstrap indexer task failed during startup")

    # Run bootstrap indexing asynchronously so readiness/probes do not block on long
    # ontology sync operations.
    threading.Thread(target=_bootstrap_task, name="ontology-bootstrap", daemon=True).start()
