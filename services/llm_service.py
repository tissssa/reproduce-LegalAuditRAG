from __future__ import annotations

import json
import logging
import os
import re
from typing import List

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common import LLMRequest, LLMResponse, RAGChunk

logger = logging.getLogger(__name__)

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
OLLAMA_TIMEOUT_SECONDS = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "300.0"))
OLLAMA_NUM_PREDICT = int(os.getenv("OLLAMA_NUM_PREDICT", "512"))
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
OLLAMA_TEMPERATURE = float(os.getenv("OLLAMA_TEMPERATURE", "0.1"))
OLLAMA_INGESTION_MODEL = os.getenv("OLLAMA_INGESTION_MODEL", "tinyllama:latest")
OLLAMA_INGESTION_TIMEOUT_SECONDS = float(
    os.getenv("OLLAMA_INGESTION_TIMEOUT_SECONDS", "90.0")
)
GEMINI_BASE_URL = os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_INGESTION_MODEL = os.getenv("GEMINI_INGESTION_MODEL", GEMINI_MODEL)
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "120.0"))
GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "2048"))
GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "0"))
GEMINI_INGESTION_TIMEOUT_SECONDS = float(
    os.getenv("GEMINI_INGESTION_TIMEOUT_SECONDS", "60.0")
)
OPENROUTER_BASE_URL = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-oss-120b:free")
OPENROUTER_INGESTION_MODEL = os.getenv("OPENROUTER_INGESTION_MODEL", OPENROUTER_MODEL)
OPENROUTER_TIMEOUT_SECONDS = float(os.getenv("OPENROUTER_TIMEOUT_SECONDS", "120.0"))
OPENROUTER_REASONING_ENABLED = os.getenv(
    "OPENROUTER_REASONING_ENABLED",
    "false",
).strip().lower() in {"1", "true", "yes", "on"}
OPENROUTER_INGESTION_TIMEOUT_SECONDS = float(
    os.getenv("OPENROUTER_INGESTION_TIMEOUT_SECONDS", "180.0")
)
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY") or os.getenv("CLAUDE_API_KEY", "")
ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01")
CLAUDE_MODEL = os.getenv(
    "CLAUDE_MODEL",
    os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
)
CLAUDE_INGESTION_MODEL = os.getenv("CLAUDE_INGESTION_MODEL", CLAUDE_MODEL)
CLAUDE_TIMEOUT_SECONDS = float(os.getenv("CLAUDE_TIMEOUT_SECONDS", "120.0"))
CLAUDE_INGESTION_TIMEOUT_SECONDS = float(
    os.getenv("CLAUDE_INGESTION_TIMEOUT_SECONDS", "180.0")
)
CLAUDE_MAX_OUTPUT_TOKENS = int(os.getenv("CLAUDE_MAX_OUTPUT_TOKENS", "1024"))
_SUMMARY_CUE_RE = re.compile(
    r"\b(summarize|summary|briefly|short\s+summary|in\s+\d+\s*(?:-|to)\s*\d+\s*sentences?)\b",
    re.IGNORECASE,
)
_FULL_TEXT_CUE_RE = re.compile(
    r"\b(full\s+text|verbatim|quote|exact\s+text|show\s+(?:me\s+)?(?:the\s+)?(?:section|article)|"
    r"display\s+(?:the\s+)?(?:section|article)|text\s+of\s+(?:section|article))\b",
    re.IGNORECASE,
)
_CONTROL_CONTRAST_CUE_RE = re.compile(
    r"\b(still\s+(?:the\s+)?active|active\s+source|control(?:s|ling)?|govern(?:s|ing)?|"
    r"superseded|replaced|or\s+does\b|which\s+(?:law|source|provision))\b",
    re.IGNORECASE,
)

def _infer_jurisdiction_from_iri(iri: str) -> str:
    """Infer jurisdiction code from a law IRI pattern."""
    if "Law_KSA" in iri:
        return "KSA"
    if "Law_EU" in iri:
        return "EU"
    if "Law_US_HIPAA" in iri:
        return "US_HIPAA"
    if "Law_US" in iri:
        return "US"
    return "Unknown"


def _chunk_jurisdiction(chunk: RAGChunk) -> str:
    metadata_jurisdiction = chunk.provenance.legal_metadata.jurisdiction
    if metadata_jurisdiction:
        return metadata_jurisdiction
    return _infer_jurisdiction_from_iri(chunk.provenance.law_iri)


def _format_chunk_for_prompt(chunk: RAGChunk) -> str:
    prov = chunk.provenance
    meta = prov.legal_metadata
    law_iri = prov.law_iri
    article = prov.article_number or "N/A"
    source_iri = f"{law_iri}#art-{article}" if prov.article_number else law_iri
    citation = meta.canonical_citation or source_iri
    header = f"- Citation: {citation}"
    metadata_lines = []
    if meta.canonical_citation:
        metadata_lines.append(f"  Source IRI: {source_iri}")
    for label, value in (
        ("Jurisdiction", meta.jurisdiction),
        ("Law family", meta.law_family),
        ("Legal instrument", meta.legal_instrument),
        ("Legal topic", meta.legal_topic),
        ("Legal function", meta.legal_function),
        ("Lifecycle status", meta.lifecycle_status),
    ):
        if value:
            metadata_lines.append(f"  {label}: {value}")
    body = chunk.text.strip().replace("\n", " ")
    metadata_block = "\n".join(metadata_lines)
    if metadata_block:
        return f"{header}\n{metadata_block}\n  Excerpt: {body}"
    return f"{header}\n  Excerpt: {body}"

def _format_chunk_for_rerank(chunk: RAGChunk, index: int) -> str:
    prov = chunk.provenance
    law_iri = prov.law_iri
    article = prov.article_number or "N/A"
    body = chunk.text.strip().replace("\n", " ")
    if len(body) > 600:
        body = body[:600].rstrip() + "..."
    return (
        f"[{index}] id={chunk.id} law_iri={law_iri} article={article}\n"
        f"excerpt={body}"
    )

def build_rerank_prompt(query: str, chunks: List[RAGChunk]) -> str:
    parts = [_format_chunk_for_rerank(chunk, idx) for idx, chunk in enumerate(chunks)]
    chunk_block = "\n\n".join(parts) if parts else "No chunks."

    return f"""You are a legal relevance judge.
Score each chunk 0-3 for how well it answers the question.

Rubric:
3 = directly answers the question (obligation/permission/definition + conditions)
2 = strong partial evidence (definition, legal basis, scope)
1 = related topic only
0 = irrelevant

Penalties:
- wrong jurisdiction or law
- procedural text when question is substantive (or vice versa)

Return ONLY JSON: a list of objects with keys id and score.
Example: [{{"id":"chunk1","score":3}},{{"id":"chunk2","score":1}}]

Question:
{query}

Chunks:
{chunk_block}
"""

def _extract_json_list(raw: str) -> list | None:
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else None
    except Exception:
        start = raw.find("[")
        end = raw.rfind("]")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            data = json.loads(raw[start : end + 1])
            return data if isinstance(data, list) else None
        except Exception:
            return None

def _fallback_rerank(query: str, chunks: List[RAGChunk]) -> List[dict]:
    tokens = re.findall(r"[a-z0-9]+", query.lower())
    scored = []
    for chunk in chunks:
        text = (chunk.text or "").lower()
        score = sum(1 for t in tokens if t in text)
        scored.append({"id": chunk.id, "score": 3 if score >= 4 else 2 if score >= 2 else 1 if score >= 1 else 0})
    return scored

def _parse_rerank_scores(query: str, chunks: List[RAGChunk], raw: str) -> List[dict]:
    data = _extract_json_list(raw)
    if data is None:
        return _fallback_rerank(query, chunks)

    scores: dict[str, int] = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        chunk_id = entry.get("id")
        score = entry.get("score")
        if isinstance(chunk_id, str) and isinstance(score, int):
            if score < 0:
                score = 0
            if score > 3:
                score = 3
            scores[chunk_id] = score

    if not scores:
        return _fallback_rerank(query, chunks)

    return [{"id": chunk.id, "score": scores.get(chunk.id, 0)} for chunk in chunks]


class RerankRequest(BaseModel):
    query: str
    chunks: List[RAGChunk] = Field(default_factory=list)


class RerankScore(BaseModel):
    id: str
    score: int = Field(..., ge=0, le=3)


class RerankResponse(BaseModel):
    scores: List[RerankScore] = Field(default_factory=list)


class IngestionArticleCandidate(BaseModel):
    index: int
    country_code: str
    law_id: str
    article_number: str
    title: str
    text: str
    topics: List[str] = Field(default_factory=list)


class IngestionVerificationRequest(BaseModel):
    law_title: str
    country_code: str
    law_id: str
    source_excerpt: str = ""
    articles: List[IngestionArticleCandidate] = Field(default_factory=list)


class IngestionArticleVerification(BaseModel):
    index: int
    valid: bool
    reason: str = ""


class IngestionVerificationResponse(BaseModel):
    verdict: str
    items: List[IngestionArticleVerification] = Field(default_factory=list)


class IngestionRepairRequest(BaseModel):
    index: int
    law_title: str
    country_code: str
    law_id: str
    article_number: str
    title: str
    issue: str
    raw_context: str
    previous_article_number: str | None = None
    next_article_number: str | None = None


class IngestionRepairResponse(BaseModel):
    action: str
    reason: str = ""
    article_number: str | None = None
    title: str | None = None
    text: str | None = None


class IngestionSplitRequest(BaseModel):
    law_title: str
    country_code: str
    law_id: str
    article_number: str
    title: str
    body: str


class IngestionSplitArticle(BaseModel):
    article_number: str
    title: str
    text: str


class IngestionSplitResponse(BaseModel):
    action: str
    reason: str = ""
    articles: List[IngestionSplitArticle] = Field(default_factory=list)


def build_ingestion_repair_prompt(request: IngestionRepairRequest) -> str:
    context = request.raw_context or ""
    if len(context) > 9000:
        context = context[:9000].rstrip() + "..."

    return f"""You are repairing legal document extraction before ontology ingestion.

The regex extractor produced an article/section candidate with an issue.
Use ONLY the raw context below. Do not use external knowledge and do not invent text.

Candidate:
{json.dumps({
    "index": request.index,
    "law_title": request.law_title,
    "country_code": request.country_code,
    "law_id": request.law_id,
    "article_number": request.article_number,
    "title": request.title,
    "issue": request.issue,
    "previous_article_number": request.previous_article_number,
    "next_article_number": request.next_article_number,
}, ensure_ascii=False)}

Allowed actions:
- repairable: the body text for this article exists in raw_context. Return exact copied text from raw_context in "text".
- valid_empty_heading: this is only a heading, table-of-contents line, or cross-reference with no article body in raw_context.
- invalid_split: the candidate belongs to a neighboring section or the boundary is wrong, but you cannot safely repair it as its own article.
- uncertain: raw_context is insufficient or ambiguous.

Rules:
- For repairable, "text" must be an exact copied span from raw_context, not a paraphrase.
- For repairable, keep article_number only if it matches the actual source heading.
- If unsure, return uncertain.

Return ONLY JSON with this exact shape:
{{"action":"repairable"|"valid_empty_heading"|"invalid_split"|"uncertain","reason":"","article_number":"13402","title":"...","text":"..."}}

Raw context:
{context}
"""


def build_ingestion_split_prompt(request: IngestionSplitRequest) -> str:
    body = request.body or ""
    if len(body) > 12000:
        body = body[:12000].rstrip() + "..."

    return f"""You are splitting a legal document body that may contain multiple merged articles.

The PDF extractor captured too much text under one article heading because the source PDF
had no line breaks between consecutive articles on the same page.

Candidate article:
{json.dumps({
    "law_title": request.law_title,
    "country_code": request.country_code,
    "law_id": request.law_id,
    "article_number": request.article_number,
    "title": request.title,
}, ensure_ascii=False)}

Task:
1. Scan the body text for additional article/section headings (e.g. "Article 5", "Section 3").
2. If ONLY the declared article is present, return action="single".
3. If MULTIPLE articles are present, return action="split" with each article listed separately.
4. If you cannot determine, return action="uncertain".

Rules:
- "text" for each article MUST be an exact copied span from the body below — no paraphrase, no summary.
- Do not add, invent, or reorder any text.
- Include the original article ({request.article_number}) as the first entry if it has its own body text before the next heading.
- article_number must exactly match the heading found in the source text.
- title should be the heading text as it appears in the source (e.g. "Article 5 - Data Subject Rights").

Return ONLY JSON with this exact shape:
{{"action":"split"|"single"|"uncertain","reason":"","articles":[{{"article_number":"5","title":"Article 5 - ...","text":"exact copied span..."}}]}}

Body text to analyse:
{body}
"""


def _parse_ingestion_split(request: IngestionSplitRequest, raw: str) -> IngestionSplitResponse:
    data = _extract_json_object(raw)
    if data is None:
        return IngestionSplitResponse(
            action="uncertain",
            reason="LLM did not return valid JSON split output.",
        )

    action = data.get("action")
    if action not in {"split", "single", "uncertain"}:
        return IngestionSplitResponse(
            action="uncertain",
            reason=f"LLM returned unsupported split action: {action!r}.",
        )

    if action != "split":
        return IngestionSplitResponse(action=action, reason=str(data.get("reason") or ""))

    raw_articles = data.get("articles")
    if not isinstance(raw_articles, list):
        return IngestionSplitResponse(
            action="uncertain",
            reason="LLM returned action=split but articles field is missing or not a list.",
        )

    articles: List[IngestionSplitArticle] = []
    for item in raw_articles:
        if not isinstance(item, dict):
            continue
        art_num = str(item.get("article_number") or "").strip()
        art_title = str(item.get("title") or "").strip()
        art_text = str(item.get("text") or "").strip()
        if art_num and art_text:
            articles.append(IngestionSplitArticle(
                article_number=art_num,
                title=art_title or f"Article {art_num}",
                text=art_text,
            ))

    if not articles:
        return IngestionSplitResponse(
            action="uncertain",
            reason="LLM returned action=split but no valid articles were parsed.",
        )

    return IngestionSplitResponse(
        action="split",
        reason=str(data.get("reason") or ""),
        articles=articles,
    )


def build_ingestion_verification_prompt(request: IngestionVerificationRequest) -> str:
    items = []
    for article in request.articles:
        text = " ".join((article.text or "").split())
        title = " ".join((article.title or "").split())
        if len(text) > 900:
            text = text[:900].rstrip() + "..."
        items.append(
            {
                "index": article.index,
                "country_code": article.country_code,
                "law_id": article.law_id,
                "article_number": article.article_number,
                "title": title[:240],
                "text_start": text,
                "topics": article.topics,
            }
        )

    source_excerpt = " ".join((request.source_excerpt or "").split())
    if len(source_excerpt) > 1200:
        source_excerpt = source_excerpt[:1200].rstrip() + "..."

    return f"""You are validating legal document extraction before ontology ingestion.

Ontology fields for each Article:
- country_code: legal jurisdiction code
- law_id: legal act/regulation id
- article_number: the actual article/section number from the source heading
- title: the article/section heading, not random body text
- textContent: the body text belonging to that same article/section
- topics: coarse ontology topic labels inferred from text

Reject an article if:
- article_number is a normal word such as shall, apply, general, title, part, or a sentence fragment
- article_number does not match the heading/title/text for that item
- title is unrelated noise or belongs to another section
- text is empty or mostly belongs to a different section
- country_code or law_id is clearly inconsistent with the source

Do not reject merely because OCR has minor spacing or punctuation errors.

Return ONLY JSON with this exact shape:
{{"verdict":"pass"|"fail","items":[{{"index":0,"valid":true,"reason":""}}]}}

Law:
{{"law_title": {json.dumps(request.law_title)}, "country_code": {json.dumps(request.country_code)}, "law_id": {json.dumps(request.law_id)}}}

Source excerpt:
{source_excerpt}

Extracted articles:
{json.dumps(items, ensure_ascii=False)}
"""


def _extract_json_object(raw: str) -> dict | None:
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            data = json.loads(raw[start : end + 1])
            return data if isinstance(data, dict) else None
        except Exception:
            return None


def _parse_ingestion_verification(
    request: IngestionVerificationRequest,
    raw: str,
) -> IngestionVerificationResponse:
    data = _extract_json_object(raw)
    if data is None:
        return IngestionVerificationResponse(
            verdict="fail",
            items=[
                IngestionArticleVerification(
                    index=article.index,
                    valid=False,
                    reason="LLM did not return valid JSON verification.",
                )
                for article in request.articles
            ],
        )

    raw_items = data.get("items")
    if not isinstance(raw_items, list):
        raw_items = []

    by_index: dict[int, IngestionArticleVerification] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        valid = item.get("valid")
        if not isinstance(index, int) or not isinstance(valid, bool):
            continue
        reason = item.get("reason")
        by_index[index] = IngestionArticleVerification(
            index=index,
            valid=valid,
            reason=str(reason or ""),
        )

    parsed_items: List[IngestionArticleVerification] = []
    for article in request.articles:
        parsed_items.append(
            by_index.get(
                article.index,
                IngestionArticleVerification(
                    index=article.index,
                    valid=False,
                    reason="LLM response omitted this article.",
                ),
            )
        )

    verdict = "pass" if parsed_items and all(item.valid for item in parsed_items) else "fail"
    if not parsed_items:
        verdict = "pass" if not request.articles else "fail"
    return IngestionVerificationResponse(verdict=verdict, items=parsed_items)


def _parse_ingestion_repair(raw: str) -> IngestionRepairResponse:
    data = _extract_json_object(raw)
    if data is None:
        return IngestionRepairResponse(
            action="uncertain",
            reason="LLM did not return valid JSON repair output.",
        )

    action = data.get("action")
    if action not in {"repairable", "valid_empty_heading", "invalid_split", "uncertain"}:
        return IngestionRepairResponse(
            action="uncertain",
            reason=f"LLM returned unsupported repair action: {action!r}.",
        )

    return IngestionRepairResponse(
        action=action,
        reason=str(data.get("reason") or ""),
        article_number=str(data["article_number"]) if data.get("article_number") is not None else None,
        title=str(data["title"]) if data.get("title") is not None else None,
        text=str(data["text"]) if data.get("text") is not None else None,
    )


def build_prompt(request: LLMRequest) -> str:
    """
    Construct the legal assistant prompt according to the Phase 2 spec.

    The prompt:
    - declares the assistant role
    - embeds the validated context chunks
    - reminds the model to cite article IRIs
    - instructs it to avoid outdated/superseded laws
    - asks for a concise legal explanation
    """

    if request.secondary_jurisdiction:
        primary_j = request.jurisdiction or "Primary"
        secondary_j = request.secondary_jurisdiction
        primary_chunks = [
            c for c in request.context_chunks
            if _chunk_jurisdiction(c) == primary_j
        ]
        secondary_chunks = [
            c for c in request.context_chunks
            if _chunk_jurisdiction(c) == secondary_j
        ]
        other_chunks = [
            c for c in request.context_chunks
            if c not in primary_chunks and c not in secondary_chunks
        ]
        context_parts: List[str] = []
        if primary_chunks:
            context_parts.append(f"## {primary_j} Evidence")
            context_parts.extend(_format_chunk_for_prompt(c) for c in primary_chunks)
        if secondary_chunks:
            context_parts.append(f"## {secondary_j} Evidence")
            context_parts.extend(_format_chunk_for_prompt(c) for c in secondary_chunks)
        for c in other_chunks:
            context_parts.append(_format_chunk_for_prompt(c))
        context_block = "\n".join(context_parts) if context_parts else "No context provided."
    else:
        context_lines: List[str] = []
        for chunk in request.context_chunks:
            context_lines.append(_format_chunk_for_prompt(chunk))
        context_block = "\n".join(context_lines) if context_lines else "No context provided."

    topic_part = f"Topic: {request.topic}" if request.topic else "Topic: (unspecified)"
    juris_part = (
        f"Jurisdiction: {request.jurisdiction} / {request.secondary_jurisdiction}"
        if request.secondary_jurisdiction
        else (
            f"Jurisdiction: {request.jurisdiction}"
            if request.jurisdiction
            else "Jurisdiction: (unspecified)"
        )
    )

    risk_part = ""
    if request.risk:
        risk_part = (
            "\nRisk flags (for your awareness, not for disclosure): "
            + ", ".join(request.risk)
        )

    if request.context_chunks:
        article_hint = any(c.provenance.article_number for c in request.context_chunks)
        if article_hint and not _FULL_TEXT_CUE_RE.search(request.user_query or ""):
            grounding_rule = (
                "- If the question targets a specific article present in context, explain that article's requirements concisely; do not reproduce the full article text.\n"
                "- Use 3-6 short bullets when the article contains multiple duties, deadlines, recipients, exceptions, or notice-content elements.\n"
                "- Closely paraphrase the article only; do not add definitions or new obligations.\n"
                "- If an answer cannot be supported by the provided context, state that you have no supporting context rather than inventing content."
            )
        else:
            grounding_rule = (
                "- If the question targets a specific article present in context, quote or closely paraphrase only that article's text; do not add definitions or new obligations.\n"
                "- If an answer cannot be supported by the provided context, state that you have no supporting context rather than inventing content."
            )
        if not article_hint:
            grounding_rule += "\n- Use only the provided excerpts; do not infer beyond them."
    else:
        grounding_rule = (
            "- No context provided; reply that you have no supporting context for this query."
        )
    if request.secondary_jurisdiction:
        grounding_rule += (
            "\n- Structure your answer by jurisdiction, using the ## Evidence section headers provided."
            "\n- For each jurisdiction, cite its specific obligations and compare them explicitly."
        )
    if _SUMMARY_CUE_RE.search(request.user_query or ""):
        grounding_rule += (
            "\n- For summaries, only use excerpts that directly answer the question and ignore unrelated provisions."
            "\n- If only one article is relevant, cite only that article."
            "\n- Summaries must be 1-2 sentences, plain text only (no bullets or lists)."
            "\n- Paraphrase the provided context only; do not introduce new facts or terms."
            "\n- If the context does not directly contain the answer, reply: \"Insufficient context.\""
            "\n- Do not say \"Insufficient context\" if context is provided and you can answer from it."
        )
    if _CONTROL_CONTRAST_CUE_RE.search(request.user_query or ""):
        grounding_rule += (
            "\n- If the user asks which law/source/provision controls or whether an older law is still active, begin with a direct contrast sentence."
            "\n- Name the controlling source first, then state whether the older named source is not controlling for the specific duty."
            "\n- If the older source remains part of the broader legal framework, say so separately and do not cite it as controlling unless its excerpt directly supports the duty."
            "\n- Use the cited active provision to explain the controlling duties."
        )

    prompt = f"""You are a legal assistant.

{topic_part}
{juris_part}{risk_part}

Use ONLY the following legally valid excerpts. Do not invent laws or articles.

Context:
{context_block}

Instructions:
{grounding_rule}
- Do not bring in provisions from articles that are not shown in the context.
- When citing, use only the exact citation string shown in the Citation field for each context chunk above. Do not paraphrase, abbreviate, or reformat it.
- Never rely on outdated or superseded laws.
- Provide a concise legal explanation tailored to the user's query when the user asks for interpretation.
- Use this exact structure for legal answers:
  Decision: allowed / blocked / conditional
  Jurisdiction: ...
  Applicable law: ...
  Active citation: ...
  Reasoning: ...
  Limitations: ...
- If the provided context is insufficient or the request asks to rely on non-current law, set Decision: blocked or conditional and explain the limitation.

User query:
{request.user_query}

Answer:"""
    return prompt


def call_ollama(
    prompt: str,
    *,
    model: str | None = None,
    timeout_seconds: float | None = None,
    json_mode: bool = False,
    options: dict | None = None,
) -> str:
    """
    Call the local Ollama server with the given prompt and return the raw text.

    Uses the chat API to keep it future-proof for conversational extensions.
    """

    url = f"{OLLAMA_BASE_URL.rstrip('/')}/api/chat"
    payload = {
        "model": model or OLLAMA_MODEL,
        "messages": [
            {
                "role": "user",
                "content": prompt,
            }
        ],
        "stream": False,
    }
    if json_mode:
        payload["format"] = "json"
    if options:
        payload["options"] = options

    try:
        resp = httpx.post(
            url,
            json=payload,
            timeout=timeout_seconds or OLLAMA_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to contact Ollama at %s: %s", url, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to contact Ollama at {url}: {exc}",
        ) from exc

    if resp.status_code != 200:
        logger.error("Ollama returned status %s: %s", resp.status_code, resp.text)
        raise HTTPException(
            status_code=502,
            detail=f"Ollama returned unexpected status code {resp.status_code}",
        )

    data = resp.json()
    # Ollama chat API returns `message` with `content`
    try:
        message = data["message"]["content"]
    except Exception:  # pragma: no cover - defensive
        logger.error("Unexpected Ollama response payload: %s", data)
        raise HTTPException(
            status_code=502,
            detail="Unexpected response format from Ollama",
        )

    return str(message)


def call_gemini(
    prompt: str,
    *,
    model: str | None = None,
    timeout_seconds: float | None = None,
    json_mode: bool = False,
    options: dict | None = None,
) -> str:
    """
    Call Gemini using the official generateContent REST endpoint.

    Authentication uses the x-goog-api-key header so the key is not logged or
    embedded in the request URL.
    """

    if not GEMINI_API_KEY or GEMINI_API_KEY == "replace_with_your_gemini_key":
        raise HTTPException(
            status_code=500,
            detail="GEMINI_API_KEY is not set for LLM_PROVIDER=gemini.",
        )

    selected_model = model or GEMINI_MODEL
    url = f"{GEMINI_BASE_URL.rstrip('/')}/v1beta/models/{selected_model}:generateContent"
    generation_config: dict = {}
    if options:
        if "temperature" in options:
            generation_config["temperature"] = options["temperature"]
        if "num_predict" in options:
            generation_config["maxOutputTokens"] = options["num_predict"]
        if "maxOutputTokens" in options:
            generation_config["maxOutputTokens"] = options["maxOutputTokens"]
        if "thinkingBudget" in options:
            generation_config["thinkingConfig"] = {
                "thinkingBudget": options["thinkingBudget"]
            }
    if json_mode:
        generation_config["responseMimeType"] = "application/json"

    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}],
            }
        ],
    }
    if generation_config:
        payload["generationConfig"] = generation_config

    try:
        resp = httpx.post(
            url,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": GEMINI_API_KEY,
            },
            timeout=timeout_seconds or GEMINI_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to contact Gemini at %s: %s", url, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to contact Gemini at {url}: {exc}",
        ) from exc

    if resp.status_code != 200:
        logger.error("Gemini returned status %s: %s", resp.status_code, resp.text)
        detail = f"Gemini returned status {resp.status_code} for model {selected_model}"
        if resp.text:
            detail = f"{detail}: {resp.text[:500]}"
        raise HTTPException(
            status_code=502,
            detail=detail,
        )

    data = resp.json()
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text_parts = [str(part.get("text", "")) for part in parts if part.get("text")]
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Unexpected Gemini response payload: %s", data)
        raise HTTPException(
            status_code=502,
            detail="Unexpected response format from Gemini",
        ) from exc

    message = "".join(text_parts).strip()
    if not message:
        raise HTTPException(
            status_code=502,
            detail="Gemini returned an empty response.",
        )
    return message


def call_openrouter(
    prompt: str,
    *,
    model: str | None = None,
    timeout_seconds: float | None = None,
    json_mode: bool = False,
    options: dict | None = None,
) -> str:
    """Call the OpenRouter API using the OpenAI-compatible chat completions endpoint."""

    if not OPENROUTER_API_KEY or OPENROUTER_API_KEY == "replace_with_your_openrouter_key":
        raise HTTPException(
            status_code=500,
            detail="OPENROUTER_API_KEY is not set for LLM_PROVIDER=openrouter.",
        )

    selected_model = model or OPENROUTER_MODEL
    url = f"{OPENROUTER_BASE_URL.rstrip('/')}/chat/completions"

    payload: dict = {
        "model": selected_model,
        "messages": [{"role": "user", "content": prompt}],
    }
    if OPENROUTER_REASONING_ENABLED and not json_mode:
        payload["reasoning"] = {"enabled": True}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if options:
        if "temperature" in options:
            payload["temperature"] = options["temperature"]
        if "num_predict" in options:
            payload["max_tokens"] = options["num_predict"]
        if "max_tokens" in options:
            payload["max_tokens"] = options["max_tokens"]

    try:
        resp = httpx.post(
            url,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            },
            timeout=timeout_seconds or OPENROUTER_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to contact OpenRouter at %s: %s", url, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to contact OpenRouter at {url}: {exc}",
        ) from exc

    if resp.status_code != 200:
        logger.error("OpenRouter returned status %s: %s", resp.status_code, resp.text)
        detail = f"OpenRouter returned status {resp.status_code} for model {selected_model}"
        if resp.text:
            detail = f"{detail}: {resp.text[:500]}"
        raise HTTPException(status_code=502, detail=detail)

    data = resp.json()
    try:
        message = data["choices"][0]["message"]["content"]
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Unexpected OpenRouter response payload: %s", data)
        raise HTTPException(
            status_code=502,
            detail="Unexpected response format from OpenRouter",
        ) from exc

    if not message:
        raise HTTPException(status_code=502, detail="OpenRouter returned an empty response.")
    return str(message)


def call_claude(
    prompt: str,
    *,
    model: str | None = None,
    timeout_seconds: float | None = None,
    json_mode: bool = False,
    options: dict | None = None,
) -> str:
    """Call Anthropic Claude using the Messages API."""

    if not ANTHROPIC_API_KEY or ANTHROPIC_API_KEY == "replace_with_your_anthropic_key":
        raise HTTPException(
            status_code=500,
            detail="ANTHROPIC_API_KEY is not set for LLM_PROVIDER=claude.",
        )

    selected_model = model or CLAUDE_MODEL
    url = f"{ANTHROPIC_BASE_URL.rstrip('/')}/v1/messages"
    user_prompt = prompt
    if json_mode:
        user_prompt = f"{prompt}\n\nReturn only valid JSON. Do not include markdown fences."

    payload: dict = {
        "model": selected_model,
        "max_tokens": CLAUDE_MAX_OUTPUT_TOKENS,
        "messages": [{"role": "user", "content": user_prompt}],
    }
    if options:
        if "temperature" in options:
            payload["temperature"] = options["temperature"]
        if "max_tokens" in options:
            payload["max_tokens"] = options["max_tokens"]
        if "num_predict" in options:
            payload["max_tokens"] = options["num_predict"]

    try:
        resp = httpx.post(
            url,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "x-api-key": ANTHROPIC_API_KEY,
                "anthropic-version": ANTHROPIC_VERSION,
            },
            timeout=timeout_seconds or CLAUDE_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        logger.error("Failed to contact Claude at %s: %s", url, exc)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to contact Claude at {url}: {exc}",
        ) from exc

    if resp.status_code != 200:
        logger.error("Claude returned status %s: %s", resp.status_code, resp.text)
        detail = f"Claude returned status {resp.status_code} for model {selected_model}"
        if resp.text:
            detail = f"{detail}: {resp.text[:500]}"
        raise HTTPException(status_code=502, detail=detail)

    data = resp.json()
    try:
        content = data["content"]
        text_parts = [
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
        ]
    except Exception as exc:  # pragma: no cover - defensive
        logger.error("Unexpected Claude response payload: %s", data)
        raise HTTPException(
            status_code=502,
            detail="Unexpected response format from Claude",
        ) from exc

    message = "".join(text_parts).strip()
    if not message:
        raise HTTPException(status_code=502, detail="Claude returned an empty response.")
    return message


def call_llm_provider(
    prompt: str,
    *,
    timeout_seconds: float | None = None,
    json_mode: bool = False,
    options: dict | None = None,
) -> str:
    if LLM_PROVIDER == "gemini":
        return call_gemini(
            prompt,
            model=GEMINI_MODEL,
            timeout_seconds=timeout_seconds,
            json_mode=json_mode,
            options=options,
        )
    if LLM_PROVIDER == "openrouter":
        return call_openrouter(
            prompt,
            model=OPENROUTER_MODEL,
            timeout_seconds=timeout_seconds,
            json_mode=json_mode,
            options=options,
        )
    if LLM_PROVIDER in {"claude", "anthropic"}:
        return call_claude(
            prompt,
            model=CLAUDE_MODEL,
            timeout_seconds=timeout_seconds,
            json_mode=json_mode,
            options=options,
        )
    if LLM_PROVIDER == "ollama":
        return call_ollama(
            prompt,
            model=OLLAMA_MODEL,
            timeout_seconds=timeout_seconds,
            json_mode=json_mode,
            options=options,
        )
    raise HTTPException(
        status_code=500,
        detail=f"Unsupported LLM_PROVIDER: {LLM_PROVIDER}",
    )


def _answer_generation_options() -> dict:
    if LLM_PROVIDER == "ollama":
        return {
            "temperature": OLLAMA_TEMPERATURE,
            "num_predict": OLLAMA_NUM_PREDICT,
            "num_ctx": OLLAMA_NUM_CTX,
        }
    if LLM_PROVIDER == "gemini":
        return {
            "temperature": 0.1,
            "maxOutputTokens": GEMINI_MAX_OUTPUT_TOKENS,
            "thinkingBudget": GEMINI_THINKING_BUDGET,
        }
    if LLM_PROVIDER == "openrouter":
        return {
            "temperature": 0.1,
            "max_tokens": OLLAMA_NUM_PREDICT,
        }
    if LLM_PROVIDER in {"claude", "anthropic"}:
        return {
            "temperature": 0.1,
            "max_tokens": CLAUDE_MAX_OUTPUT_TOKENS,
        }
    return {}


def _citation_for_chunk(chunk: RAGChunk) -> str:
    citation = chunk.provenance.law_iri
    if chunk.provenance.article_number:
        citation = f"{citation}#art-{chunk.provenance.article_number}"
    return citation


def _brief_chunk_summary(chunk: RAGChunk, max_chars: int = 700) -> str:
    text = re.sub(r"\s+", " ", (chunk.text or "").strip())
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    summary = " ".join(sentences[:2]).strip() or text[:max_chars].strip()
    if len(summary) > max_chars:
        summary = summary[:max_chars].rstrip() + "..."
    return summary


def _extractive_answer_fallback(request: LLMRequest) -> str:
    """
    Return a concise grounded answer when the local model emits empty content.

    Some Ollama models expose long reasoning in provider-specific metadata and
    may return an empty assistant content field when the generation cap is hit.
    This fallback keeps the API useful by answering only from the top retrieved
    excerpt instead of returning a blank response.
    """

    if not request.context_chunks:
        return "No supporting context available for this query; cannot answer."

    if request.secondary_jurisdiction:
        sections: list[str] = []
        emitted: set[str] = set()
        ordered_jurisdictions = [
            j for j in [request.jurisdiction, request.secondary_jurisdiction] if j
        ]
        for jurisdiction in ordered_jurisdictions:
            chunks = [
                chunk
                for chunk in request.context_chunks
                if _chunk_jurisdiction(chunk) == jurisdiction
            ]
            if not chunks:
                continue
            lines = [f"## {jurisdiction} Evidence"]
            for chunk in chunks[:2]:
                citation = _citation_for_chunk(chunk)
                if citation in emitted:
                    continue
                emitted.add(citation)
                summary = _brief_chunk_summary(chunk, max_chars=600)
                if summary:
                    lines.append(f"- {summary} Citation: {citation}")
            if len(lines) > 1:
                sections.append("\n".join(lines))

        if sections:
            sections.append(
                "Comparison: both regimes require breach notification, but apply to different regulated data and recipients; use the cited excerpts for the exact timing, recipient, and content duties."
            )
            return "\n\n".join(sections)

    top = request.context_chunks[0]
    summary = _brief_chunk_summary(top)
    if not summary:
        return "No supporting context available for this query; cannot answer."

    citation = _citation_for_chunk(top)
    return f"{summary}\n\nCitation: {citation}"


def _answer_looks_incomplete(answer: str, request: LLMRequest) -> bool:
    stripped = (answer or "").strip()
    if not stripped:
        return True
    words = re.findall(r"\w+", stripped)
    if request.secondary_jurisdiction and len(words) < 60:
        return True
    if len(words) < 35 and not re.search(r"[.!?)]\s*$", stripped):
        return True
    return False


def call_ingestion_model(prompt: str) -> str:
    """
    Use a JSON-constrained model for ingestion validation/repair.

    The legal answering model can be large, but ingestion repair may require many
    small classification calls during one commit.
    """

    if LLM_PROVIDER == "gemini":
        return call_gemini(
            prompt,
            model=GEMINI_INGESTION_MODEL,
            timeout_seconds=GEMINI_INGESTION_TIMEOUT_SECONDS,
            json_mode=True,
            options={"temperature": 0, "num_predict": 256},
        )
    if LLM_PROVIDER == "openrouter":
        return call_openrouter(
            prompt,
            model=OPENROUTER_INGESTION_MODEL,
            timeout_seconds=OPENROUTER_INGESTION_TIMEOUT_SECONDS,
            json_mode=True,
            options={"temperature": 0, "max_tokens": 256},
        )
    if LLM_PROVIDER in {"claude", "anthropic"}:
        return call_claude(
            prompt,
            model=CLAUDE_INGESTION_MODEL,
            timeout_seconds=CLAUDE_INGESTION_TIMEOUT_SECONDS,
            json_mode=True,
            options={"temperature": 0, "max_tokens": 256},
        )
    return call_ollama(
        prompt,
        model=OLLAMA_INGESTION_MODEL,
        timeout_seconds=OLLAMA_INGESTION_TIMEOUT_SECONDS,
        json_mode=True,
        options={"temperature": 0, "num_predict": 256},
    )


def call_ingestion_ollama(prompt: str) -> str:
    """Backward-compatible test hook; routes to the configured ingestion model."""

    return call_ingestion_model(prompt)


def _collect_citations(chunks: List[RAGChunk]) -> List[str]:
    """
    Collect only citations that are strongly related to the query and answer.
    """

    return _collect_relevant_citations(chunks, user_query="", answer_text="")


def _token_set(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) > 2
    }


def _citation_for_chunk(chunk: RAGChunk) -> str:
    prov = chunk.provenance
    iri = prov.law_iri
    if prov.article_number:
        iri = f"{iri}#art-{prov.article_number}"
    return iri


def _collect_relevant_citations(
    chunks: List[RAGChunk],
    user_query: str,
    answer_text: str,
    max_citations: int = 3,
) -> List[str]:
    """
    Score chunks against query+answer overlap and keep the most related citations.
    """

    if not chunks:
        return []

    max_citations = max(1, max_citations)
    query_tokens = _token_set(user_query)
    answer_tokens = _token_set(answer_text)

    scored: List[tuple[int, int, str]] = []
    for idx, chunk in enumerate(chunks):
        chunk_tokens = _token_set(chunk.text or "")
        q_overlap = len(query_tokens & chunk_tokens)
        a_overlap = len(answer_tokens & chunk_tokens)
        score = (2 * a_overlap) + q_overlap
        scored.append((score, idx, _citation_for_chunk(chunk)))

    scored.sort(key=lambda item: (-item[0], item[1]))
    iris: List[str] = []
    for score, _, iri in scored:
        if score <= 0 and iris:
            continue
        if iri not in iris:
            iris.append(iri)
        if len(iris) >= max_citations:
            break

    if not iris:
        # Fallback: preserve at least one deterministic citation.
        first = _citation_for_chunk(chunks[0])
        if first:
            iris.append(first)

    return iris


app = FastAPI(
    title="Legal Auditor LLM Service",
    version="0.1.0",
    description=(
        "LLM backend that wraps the configured model provider and enforces a "
        "prompt template for ontology-grounded legal answers."
    ),
)


@app.get("/health")
def health() -> dict:
    """Lightweight health endpoint."""

    if LLM_PROVIDER == "gemini":
        provider_model, base_url = GEMINI_MODEL, GEMINI_BASE_URL
    elif LLM_PROVIDER == "openrouter":
        provider_model, base_url = OPENROUTER_MODEL, OPENROUTER_BASE_URL
    elif LLM_PROVIDER in {"claude", "anthropic"}:
        provider_model, base_url = CLAUDE_MODEL, ANTHROPIC_BASE_URL
    else:
        provider_model, base_url = OLLAMA_MODEL, OLLAMA_BASE_URL
    return {
        "status": "ok",
        "provider": LLM_PROVIDER,
        "model": provider_model,
        "base_url": base_url,
    }


@app.post("/generate", response_model=LLMResponse)
def generate(request: LLMRequest) -> LLMResponse:
    """
    Generate a legal answer using the configured LLM.

    - Applies the canonical prompt template.
    - Calls the configured LLM provider synchronously.
    - Injects citations derived from the context.
    """

    prompt = build_prompt(request)
    answer = call_llm_provider(prompt, options=_answer_generation_options())
    fallback_used = False
    if _answer_looks_incomplete(answer, request):
        logger.warning("LLM provider returned empty or incomplete answer; using extractive context fallback.")
        answer = _extractive_answer_fallback(request)
        fallback_used = True

    citations = _collect_relevant_citations(
        request.context_chunks,
        user_query=request.user_query,
        answer_text=answer,
        max_citations=3,
    )

    response = LLMResponse(
        answer=answer,
        citations=citations,
        validity="tentative",
        raw_model_info={
            "provider": LLM_PROVIDER,
            "model": (
                GEMINI_MODEL if LLM_PROVIDER == "gemini"
                else OPENROUTER_MODEL if LLM_PROVIDER == "openrouter"
                else CLAUDE_MODEL if LLM_PROVIDER in {"claude", "anthropic"}
                else OLLAMA_MODEL
            ),
            "num_predict": OLLAMA_NUM_PREDICT if LLM_PROVIDER == "ollama" else None,
            "num_ctx": OLLAMA_NUM_CTX if LLM_PROVIDER == "ollama" else None,
            "max_output_tokens": GEMINI_MAX_OUTPUT_TOKENS if LLM_PROVIDER == "gemini" else None,
            "claude_max_output_tokens": (
                CLAUDE_MAX_OUTPUT_TOKENS if LLM_PROVIDER in {"claude", "anthropic"} else None
            ),
            "thinking_budget": GEMINI_THINKING_BUDGET if LLM_PROVIDER == "gemini" else None,
            "openrouter_reasoning_enabled": (
                OPENROUTER_REASONING_ENABLED if LLM_PROVIDER == "openrouter" else None
            ),
            "fallback": "extractive_context" if fallback_used else None,
        },
    )

    return response


@app.post("/rerank", response_model=RerankResponse)
def rerank(request: RerankRequest) -> RerankResponse:
    """
    Score candidate chunks for relevance to a query using the LLM.
    """

    if not request.chunks:
        return RerankResponse(scores=[])

    prompt = build_rerank_prompt(request.query, request.chunks)
    raw = call_ingestion_ollama(prompt)
    scored = _parse_rerank_scores(request.query, request.chunks, raw)
    scores = [RerankScore(**item) for item in scored]
    return RerankResponse(scores=scores)


@app.post("/ingestion/verify", response_model=IngestionVerificationResponse)
def verify_ingestion_extraction(
    request: IngestionVerificationRequest,
) -> IngestionVerificationResponse:
    """
    Validate regex-extracted legal articles before ontology ingestion.

    This endpoint is intentionally strict: malformed LLM output becomes a
    failing verification result so ingestion can fail closed.
    """

    if not request.articles:
        return IngestionVerificationResponse(verdict="pass", items=[])

    prompt = build_ingestion_verification_prompt(request)
    raw = call_ingestion_ollama(prompt)
    return _parse_ingestion_verification(request, raw)


@app.post("/ingestion/repair", response_model=IngestionRepairResponse)
def repair_ingestion_extraction(
    request: IngestionRepairRequest,
) -> IngestionRepairResponse:
    """
    Ask the LLM to repair or reject one failed extracted article candidate.

    Repairs are advisory; ingestion still verifies that returned text is copied
    from the provided raw context before using it.
    """

    prompt = build_ingestion_repair_prompt(request)
    raw = call_ingestion_ollama(prompt)
    return _parse_ingestion_repair(raw)


@app.post("/ingestion/split", response_model=IngestionSplitResponse)
def split_ingestion_article(
    request: IngestionSplitRequest,
) -> IngestionSplitResponse:
    """
    Ask the LLM whether a long article body actually contains multiple merged
    articles and, if so, split them.

    The caller must verify that each returned article's text is an exact span
    of the original body before committing to the ontology.
    """

    prompt = build_ingestion_split_prompt(request)
    raw = call_ingestion_ollama(prompt)
    return _parse_ingestion_split(request, raw)


__all__ = [
    "app",
    "build_prompt",
    "build_ingestion_verification_prompt",
    "build_ingestion_repair_prompt",
    "build_ingestion_split_prompt",
    "call_ollama",
    "call_ingestion_ollama",
]
