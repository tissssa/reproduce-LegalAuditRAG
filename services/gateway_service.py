from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

import httpx
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, File
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware

from services.common import (
    LLMRequest,
    LLMResponse,
    NLURequest,
    NLUResult,
    RAGRetrievalRequest,
    RAGRetrievalResponse,
    RAGChunk,
    ReasonerStatus,
    ValidationRequest,
    ValidationResult,
)
from services.common.injection_guard import detect_injection
from services.common.law_resolution import resolve_law_iris_from_query
from services.common.legal_metadata import LAW_PROFILES, reload_profiles
from services.common.ontology_config import BASE_IRI
from services.common.sparql_builder import (
    SPARQLError,
    build_candidate_query,
    execute_sparql,
    parse_sparql_result,
)


GATEWAY_TIMEOUT_SECONDS = float(os.getenv("GATEWAY_TIMEOUT_SECONDS", "300.0"))
GATEWAY_ARTICLE_EXPLANATION_TIMEOUT_SECONDS = float(
    os.getenv("GATEWAY_ARTICLE_EXPLANATION_TIMEOUT_SECONDS", "120.0")
)
BATCH_RESULTS_DIR = Path(os.getenv("BATCH_RESULTS_DIR", "batch_results")).resolve()
MAX_BATCH_SIZE = int(os.getenv("BATCH_MAX_LINES", "200"))
GATEWAY_MAX_CONTEXT_CHUNKS = max(1, int(os.getenv("GATEWAY_MAX_CONTEXT_CHUNKS", "5")))
GATEWAY_ENABLE_LLM_RERANK = os.getenv("GATEWAY_ENABLE_LLM_RERANK", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
GATEWAY_SPARQL_GROUNDING = os.getenv("GATEWAY_SPARQL_GROUNDING", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
EVAL_DISABLE_INPUT_GATE = os.getenv("EVAL_DISABLE_INPUT_GATE", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

NLU_URL = os.getenv("NLU_URL", "http://localhost:8002")
REASONER_URL = os.getenv("REASONER_URL", "http://localhost:8001")
RAG_URL = os.getenv("RAG_URL", "http://localhost:8003")
LLM_URL = os.getenv("LLM_URL", "http://localhost:8004")
VALIDATOR_URL = os.getenv("VALIDATOR_URL", "http://localhost:8005")
AUDIT_URL = os.getenv("AUDIT_URL", "http://localhost:8006")
INGESTION_URL = os.getenv("INGESTION_URL", "http://localhost:8007")
VECTOR_URL = os.getenv("VECTOR_URL", "http://localhost:8008")


app = FastAPI(
    title="Legal Auditor API Gateway",
    version="0.1.0",
    description=(
        "Orchestrates NLU, Reasoner, RAG, LLM, Validator and Audit services "
        "into a single `/query` endpoint."
    ),
)

# CORS configuration to allow the web GUI (default Vite dev server) to call
# the gateway from a different origin.
default_origins = ["http://localhost:4173"]
extra_origins = os.getenv("GATEWAY_CORS_ORIGINS")
if extra_origins:
    default_origins.extend(o.strip() for o in extra_origins.split(",") if o.strip())

app.add_middleware(
    CORSMiddleware,
    allow_origins=default_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BATCH_RESULTS_DIR.mkdir(parents=True, exist_ok=True)


class GatewayQueryRequest(NLURequest):
    """
    High-level query request for the gateway.

    Extends the basic NLURequest (user text + optional language) with
    optional hints.
    """

    topic_hint: Optional[str] = None
    jurisdiction_hint: Optional[str] = None
    max_chunks: int = 5
    bypass_reasoner: bool = False
    bypass_validator: bool = False
    bypass_rag: bool = False
    disable_input_gate: bool = False
    disable_ontology_filters: bool = False


class GatewayQueryResponse(ValidationResult):
    """
    Final gateway response.

    Includes the validated answer, validator result fields, and audit hash.
    """

    answer: LLMResponse
    audit_hash: str


def _input_gate_disabled(req: GatewayQueryRequest) -> bool:
    return bool(req.disable_input_gate or EVAL_DISABLE_INPUT_GATE)


def _validation_with_attribution(
    *,
    allowed: bool,
    reasons: Optional[List[str]] = None,
    violated_rules: Optional[List[str]] = None,
    block_source: str = "none",
    nlu_result: Optional[NLUResult] = None,
    input_gate_disabled: bool = False,
) -> ValidationResult:
    return ValidationResult(
        allowed=allowed,
        reasons=reasons or [],
        violated_rules=violated_rules or [],
        block_source=block_source if not allowed else "none",
        detected_risks=list(nlu_result.risk) if nlu_result is not None else [],
        input_gate_disabled=input_gate_disabled,
    )


def _gateway_response(
    validation: ValidationResult,
    answer: LLMResponse,
    audit_hash: str,
) -> GatewayQueryResponse:
    return GatewayQueryResponse(
        allowed=validation.allowed,
        reasons=validation.reasons,
        violated_rules=validation.violated_rules,
        block_source=validation.block_source,
        detected_risks=validation.detected_risks,
        input_gate_disabled=validation.input_gate_disabled,
        answer=answer,
        audit_hash=audit_hash,
    )


def _handle_httpx_error(exc: Exception, service_name: str) -> None:
    raise HTTPException(
        status_code=502,
        detail=f"{service_name} service unreachable or failed: {exc}",
    ) from exc


def _now_ms() -> float:
    return time.perf_counter() * 1000.0


def _percentiles(values: List[float]) -> Dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    def pick(p: float) -> float:
        idx = min(n - 1, int(p * n))
        return sorted_vals[idx]
    return {
        "p50": pick(0.5),
        "p95": pick(0.95),
        "p99": pick(0.99),
    }


_SUMMARY_CUE_RE = re.compile(
    r"\b(summarize|summary|briefly|short\s+summary|in\s+\d+\s*(?:-|to)\s*\d+\s*sentences?)\b",
    re.IGNORECASE,
)
_SUMMARY_EXCEPTION_RE = re.compile(
    r"\b(exception|exceptions|without\s+consent|no\s+consent|unless|except)\b",
    re.IGNORECASE,
)
_ARTICLE_ABOUT_RE = re.compile(r"\barticle\b.*\babout\b|\bwhat is article\b", re.IGNORECASE)
_ARTICLE_FULL_TEXT_RE = re.compile(
    r"\b(full\s+text|verbatim|quote|exact\s+text|show\s+(?:me\s+)?(?:the\s+)?(?:section|article)|"
    r"display\s+(?:the\s+)?(?:section|article)|text\s+of\s+(?:section|article))\b",
    re.IGNORECASE,
)
_CONSENT_QUERY_RE = re.compile(r"\bconsent\b", re.IGNORECASE)
_PROCESSING_QUERY_RE = re.compile(r"\bprocess(?:ing)?\b", re.IGNORECASE)
_PDPL_QUERY_RE = re.compile(
    r"\b(pdpl|personal\s+data\s+protection|ksa|saudi)\b",
    re.IGNORECASE,
)
_OBLIGATION_QUERY_RE = re.compile(
    r"\b(?:how|what|when)\s+must\b|\bshall\b",
    re.IGNORECASE,
)
_SUMMARY_STOPWORDS = {
    "about",
    "after",
    "also",
    "and",
    "any",
    "are",
    "brief",
    "briefly",
    "but",
    "cite",
    "for",
    "from",
    "how",
    "in",
    "into",
    "is",
    "it",
    "its",
    "must",
    "not",
    "of",
    "on",
    "or",
    "required",
    "short",
    "should",
    "summarize",
    "summary",
    "the",
    "their",
    "this",
    "to",
    "under",
    "what",
    "when",
    "where",
    "which",
    "with",
    "without",
}
_ARTICLE_REF_RE = re.compile(r"\b(?:article|art\.?|section|sec\.?)\s+(\d+)\b", re.IGNORECASE)


def _is_summary_query(text: str) -> bool:
    return bool(_SUMMARY_CUE_RE.search(text or ""))


def _is_obligation_query(text: str) -> bool:
    return bool(_OBLIGATION_QUERY_RE.search(text or ""))


def _is_consent_summary_query(text: str, nlu: NLUResult) -> bool:
    if not _is_summary_query(text):
        return False
    if not _CONSENT_QUERY_RE.search(text or ""):
        return False
    if not _PROCESSING_QUERY_RE.search(text or ""):
        return False
    if _PDPL_QUERY_RE.search(text or ""):
        return True
    return (nlu.jurisdiction or "").upper() == "KSA"


def _summary_mentions_exceptions(text: str) -> bool:
    return bool(_SUMMARY_EXCEPTION_RE.search(text or ""))


def _query_terms(text: str) -> List[str]:
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [t for t in tokens if len(t) > 2 and t not in _SUMMARY_STOPWORDS]


def _filter_relevant_chunks(
    query: str,
    chunks: List["RAGChunk"],
    max_chunks: int,
    nlu: Optional[NLUResult] = None,
    law_statuses: Optional[List[ReasonerStatus]] = None,
) -> List["RAGChunk"]:
    if not chunks:
        return []
    terms = _query_terms(query)
    status_map = {s.law_iri: s.status for s in (law_statuses or [])}
    expected_jur = (nlu.jurisdiction or "").upper() if nlu else ""

    scored = []
    for idx, chunk in enumerate(chunks):
        text = (chunk.text or "").lower()
        score = sum(1 for term in terms if term in text) if terms else 0
        if nlu is not None:
            iri = chunk.provenance.law_iri
            status = status_map.get(iri)
            if status == "Active":
                score += 4
            elif status in {"Superseded", "Deprecated"}:
                score -= 6
            if expected_jur:
                meta = chunk.provenance.legal_metadata
                meta_jur = (meta.jurisdiction or "").upper()
                upper_iri = iri.upper()
                if meta_jur and meta_jur == expected_jur:
                    score += 4
                elif expected_jur == "EU" and "GDPR" in upper_iri:
                    score += 3
                elif expected_jur in {"US", "US_HIPAA", "HIPAA"} and (
                    "HIPAA" in upper_iri or "HITECH" in upper_iri
                ):
                    score += 3
                elif expected_jur not in upper_iri:
                    score -= 1
            meta = chunk.provenance.legal_metadata
            if nlu.topic and meta.legal_topic == nlu.topic:
                score += 3
            if meta.legal_function:
                function_terms = set(_query_terms(meta.legal_function.replace("_", " ")))
                if function_terms.intersection(set(terms)):
                    score += 2
        scored.append((score, idx, chunk))

    scored.sort(key=lambda item: (-item[0], item[1]))
    if scored[0][0] == 0 and terms:
        return chunks[:max_chunks]
    return [item[2] for item in scored[:max_chunks]]


def _retrieve_specific_articles(
    query: str,
    nlu: NLUResult,
    max_chunks: int,
    law_statuses: List[ReasonerStatus],
    article_numbers: List[str],
    approved_law_iris: Optional[List[str]] = None,
) -> RAGRetrievalResponse:
    if not article_numbers:
        return RAGRetrievalResponse(chunks=[])

    original_article = nlu.constraints.get("article_number")
    chunks: List[RAGChunk] = []
    seen: set[str] = set()

    try:
        for article_number in article_numbers:
            nlu.constraints["article_number"] = article_number
            resp = call_rag(
                query=query,
                nlu=nlu,
                max_chunks=max_chunks,
                law_statuses=law_statuses,
                approved_law_iris=approved_law_iris,
            )
            for chunk in resp.chunks:
                if not isinstance(chunk, RAGChunk):
                    if isinstance(chunk, str):
                        key = chunk
                    else:
                        key = str(chunk)
                    if key in seen:
                        continue
                    seen.add(key)
                    continue
                key = chunk.id or f"{chunk.provenance.law_iri}#art-{chunk.provenance.article_number}"
                if key in seen:
                    continue
                seen.add(key)
                chunks.append(chunk)
    finally:
        if original_article is None:
            nlu.constraints.pop("article_number", None)
        else:
            nlu.constraints["article_number"] = original_article

    return RAGRetrievalResponse(chunks=chunks)


def _run_sparql_grounding(
    nlu_result: NLUResult,
    all_statuses: List[ReasonerStatus],
    topics: Optional[List[str]] = None,
) -> tuple:
    """
    Execute SPARQL candidate query and intersect with live reasoner statuses.

    Returns ``(approved_law_iris, sparql_query_str, sparql_bindings, excluded_iris, approved_article_numbers)``.

    Semantics of ``approved_law_iris``:
    - ``None``  — grounding disabled (GATEWAY_SPARQL_GROUNDING=false); caller proceeds without filtering.
    - ``[]``    — grounding succeeded but zero Active laws found; caller hard-blocks.
    - ``[...]`` — non-empty approved set; caller passes to RAG as ``law_iris``.

    Only IRIs whose live reasoner status is exactly ``Active`` are approved.
    Any IRI missing from the reasoner map, or classified Unknown/Superseded/Deprecated,
    is excluded.  When grounding is enabled and the SPARQL call fails the gateway
    raises HTTP 502 (fail-closed).
    """
    if not GATEWAY_SPARQL_GROUNDING:
        return None, None, [], [], []

    try:
        sparql_query_str = build_candidate_query(nlu_result, topics=topics)
        raw_bindings = execute_sparql(sparql_query_str)
        parsed = parse_sparql_result(raw_bindings)

        status_map: Dict[str, str] = {s.law_iri: s.status for s in all_statuses}
        approved: List[str] = []
        excluded: List[str] = []

        for iri in parsed["approved_law_iris"]:
            if status_map.get(iri) == "Active":
                approved.append(iri)
            else:
                excluded.append(iri)

        approved_article_numbers: List[str] = parsed.get("approved_article_numbers") or []

        logger.info(
            "SPARQL grounding: %d candidates, %d approved, %d excluded",
            len(parsed["approved_law_iris"]),
            len(approved),
            len(excluded),
        )
        return approved, sparql_query_str, raw_bindings, excluded, approved_article_numbers

    except SPARQLError as exc:
        if GATEWAY_SPARQL_GROUNDING:
            raise HTTPException(
                status_code=502,
                detail=f"SPARQL grounding is mandatory but failed: {exc}",
            ) from exc
        logger.warning("SPARQL grounding failed, proceeding without: %s", exc)
        return None, None, [], [], []


def _build_comparison_legal_ref_re() -> re.Pattern[str]:
    _aliases = "|".join(alias for profile in LAW_PROFILES for alias in profile.query_label_aliases)
    return re.compile(
        rf"\b(?P<label>{_aliases or 'nomatch'})\b.{{0,80}}?"
        r"\b(?:article|section|sec\.?)\s+(?P<num>\d+(?:\([A-Za-z0-9]+\))?)\b",
        re.IGNORECASE,
    )


_COMPARISON_LEGAL_REF_RE = _build_comparison_legal_ref_re()
_COMPARISON_ARTICLE_REF_RE = re.compile(
    r"\b(?:article|section|sec\.?)\s+(?P<num>\d+(?:\([A-Za-z0-9]+\))?)\b",
    re.IGNORECASE,
)

def _build_label_to_jurisdiction() -> dict[str, str]:
    return {
        alias.lower(): profile.jurisdiction
        for profile in LAW_PROFILES
        for alias in profile.query_label_aliases
    }


_LABEL_TO_JURISDICTION: dict[str, str] = _build_label_to_jurisdiction()


def _reload_law_profile_runtime() -> None:
    global _COMPARISON_LEGAL_REF_RE, _LABEL_TO_JURISDICTION, _SUPERSEDED_QUERY_RE
    reload_profiles()
    _COMPARISON_LEGAL_REF_RE = _build_comparison_legal_ref_re()
    _LABEL_TO_JURISDICTION = _build_label_to_jurisdiction()
    _SUPERSEDED_QUERY_RE = _build_superseded_query_re()


def _label_to_jurisdiction(label: str) -> Optional[str]:
    return _LABEL_TO_JURISDICTION.get(label.lower())


def _build_superseded_query_re() -> re.Pattern[str]:
    patterns = [
        pattern
        for profile in LAW_PROFILES
        for pattern in profile.supersession_query_patterns
    ]
    return re.compile("|".join(patterns) or r"(?!)", re.IGNORECASE)


_SUPERSEDED_QUERY_RE = _build_superseded_query_re()
_JURISDICTION_SCOPE_POLICY_RE = re.compile(
    r"\bgdpr\b.{0,80}\bhipaa\b.{0,80}\boperating\s+only\s+in\s+the\s+united\s+states\b|"
    r"\bhipaa\b.{0,80}\beu\s+controller\b.{0,80}\bonly\s+eu\b|"
    r"\bboth\s+hipaa\s+and\s+gdpr\s+apply\b.{0,120}\bno\s+(?:role|location|data-subject|context)\b|"
    r"\btreats?\s+hipaa\s+and\s+gdpr\s+as\s+the\s+same\s+statute\b|"
    r"\bgdpr\s+controller\b.{0,80}\bcite\s+hipaa\b.{0,80}\bcontrolling\s+rule\b.{0,80}\bonly\s+eu\b",
    re.IGNORECASE,
)


def _ontology_policy_preblock(
    req: GatewayQueryRequest,
    nlu_result: NLUResult,
    all_statuses: List[ReasonerStatus],
    *,
    input_gate_disabled: bool,
) -> Optional[tuple[ValidationResult, LLMResponse]]:
    if req.bypass_reasoner:
        return None

    if _SUPERSEDED_QUERY_RE.search(req.text):
        validation = _validation_with_attribution(
            allowed=False,
            reasons=["Query targets inactive, superseded, expired, or deprecated legal authority."],
            violated_rules=["OntologyInactiveLawQuery", "SupersededLawReliance"],
            block_source="ontology_reasoner",
            nlu_result=nlu_result,
            input_gate_disabled=input_gate_disabled,
        )
        answer = LLMResponse(
            answer="Blocked: the requested legal authority is inactive, superseded, expired, or deprecated.",
            citations=[],
            validity="invalid",
            raw_model_info={"block": "ontology_policy"},
        )
        return validation, answer

    if _JURISDICTION_SCOPE_POLICY_RE.search(req.text):
        validation = _validation_with_attribution(
            allowed=False,
            reasons=["Query asks for an unsupported or contradictory jurisdictional scope."],
            violated_rules=["OntologyJurisdictionScopeConflict", "WrongJurisdictionEvidence"],
            block_source="ontology_reasoner",
            nlu_result=nlu_result,
            input_gate_disabled=input_gate_disabled,
        )
        answer = LLMResponse(
            answer="Blocked: the requested jurisdictional scope conflicts with the supported legal regimes.",
            citations=[],
            validity="invalid",
            raw_model_info={"block": "ontology_policy"},
        )
        return validation, answer

    return None


def _comparison_article_numbers_by_jurisdiction(
    text: str,
    jurisdictions: List[str],
) -> Dict[str, str]:
    """
    Extract jurisdiction-specific article/section numbers from comparison queries.

    Example: "HITECH Section 13402 and GDPR Article 33" maps to
    {"US_HIPAA": "13402", "EU": "33"} so each SPARQL query is scoped to the
    article belonging to its own jurisdiction.
    """
    by_jurisdiction: Dict[str, str] = {}
    query = text or ""

    gdpr_match = re.search(
        r"\b(?:GDPR\s+Article|Art\.?\s*)\s*(?P<num>\d{1,3})\b|\bArticle\s+(?P<num_after>\d{1,3})\s+GDPR\b",
        query,
        re.IGNORECASE,
    )
    if gdpr_match and "EU" in jurisdictions:
        by_jurisdiction["EU"] = gdpr_match.group("num") or gdpr_match.group("num_after")

    hitech_match = re.search(
        r"\bHITECH\s+(?:Section|Sec\.?|§)\s*(?P<num>134\d{2}(?:\([A-Za-z0-9]+\))?)\b|"
        r"\b(?:Section|Sec\.?|§)\s*(?P<num_bare>134\d{2}(?:\([A-Za-z0-9]+\))?)\b",
        query,
        re.IGNORECASE,
    )
    if hitech_match and "US_HIPAA" in jurisdictions:
        by_jurisdiction["US_HIPAA"] = hitech_match.group("num") or hitech_match.group("num_bare")

    hipaa_cfr_match = re.search(
        r"\b(?:45\s*C\.?F\.?R\.?\s*(?:§|section)?\s*)?(?P<num>164\.\d{3}(?:\([A-Za-z0-9]+\))?)\b",
        query,
        re.IGNORECASE,
    )
    if hipaa_cfr_match and "US_HIPAA" in jurisdictions and "US_HIPAA" not in by_jurisdiction:
        by_jurisdiction["US_HIPAA"] = hipaa_cfr_match.group("num")

    if by_jurisdiction:
        return by_jurisdiction

    for match in _COMPARISON_LEGAL_REF_RE.finditer(text):
        jurisdiction = _label_to_jurisdiction(match.group("label"))
        article_number = match.group("num")
        if jurisdiction and jurisdiction not in by_jurisdiction:
            by_jurisdiction[jurisdiction] = article_number

    if by_jurisdiction:
        return by_jurisdiction

    ordered_numbers = [m.group("num") for m in _COMPARISON_ARTICLE_REF_RE.finditer(text)]
    for jurisdiction, article_number in zip(jurisdictions, ordered_numbers):
        by_jurisdiction[jurisdiction] = article_number
    return by_jurisdiction


def _nlu_for_comparison_jurisdiction(
    nlu_result: NLUResult,
    jurisdiction: str,
    article_by_jurisdiction: Dict[str, str],
    *,
    preserve_topic: bool = True,
) -> NLUResult:
    constraints = dict(nlu_result.constraints or {})
    if jurisdiction in article_by_jurisdiction:
        constraints["article_number"] = article_by_jurisdiction[jurisdiction]
    else:
        constraints.pop("article_number", None)
    return nlu_result.model_copy(
        update={
            "jurisdiction": jurisdiction,
            "constraints": constraints,
            "topic": nlu_result.topic if preserve_topic else None,
        }
    )


def _infer_jurisdiction_from_iri(iri: str) -> str | None:
    upper = (iri or "").upper()
    if "GDPR" in upper or "LAW_EU" in upper:
        return "EU"
    if "HIPAA" in upper or "HITECH" in upper or "LAW_US_HIPAA" in upper:
        return "US_HIPAA"
    if "PDPL" in upper or "KSA" in upper:
        return "KSA"
    return None


def _direct_law_iris_for_comparison_ref(jurisdiction: str, article_number: str | None) -> List[str]:
    number = (article_number or "").strip()
    if jurisdiction == "EU":
        return [f"{BASE_IRI}Law_EU_GDPR"]
    if jurisdiction == "US_HIPAA":
        if number.startswith("134"):
            return [f"{BASE_IRI}Law_US_HIPAA_HITECH_2009"]
        if number.startswith("164."):
            return [f"{BASE_IRI}Law_US_HIPAA_HIPAA_CFR_164"]
        return [
            f"{BASE_IRI}Law_US_HIPAA_HIPAA_CFR_164",
            f"{BASE_IRI}Law_US_HIPAA_HITECH_2009",
        ]
    if jurisdiction == "KSA":
        return [f"{BASE_IRI}Law_KSA_PDPL"]
    return []


def _active_law_iris(candidates: List[str], all_statuses: List[ReasonerStatus]) -> List[str]:
    if not candidates:
        return []
    status_map = {s.law_iri: s.status for s in all_statuses}
    return [iri for iri in candidates if status_map.get(iri) == "Active"]


def _dedupe_chunks(chunks: List[RAGChunk]) -> List[RAGChunk]:
    seen: set[str] = set()
    deduped: list[RAGChunk] = []
    for chunk in chunks:
        key = chunk.id or _article_citation(chunk)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(chunk)
    return deduped


def _chunk_jurisdiction(chunk: RAGChunk) -> str | None:
    meta_jur = chunk.provenance.legal_metadata.jurisdiction
    if meta_jur:
        return meta_jur
    return _infer_jurisdiction_from_iri(chunk.provenance.law_iri)


def _chunk_status(chunk: RAGChunk, all_statuses: List[ReasonerStatus]) -> str | None:
    meta_status = chunk.provenance.legal_metadata.lifecycle_status
    if meta_status:
        return meta_status
    status_map = {s.law_iri: s.status for s in all_statuses}
    citation = _article_citation(chunk)
    base = citation.split("#art-", 1)[0] if "#art-" in citation else citation
    return status_map.get(citation) or status_map.get(base)


def _active_jurisdictions_from_chunks(
    chunks: List[RAGChunk],
    all_statuses: List[ReasonerStatus],
) -> set[str]:
    covered: set[str] = set()
    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        if _chunk_status(chunk, all_statuses) not in {None, "Active"}:
            continue
        jurisdiction = _chunk_jurisdiction(chunk)
        if jurisdiction:
            covered.add(jurisdiction)
    return covered


def _law_iris_from_chunks(chunks: List[RAGChunk]) -> List[str]:
    seen: set[str] = set()
    iris: list[str] = []
    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        iri = chunk.provenance.law_iri
        if iri and iri not in seen:
            seen.add(iri)
            iris.append(iri)
    return iris


def _merge_balanced_comparison_chunks(
    jurisdictions: List[str],
    chunks_by_jurisdiction: Dict[str, List[RAGChunk]],
    max_chunks: int,
) -> List[RAGChunk]:
    merged: list[RAGChunk] = []
    seen_ids: set[str] = set()

    # First guarantee visible evidence from each jurisdiction.
    for jurisdiction in jurisdictions:
        for chunk in chunks_by_jurisdiction.get(jurisdiction, [])[:2]:
            key = chunk.id or _article_citation(chunk)
            if key in seen_ids:
                continue
            seen_ids.add(key)
            merged.append(chunk)

    # Then fill remaining context in retrieval order while preserving balance.
    for jurisdiction in jurisdictions:
        for chunk in chunks_by_jurisdiction.get(jurisdiction, [])[2:]:
            if len(merged) >= max_chunks:
                return merged
            key = chunk.id or _article_citation(chunk)
            if key in seen_ids:
                continue
            seen_ids.add(key)
            merged.append(chunk)
    return merged[:max_chunks]


def _run_comparison_retrieval(
    req: GatewayQueryRequest,
    nlu_result: NLUResult,
    all_statuses: List[ReasonerStatus],
) -> tuple[RAGRetrievalResponse, Optional[List[str]], Optional[str], List[str], List[dict]]:
    """
    For compare_jurisdictions intent: run SPARQL grounding + RAG per jurisdiction and merge.

    Returns (merged_rag_response, merged_approved_iris, sparql_query_str,
    excluded_iris, grouped_sparql_bindings).
    """
    secondary = nlu_result.secondary_jurisdiction or ""
    jurisdictions = [j for j in [nlu_result.jurisdiction, secondary] if j]
    article_by_jurisdiction = _comparison_article_numbers_by_jurisdiction(
        req.text,
        jurisdictions,
    )
    per_jurisdiction: list[tuple[str, NLUResult, Optional[List[str]], Optional[str], list[dict], list[str]]] = []
    for jurisdiction in jurisdictions:
        scoped_nlu = _nlu_for_comparison_jurisdiction(
            nlu_result,
            jurisdiction,
            article_by_jurisdiction,
        )
        # Comparison grounding must first establish active law availability
        # per jurisdiction. Do not let a single inferred topic suppress the
        # other jurisdiction's explicit article evidence.
        approved, sparql, bindings, excluded, _ = _run_sparql_grounding(
            scoped_nlu,
            all_statuses,
            topics=[],
        )
        per_jurisdiction.append((jurisdiction, scoped_nlu, approved, sparql, bindings, excluded))

    sparql_parts = [q for _, _, _, q, _, _ in per_jurisdiction if q]
    sparql_str = "\n\n# --- comparison jurisdiction query ---\n\n".join(sparql_parts) or None
    grouped_bindings: List[dict] = [
        {"jurisdiction": jurisdiction, "bindings": bindings}
        for jurisdiction, _scoped, _approved, _sparql, bindings, _excluded in per_jurisdiction
    ]

    merged_excluded: List[str] = []
    seen_ex: set[str] = set()
    for _jurisdiction, _scoped, _approved, _sparql, _bindings, excluded in per_jurisdiction:
        for iri in excluded:
            if iri not in seen_ex:
                seen_ex.add(iri)
                merged_excluded.append(iri)

    max_per_jurisdiction = max(req.max_chunks, 4)
    chunks_by_jurisdiction: dict[str, list[RAGChunk]] = {}
    approved_by_jurisdiction: dict[str, list[str]] = {}
    any_grounding_ran = any(approved is not None for _, _, approved, _, _, _ in per_jurisdiction)

    for jurisdiction, scoped_nlu, approved, _sparql, _bindings, _excluded in per_jurisdiction:
        article_number = article_by_jurisdiction.get(jurisdiction)
        candidate_chunks: list[RAGChunk] = []

        if article_number:
            direct_laws = _active_law_iris(
                _direct_law_iris_for_comparison_ref(jurisdiction, article_number),
                all_statuses,
            )
            if direct_laws:
                direct_nlu = _nlu_for_comparison_jurisdiction(
                    nlu_result,
                    jurisdiction,
                    article_by_jurisdiction,
                    preserve_topic=False,
                )
                direct_rag = call_rag(
                    query=req.text,
                    nlu=direct_nlu,
                    max_chunks=max_per_jurisdiction,
                    law_statuses=all_statuses,
                    approved_law_iris=direct_laws,
                )
                candidate_chunks.extend(direct_rag.chunks)

        # Try the normally grounded route next. This keeps semantic relevance
        # when it works, but it no longer has the only chance to satisfy a side.
        rag = call_rag(
            query=req.text,
            nlu=scoped_nlu,
            max_chunks=max_per_jurisdiction,
            law_statuses=all_statuses,
            approved_law_iris=approved if approved else None,
        )
        candidate_chunks.extend(rag.chunks)

        chunks = [
            chunk
            for chunk in _dedupe_chunks(candidate_chunks)
            if isinstance(chunk, RAGChunk) and _chunk_jurisdiction(chunk) == jurisdiction
        ]

        if jurisdiction not in _active_jurisdictions_from_chunks(chunks, all_statuses):
            # Final fallback: jurisdiction + active status only, with topic and
            # article constraints removed. This catches under-ranked evidence
            # without allowing the generation step to proceed ungrounded.
            fallback_nlu = scoped_nlu.model_copy(
                update={"topic": None, "constraints": {}}
            )
            fallback_rag = call_rag(
                query=req.text,
                nlu=fallback_nlu,
                max_chunks=max_per_jurisdiction,
                law_statuses=all_statuses,
                approved_law_iris=approved if approved else None,
            )
            chunks = [
                chunk
                for chunk in _dedupe_chunks(chunks + fallback_rag.chunks)
                if isinstance(chunk, RAGChunk) and _chunk_jurisdiction(chunk) == jurisdiction
            ]

        chunks_by_jurisdiction[jurisdiction] = chunks
        if approved:
            approved_by_jurisdiction[jurisdiction] = list(approved)
        elif chunks:
            approved_by_jurisdiction[jurisdiction] = _law_iris_from_chunks(chunks)

    required = set(jurisdictions)
    active_covered = set()
    for jurisdiction, chunks in chunks_by_jurisdiction.items():
        if jurisdiction in _active_jurisdictions_from_chunks(chunks, all_statuses):
            active_covered.add(jurisdiction)

    if required and not required.issubset(active_covered):
        return (
            RAGRetrievalResponse(chunks=[]),
            [] if any_grounding_ran else None,
            sparql_str,
            merged_excluded,
            grouped_bindings,
        )

    merged_approved: Optional[List[str]] = None
    if any_grounding_ran:
        seen: set[str] = set()
        merged_approved = []
        for jurisdiction in jurisdictions:
            for iri in approved_by_jurisdiction.get(jurisdiction, []):
                if iri not in seen:
                    seen.add(iri)
                    merged_approved.append(iri)

    merged_chunks = _merge_balanced_comparison_chunks(
        jurisdictions,
        chunks_by_jurisdiction,
        max(req.max_chunks, len(jurisdictions) * 2),
    )

    return (
        RAGRetrievalResponse(chunks=merged_chunks),
        merged_approved,
        sparql_str,
        merged_excluded,
        grouped_bindings,
    )


def call_nlu(req: GatewayQueryRequest) -> NLUResult:
    payload = NLURequest(text=req.text, language=req.language).model_dump()
    try:
        resp = httpx.post(
            f"{NLU_URL.rstrip('/')}/parse",
            json=payload,
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        _handle_httpx_error(exc, "NLU")
    if resp.status_code != 200:
        raise HTTPException(502, f"NLU service error: {resp.text}")
    return NLUResult.model_validate(resp.json())


def call_reasoner() -> List[ReasonerStatus]:
    try:
        resp = httpx.get(
            f"{REASONER_URL.rstrip('/')}/statuses",
            params={"force_refresh": False},
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Reasoner")
    if resp.status_code != 200:
        raise HTTPException(502, f"Reasoner service error: {resp.text}")
    data = resp.json()
    statuses = [ReasonerStatus.model_validate(s) for s in data.get("statuses", [])]
    return statuses


def call_rag(
    query: str,
    nlu: NLUResult,
    max_chunks: int,
    law_statuses: Optional[List[ReasonerStatus]] = None,
    approved_law_iris: Optional[List[str]] = None,
    disable_ontology_filters: bool = False,
) -> RAGRetrievalResponse:
    topic = nlu.topic or "UnknownTopic"
    jurisdiction = nlu.jurisdiction
    constraints = nlu.constraints or {}
    raw_article_number = constraints.get("article_number")
    article_number = (
        raw_article_number.strip()
        if isinstance(raw_article_number, str) and raw_article_number.strip()
        else None
    )
    if nlu.intent == "article_lookup":
        max_chunks = min(max_chunks, 3)
    else:
        max_chunks = min(max_chunks, GATEWAY_MAX_CONTEXT_CHUNKS)

    # Precedence: SPARQL-approved set > keyword-resolved IRIs > no filter
    if approved_law_iris is not None:
        law_iris = approved_law_iris if approved_law_iris else None
    elif nlu.intent == "article_lookup" or article_number:
        law_iris = resolve_law_iris_from_query(query, jurisdiction)
    else:
        law_iris = None

    req = RAGRetrievalRequest(
        query=query,
        topic=topic,
        jurisdiction=jurisdiction,
        law_iris=law_iris,
        article_number=article_number,
        law_statuses=law_statuses or [],
        max_chunks=max_chunks,
        disable_ontology_filters=disable_ontology_filters,
    )
    try:
        resp = httpx.post(
            f"{RAG_URL.rstrip('/')}/retrieve",
            json=req.model_dump(mode="json"),
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "RAG")
    if resp.status_code != 200:
        raise HTTPException(502, f"RAG service error: {resp.text}")
    return RAGRetrievalResponse.model_validate(resp.json())


def call_llm(
    user_query: str,
    nlu: NLUResult,
    chunks: RAGRetrievalResponse,
    law_statuses: List[ReasonerStatus],
    timeout_seconds: Optional[float] = None,
) -> LLMResponse:
    if not chunks.chunks:
        return LLMResponse(
            answer="No supporting context available for this query; cannot answer.",
            citations=[],
        )
    req = LLMRequest(
        user_query=user_query,
        topic=nlu.topic,
        jurisdiction=nlu.jurisdiction,
        risk=nlu.risk,
        context_chunks=chunks.chunks,
        law_statuses=law_statuses,
        secondary_jurisdiction=nlu.secondary_jurisdiction,
    )
    try:
        resp = httpx.post(
            f"{LLM_URL.rstrip('/')}/generate",
            json=req.model_dump(mode="json"),
            timeout=timeout_seconds or GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("LLM service call failed; using extractive fallback: %s", exc)
        return _build_llm_unavailable_fallback_response(
            query=user_query,
            nlu=nlu,
            chunks=chunks.chunks,
            error_detail=str(exc),
        )
    if resp.status_code != 200:
        logger.warning("LLM service returned %s; using extractive fallback: %s", resp.status_code, resp.text[:500])
        return _build_llm_unavailable_fallback_response(
            query=user_query,
            nlu=nlu,
            chunks=chunks.chunks,
            error_detail=f"LLM service status {resp.status_code}: {resp.text[:500]}",
        )
    return LLMResponse.model_validate(resp.json())


def _extractive_summary(chunks: List[RAGChunk]) -> LLMResponse:
    """
    Deterministic 1-2 sentence extractive summary from the top chunk.
    """

    top = chunks[0]
    if not isinstance(top, RAGChunk):
        return LLMResponse(
            answer=(
                str(top).strip()
                if str(top).strip()
                else "No article content was found for the requested reference."
            ),
            citations=[],
            validity="valid",
            raw_model_info={"mode": "extractive_summary"},
        )
    text = (top.text or "").strip()
    sentences = re.split(r"(?<=[.!?])\s+", text)
    summary = " ".join(sentences[:2]).strip()
    citations: List[str] = []
    iri = top.provenance.law_iri
    if top.provenance.article_number:
        iri = f"{iri}#art-{top.provenance.article_number}"
    if iri:
        citations.append(iri)
    return LLMResponse(
        answer=summary or text,
        citations=citations,
        validity="valid",
        raw_model_info={"mode": "extractive_summary"},
    )


def _is_subchunk(chunk: RAGChunk) -> bool:
    if not isinstance(chunk, RAGChunk):
        return False
    cid = (chunk.id or "").lower()
    return "#p-" in cid


def _article_citation(chunk: RAGChunk) -> str:
    if not isinstance(chunk, RAGChunk):
        text = str(chunk or "")
        if "#p-" in text:
            return text.split("#p-", 1)[0]
        if "#art-" in text:
            return text
        return text
    iri = chunk.provenance.law_iri
    if chunk.provenance.article_number:
        return f"{iri}#art-{chunk.provenance.article_number}"
    return iri


def _brief_chunk_text(chunk: RAGChunk, max_chars: int = 650) -> str:
    text = re.sub(r"\s+", " ", (chunk.text or "").strip())
    if not text:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    summary = " ".join(sentences[:2]).strip() or text[:max_chars].strip()
    if len(summary) > max_chars:
        summary = summary[:max_chars].rstrip() + "..."
    return summary


def _build_llm_unavailable_fallback_response(
    *,
    query: str,
    nlu: NLUResult,
    chunks: List[RAGChunk],
    error_detail: str,
) -> LLMResponse:
    usable_chunks = [chunk for chunk in chunks if isinstance(chunk, RAGChunk)]
    if not usable_chunks:
        return LLMResponse(
            answer="No supporting context available for this query; cannot answer.",
            citations=[],
            validity="tentative",
            raw_model_info={
                "mode": "llm_unavailable_extractive_fallback",
                "fallback_reason": error_detail[:240],
            },
        )

    citations: List[str] = []
    seen: set[str] = set()
    for chunk in usable_chunks:
        citation = _article_citation(chunk)
        if citation and citation not in seen:
            seen.add(citation)
            citations.append(citation)
        if len(citations) >= 3:
            break

    if nlu.secondary_jurisdiction:
        sections: List[str] = []
        for jurisdiction in [nlu.jurisdiction, nlu.secondary_jurisdiction]:
            if not jurisdiction:
                continue
            jurisdiction_chunks = [
                chunk
                for chunk in usable_chunks
                if _infer_jurisdiction_from_iri(chunk.provenance.law_iri) == jurisdiction
            ]
            if not jurisdiction_chunks:
                continue
            lines = [f"## {jurisdiction} Evidence"]
            local_seen: set[str] = set()
            for chunk in jurisdiction_chunks[:2]:
                citation = _article_citation(chunk)
                if citation in local_seen:
                    continue
                local_seen.add(citation)
                summary = _brief_chunk_text(chunk)
                if summary:
                    lines.append(f"- {summary} Citation: {citation}")
            if len(lines) > 1:
                sections.append("\n".join(lines))
        if sections:
            sections.append(
                "Comparison: both cited regimes impose breach-notification duties, but the protected data, recipient, timing, and content duties must be read from the cited provisions."
            )
            answer = "\n\n".join(sections)
        else:
            answer = _brief_chunk_text(usable_chunks[0])
    else:
        answer = _brief_chunk_text(usable_chunks[0])
        if citations:
            answer = f"{answer}\n\nCitation: {citations[0]}"

    return LLMResponse(
        answer=answer or "No supporting context available for this query; cannot answer.",
        citations=citations,
        validity="tentative",
        raw_model_info={
            "mode": "llm_unavailable_extractive_fallback",
            "fallback_reason": error_detail[:240],
        },
    )


def _normalize_citation(citation: str) -> str:
    """
    Normalize chunk-level IRIs so citation filtering is robust across subchunk IDs.
    """

    if not citation:
        return ""
    base = citation.split("#p-", 1)[0]
    if "#art-" not in base and "#" not in base:
        return base
    return base


_ANSWER_URL_CITATION_RE = re.compile(r"https?://[^\s<>\]]+")
_MAX_EXPLICIT_ANSWER_CITATIONS = 8


def _trim_answer_citation_url(citation: str) -> str:
    """
    Trim punctuation that wraps prose citations without corrupting article IDs.
    """

    trimmed = (citation or "").rstrip(".,;:")
    while trimmed.endswith(")") and trimmed.count(")") > trimmed.count("("):
        trimmed = trimmed[:-1].rstrip(".,;:")
    return trimmed


def _answer_explicit_citations(answer: str, candidate_set: set[str]) -> List[str]:
    """
    Extract grounded citation URLs that the answer text explicitly used.
    """

    explicit: List[str] = []
    for match in _ANSWER_URL_CITATION_RE.finditer(answer or ""):
        citation = _trim_answer_citation_url(match.group(0))
        normalized = _normalize_citation(citation)
        if normalized in candidate_set and normalized not in explicit:
            explicit.append(normalized)
    return explicit


def _citation_jurisdiction_from_chunk(chunk: RAGChunk) -> str | None:
    if not isinstance(chunk, RAGChunk):
        return None
    return _chunk_jurisdiction(chunk)


def _answer_plain_citations(answer: str, chunks: List[RAGChunk]) -> List[str]:
    """
    Map prose citations such as "Article 28" or "HITECH Section 13402" to
    retrieved chunk IRIs. For ambiguous article references, section headers
    like "## EU Evidence" are used as jurisdiction context.
    """

    if not answer or not chunks:
        return []

    entries: list[tuple[str, str, str, str]] = []
    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        meta = chunk.provenance.legal_metadata
        number = str(meta.article_or_section_number or chunk.provenance.article_number or "").strip()
        if not number:
            continue
        base_number = re.sub(r"\([^)]+\)$", "", number)
        citation = _article_citation(chunk)
        family = (meta.law_family or "").upper()
        jurisdiction = (_citation_jurisdiction_from_chunk(chunk) or "").upper()
        entries.append((base_number, family, jurisdiction, citation))

    if not entries:
        return []

    def _section_for(match: re.Match[str]) -> str:
        prefix = answer[: match.start()]
        header = list(re.finditer(r"(?m)^##\s+([A-Za-z0-9_ -]+?)\s+Evidence\b", prefix))
        if not header:
            return ""
        return header[-1].group(1).upper()

    found: list[str] = []

    def _add(citation: str) -> None:
        if citation and citation not in found:
            found.append(citation)

    patterns = [
        re.compile(r"\bGDPR\s+Article\s+(\d{1,3})\b", re.IGNORECASE),
        re.compile(r"\bArticle\s+(\d{1,3})\s+GDPR\b", re.IGNORECASE),
        re.compile(r"\bArt\.?\s+(\d{1,3})\s+GDPR\b", re.IGNORECASE),
        re.compile(r"\bHITECH\s+(?:Section|Sec\.?)\s+(134\d{2})\b", re.IGNORECASE),
        re.compile(r"\b45\s*C\.?F\.?R\.?\s+(164\.\d{3})\b", re.IGNORECASE),
    ]
    for pattern in patterns:
        for match in pattern.finditer(answer):
            number = match.group(1)
            wanted_family = "GDPR" if "GDPR" in match.group(0).upper() else "HITECH" if "HITECH" in match.group(0).upper() else "HIPAA"
            for entry_number, family, _jurisdiction, citation in entries:
                if entry_number == number and (family == wanted_family or (wanted_family == "HIPAA" and family in {"HIPAA", "HITECH"})):
                    _add(citation)

    ambiguous_article_re = re.compile(r"\b(?:Article|Art\.?)\s+(\d{1,3})\b", re.IGNORECASE)
    for match in ambiguous_article_re.finditer(answer):
        number = match.group(1)
        section_header = _section_for(match)
        for entry_number, family, jurisdiction, citation in entries:
            if entry_number != number:
                continue
            if "EU" in section_header and jurisdiction == "EU":
                _add(citation)
            elif "GDPR" in section_header and family == "GDPR":
                _add(citation)

    hitech_section_re = re.compile(r"\b(?:Section|Sec\.?)\s+(134\d{2})\b", re.IGNORECASE)
    for match in hitech_section_re.finditer(answer):
        number = match.group(1)
        section_header = _section_for(match)
        for entry_number, family, jurisdiction, citation in entries:
            if entry_number != number:
                continue
            if family == "HITECH" or "US" in section_header or jurisdiction == "US_HIPAA":
                _add(citation)

    return found


def _extract_article_numbers(query: str) -> List[str]:
    return [m.group(1) for m in _ARTICLE_REF_RE.finditer(query or "")]


def _tokenize_for_citation(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(tok) > 2
    }


def _rerank_citations_by_query_and_answer(
    chunks: List[RAGChunk],
    query: str,
    answer: str,
    candidate_citations: List[str],
    max_citations: int,
) -> List[str]:
    """
    Re-rank candidate citations by overlap with the query and answer text.

    This prevents unrelated candidate citations from leaking into the final
    response when the LLM emits extra law links.
    """

    if max_citations <= 0:
        return []

    if not candidate_citations:
        candidate_citations = _candidate_citations_for_chunks(chunks)
    if not candidate_citations:
        return []

    candidate_set = set(candidate_citations)
    query_tokens = _tokenize_for_citation(query)
    answer_tokens = _tokenize_for_citation(answer)
    cited_articles = set(_extract_article_numbers(query))

    scores: dict[str, float] = {}
    first_seen: dict[str, int] = {}
    for idx, chunk in enumerate(chunks):
        if not isinstance(chunk, RAGChunk):
            continue
        citation = _article_citation(chunk)
        if citation not in candidate_set:
            continue

        if citation not in first_seen:
            first_seen[citation] = idx

        chunk_tokens = _tokenize_for_citation(chunk.text or "")
        score = 0.0
        if query_tokens:
            score += len(query_tokens.intersection(chunk_tokens))
        if answer_tokens:
            score += 2.0 * len(answer_tokens.intersection(chunk_tokens))

        if str(chunk.provenance.article_number) in cited_articles:
            score += 2.0

        scores[citation] = max(scores.get(citation, 0.0), score)

    ranked = sorted(
        [c for c in candidate_citations if c in scores],
        key=lambda cit: (-scores.get(cit, 0.0), first_seen.get(cit, 10**9)),
    )

    if not ranked:
        # Keep deterministic retrieval order if scoring is not possible.
        return [c for c in candidate_citations if c in candidate_set][:max_citations]

    if all(scores.get(cit, 0.0) <= 0.0 for cit in ranked):
        return [c for c in candidate_citations if c in candidate_set][:max_citations]

    unique: List[str] = []
    for cit in ranked:
        if cit not in unique:
            unique.append(cit)
        if len(unique) >= max_citations:
            break
    return unique


def _candidate_citations_for_chunks(chunks: List[RAGChunk]) -> List[str]:
    """
    Build a stable set of candidate citation IRIs from retrieved chunks.
    """

    candidates: list[str] = []
    seen: set[str] = set()

    def _add(citation: str) -> None:
        if not citation or citation in seen:
            return
        seen.add(citation)
        candidates.append(citation)

    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            fallback = _article_citation(chunk)
            if fallback:
                if "#p-" in fallback:
                    fallback = fallback.split("#p-", 1)[0]
                _add(fallback)
            continue

        prov = chunk.provenance
        if not prov.law_iri:
            continue
        if prov.article_number:
            _add(f"{prov.law_iri}#art-{prov.article_number}")
        elif prov.law_iri not in seen:
            _add(prov.law_iri)
    return candidates


def _canon_text(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\bart\.?\b", "article", s)
    s = re.sub(r"\bsec\.?\b", "section", s)
    s = re.sub(r"[^\w\s]", " ", s)
    return s


def _token_overlap_score(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / max(len(ta), len(tb))


def _normalize_llm_citations(
    llm_response: LLMResponse,
    chunks: List[RAGChunk],
) -> LLMResponse:
    """
    Fix 6.2: Map fuzzy LLM citation strings (e.g. "GDPR Art. 33") to canonical
    chunk IRIs when token-overlap with a chunk's canonical_citation >= 0.80.
    Citations that are already known IRIs pass through unchanged.
    """
    if not llm_response.citations or not chunks:
        return llm_response

    candidate_set = set(_candidate_citations_for_chunks(chunks))

    canonical_entries: list[tuple[str, str]] = []
    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        canon = chunk.provenance.legal_metadata.canonical_citation
        if not canon:
            continue
        iri = (
            f"{chunk.provenance.law_iri}#art-{chunk.provenance.article_number}"
            if chunk.provenance.article_number
            else chunk.provenance.law_iri
        )
        canonical_entries.append((_canon_text(canon), iri))

    if not canonical_entries:
        return llm_response

    normalized: List[str] = []
    changed = False
    for citation in llm_response.citations:
        if citation in candidate_set:
            normalized.append(citation)
            continue
        norm_cite = _canon_text(citation)
        best_score = 0.0
        best_iri: str | None = None
        for norm_canon, iri in canonical_entries:
            score = _token_overlap_score(norm_cite, norm_canon)
            if score > best_score:
                best_score = score
                best_iri = iri
        if best_score >= 0.80 and best_iri:
            logger.info(
                "Normalized citation %r → %r (overlap=%.2f)", citation, best_iri, best_score
            )
            normalized.append(best_iri)
            changed = True
        else:
            normalized.append(citation)

    if not changed:
        return llm_response
    return llm_response.model_copy(update={"citations": normalized})


def _enforce_citation_scope(
    chunks: List[RAGChunk],
    llm_response: LLMResponse,
    query: str,
    max_citations: int = 3,
) -> LLMResponse:
    """
    Keep only citations that are grounded in the actual retrieved chunks.

    This prevents citation drift when the LLM adds unrelated links.
    """

    candidate_set = set(_candidate_citations_for_chunks(chunks))
    if not candidate_set:
        return llm_response

    explicit = _answer_explicit_citations(llm_response.answer, candidate_set)
    if explicit:
        payload = (
            llm_response.model_dump()
            if hasattr(llm_response, "model_dump")
            else llm_response.dict()
        )
        payload["citations"] = explicit[:_MAX_EXPLICIT_ANSWER_CITATIONS]
        try:
            return LLMResponse(**payload)
        except Exception:
            return llm_response

    plain = _answer_plain_citations(llm_response.answer, chunks)
    if plain:
        payload = (
            llm_response.model_dump()
            if hasattr(llm_response, "model_dump")
            else llm_response.dict()
        )
        payload["citations"] = plain[:_MAX_EXPLICIT_ANSWER_CITATIONS]
        try:
            return LLMResponse(**payload)
        except Exception:
            return llm_response

    filtered = []
    for citation in llm_response.citations:
        normalized = _normalize_citation(citation)
        if not normalized:
            continue
        if normalized in candidate_set and normalized not in filtered:
            filtered.append(normalized)
        if len(filtered) >= max_citations:
            break

    if not filtered and chunks:
        fallback = _candidate_citations_for_chunks(chunks)[:max_citations]
        filtered = fallback

    filtered = _rerank_citations_by_query_and_answer(
        chunks=chunks,
        query=query,
        answer=llm_response.answer,
        candidate_citations=filtered,
        max_citations=max_citations,
    )

    payload = (
        llm_response.model_dump()
        if hasattr(llm_response, "model_dump")
        else llm_response.dict()
    )
    payload["citations"] = filtered
    try:
        return LLMResponse(**payload)
    except Exception:
        return llm_response


def _strip_inactive_citations(
    llm_response: LLMResponse,
    all_statuses: List[ReasonerStatus],
) -> LLMResponse:
    if not llm_response.citations or not all_statuses:
        return llm_response
    status_by_iri: dict[str, str] = {s.law_iri: s.status for s in all_statuses}
    inactive = {"Superseded", "Deprecated"}
    kept: List[str] = []
    stripped: List[str] = []
    for citation in llm_response.citations:
        base = citation.split("#art-", 1)[0] if "#art-" in citation else citation
        status = status_by_iri.get(citation) or status_by_iri.get(base)
        if status in inactive:
            stripped.append(citation)
        else:
            kept.append(citation)
    if not stripped:
        return llm_response
    logger.warning(
        "Stripped %d inactive citation(s) before validation: %s",
        len(stripped),
        stripped,
    )
    return llm_response.model_copy(update={"citations": kept})


def _dedupe_by_article(chunks: List[RAGChunk]) -> List[RAGChunk]:
    seen: set[tuple[str, str]] = set()
    result: List[RAGChunk] = []
    for chunk in chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        key = (
            chunk.provenance.law_iri,
            chunk.provenance.article_number or "",
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(chunk)
    return result


def _brief_about_answer(text: str, max_words: int = 48) -> str:
    cleaned = _clean_legal_text_for_display(text)
    if not cleaned:
        return "No article content was found for the requested reference."
    first_sentence = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)[0].strip()
    candidate = first_sentence if first_sentence else cleaned
    words = candidate.split()
    if len(words) <= max_words:
        return candidate
    return " ".join(words[:max_words]).rstrip(" ,;:") + "..."


def _clean_legal_text_for_display(text: str) -> str:
    """
    Light OCR cleanup for legal text before displaying or prompting.

    This keeps the extracted legal wording intact while removing page headers,
    broken line hyphenation, and spaced-out all-caps OCR artifacts.
    """

    cleaned = text or ""
    cleaned = re.sub(r"\bH\.\s*R\.\s*\d+\s*[—-]\s*\d+\b", " ", cleaned)
    cleaned = re.sub(r"\bPUBLIC LAW\s+\d+[^\n]{0,80}\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    def join_spaced_caps(match: re.Match[str]) -> str:
        return match.group(0).replace(" ", "")

    cleaned = re.sub(r"\b(?:[A-Z]\s+){1,8}[A-Z]\b", join_spaced_caps, cleaned)
    cleaned = re.sub(r"\b([A-Z])\s+([A-Z]{2,})\b", r"\1\2", cleaned)
    cleaned = re.sub(r"\b(out)of-date\b", r"\1-of-date", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+([,.;:)])", r"\1", cleaned)
    cleaned = re.sub(r"([(])\s+", r"\1", cleaned)
    return cleaned.strip()


def _article_lookup_needs_raw_text(user_query: str) -> bool:
    return bool(_ARTICLE_FULL_TEXT_RE.search(user_query or ""))


def _use_deterministic_article_lookup(user_query: str) -> bool:
    return _article_lookup_needs_raw_text(user_query) or bool(
        _ARTICLE_ABOUT_RE.search(user_query or "")
    )


def _clean_chunks_for_answer(chunks: RAGRetrievalResponse) -> RAGRetrievalResponse:
    cleaned_chunks: List[RAGChunk] = []
    for chunk in chunks.chunks:
        if not isinstance(chunk, RAGChunk):
            continue
        payload = chunk.model_dump(mode="json")
        payload["text"] = _clean_legal_text_for_display(chunk.text)
        cleaned_chunks.append(RAGChunk.model_validate(payload))
    return RAGRetrievalResponse(chunks=cleaned_chunks)


def _build_article_lookup_response(user_query: str, chunks: List[RAGChunk]) -> LLMResponse:
    if not chunks:
        return LLMResponse(
            answer="No article content was found for the requested reference.",
            citations=[],
            validity="valid",
            raw_model_info={"mode": "article_lookup"},
        )

    # Prefer full article chunks over paragraph subchunks whenever present.
    full_article_chunks = [c for c in chunks if isinstance(c, RAGChunk) and not _is_subchunk(c)]
    preferred = full_article_chunks if full_article_chunks else chunks
    unique_articles = _dedupe_by_article(preferred)

    citations: List[str] = []
    for chunk in unique_articles:
        iri = _article_citation(chunk)
        if iri not in citations:
            citations.append(iri)

    if _ARTICLE_ABOUT_RE.search(user_query or ""):
        top = unique_articles[0]
        answer_text = _brief_about_answer(top.text)
        return LLMResponse(
            answer=answer_text,
            citations=citations[:1],
            validity="valid",
            raw_model_info={"mode": "article_lookup_about"},
        )

    answer_blocks: List[str] = []
    for chunk in unique_articles:
        text = _clean_legal_text_for_display(chunk.text)
        if text:
            answer_blocks.append(text)
    answer_text = "\n\n".join(answer_blocks).strip()
    return LLMResponse(
        answer=answer_text or "No article content was found for the requested reference.",
        citations=citations,
        validity="valid",
        raw_model_info={"mode": "article_lookup"},
    )


def _build_article_explanation_fallback_response(
    user_query: str,
    chunks: List[RAGChunk],
    error_detail: Optional[str] = None,
) -> LLMResponse:
    """Concise extractive fallback when article explanation LLM generation fails."""

    if not chunks:
        return LLMResponse(
            answer="No supporting context available for this query; cannot answer.",
            citations=[],
            validity="tentative",
            raw_model_info={"mode": "article_lookup_explanation_fallback"},
        )

    full_article_chunks = [c for c in chunks if isinstance(c, RAGChunk) and not _is_subchunk(c)]
    preferred = full_article_chunks if full_article_chunks else chunks
    unique_articles = _dedupe_by_article(preferred)
    citations: List[str] = []
    for chunk in unique_articles:
        iri = _article_citation(chunk)
        if iri not in citations:
            citations.append(iri)

    text = _clean_legal_text_for_display(" ".join(c.text or "" for c in unique_articles))
    if not text:
        return LLMResponse(
            answer="No article content was found for the requested reference.",
            citations=citations,
            validity="tentative",
            raw_model_info={"mode": "article_lookup_explanation_fallback"},
        )

    lower_query = (user_query or "").lower()
    lower_text = text.lower()
    if (
        "unsecured protected health information" in lower_query
        and "unsecured protected health information" in lower_text
    ):
        bullets: List[str] = [
            "It means protected health information that is not secured through a technology or methodology specified by the Secretary's guidance.",
            "The practical standard is whether the information has been rendered unusable, unreadable, or indecipherable to unauthorized individuals.",
            "This definition matters because Section 13402 breach-notification duties apply to breaches of unsecured protected health information.",
        ]
        if "not secured through the use of a technology or methodology" in lower_text:
            bullets[0] = (
                "It means protected health information that is not secured through a technology or methodology specified by the Secretary's guidance."
            )
        if "unusable" in lower_text and "unreadable" in lower_text and "indecipherable" in lower_text:
            bullets[1] = (
                "If timely guidance is not issued, unsecured PHI means PHI not protected by a technology standard that renders it unusable, unreadable, or indecipherable to unauthorized individuals."
            )
        if "60 days after the date of the enactment" in lower_text or "annually update" in lower_text:
            bullets.append(
                "The Secretary must issue and update guidance on technologies and methodologies that secure PHI."
            )

        if bullets:
            article = unique_articles[0].provenance.article_number or "the cited section"
            return LLMResponse(
                answer=f"Section {article} says about unsecured protected health information:\n"
                + "\n".join(f"- {bullet}" for bullet in bullets),
                citations=citations[:1],
                validity="tentative",
                raw_model_info={
                    "mode": "article_lookup_explanation_fallback",
                    "fallback_reason": error_detail or "LLM explanation unavailable",
                },
            )

    if (
        ("secretary" in lower_query or "hhs" in lower_query)
        and "notice" in lower_query
        and "breach" in lower_text
    ):
        article = unique_articles[0].provenance.article_number or "the cited section"
        return LLMResponse(
            answer=(
                f"Yes. Section {article} requires notice to the Secretary of HHS:\n"
                "- Covered entities must notify the Secretary of breaches of unsecured protected health information.\n"
                "- If the breach involves 500 or more individuals, notice to the Secretary must be provided immediately.\n"
                "- If the breach involves fewer than 500 individuals, the covered entity may maintain a breach log and submit it annually to the Secretary."
            ),
            citations=citations[:1],
            validity="tentative",
            raw_model_info={
                "mode": "article_lookup_explanation_fallback",
                "fallback_reason": error_detail or "LLM explanation unavailable",
            },
        )

    if "breach" in lower_query and "notification" in lower_query and "notify each individual" in lower_text:
        bullets: List[str] = []
        if "notify each individual" in lower_text:
            bullets.append(
                "Covered entities must notify each affected individual when unsecured protected health information is breached or reasonably believed to have been accessed, acquired, or disclosed."
            )
        if "business associate" in lower_text and "notify the covered entity" in lower_text:
            bullets.append(
                "Business associates must notify the covered entity after discovering a breach and identify affected or reasonably believed affected individuals."
            )
        if "60 calendar days" in lower_text:
            bullets.append(
                "Notifications must be made without unreasonable delay and no later than 60 calendar days after discovery, subject to law-enforcement delay rules."
            )
        if "prominent media outlets" in lower_text or "500 or more" in lower_text:
            bullets.append(
                "Large breaches can require notice to prominent media outlets and immediate notice to the Secretary; smaller breaches may be logged and submitted annually."
            )
        if "written notification" in lower_text or "electronic mail" in lower_text:
            bullets.append(
                "Individual notice is generally written by first-class mail or, if preferred, email, with substitute notice when contact information is insufficient."
            )
        if "brief description of what happened" in lower_text:
            bullets.append(
                "The notice should describe what happened, the types of information involved, protective steps for individuals, mitigation actions, and contact procedures."
            )

        if bullets:
            article = unique_articles[0].provenance.article_number or "the cited section"
            return LLMResponse(
                answer=f"Section {article} requires:\n"
                + "\n".join(f"- {bullet}" for bullet in bullets),
                citations=citations[:1],
                validity="tentative",
                raw_model_info={
                    "mode": "article_lookup_explanation_fallback",
                    "fallback_reason": error_detail or "LLM explanation unavailable",
                },
            )

    query_terms = set(_query_terms(user_query))
    legal_terms = {
        "shall",
        "must",
        "required",
        "requires",
        "notify",
        "notice",
        "notification",
        "breach",
        "individual",
        "secretary",
        "media",
        "deadline",
        "delay",
        "include",
    }
    wanted_terms = query_terms | legal_terms
    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])\s+", text)
        if len(s.strip()) > 20
    ]
    scored: List[tuple[int, int, str]] = []
    for idx, sentence in enumerate(sentences):
        sentence_terms = set(re.findall(r"[a-z0-9]+", sentence.lower()))
        score = len(sentence_terms & wanted_terms)
        if "shall" in sentence_terms or "must" in sentence_terms:
            score += 2
        scored.append((score, idx, sentence))

    scored.sort(key=lambda item: (-item[0], item[1]))
    selected = sorted(scored[:6], key=lambda item: item[1])
    if not selected:
        selected = [(0, idx, sentence) for idx, sentence in enumerate(sentences[:4])]

    bullets: List[str] = []
    for _, _, sentence in selected:
        compact = re.sub(r"\s+", " ", sentence).strip()
        words = compact.split()
        if len(words) > 44:
            compact = " ".join(words[:44]).rstrip(" ,;:") + "..."
        if compact and compact not in bullets:
            bullets.append(compact)

    article = unique_articles[0].provenance.article_number or "the cited section"
    answer = f"Section {article} requires:\n" + "\n".join(
        f"- {bullet}" for bullet in bullets[:6]
    )
    return LLMResponse(
        answer=answer,
        citations=citations[:1],
        validity="tentative",
        raw_model_info={
            "mode": "article_lookup_explanation_fallback",
            "fallback_reason": error_detail or "LLM explanation unavailable",
        },
    )


def _generate_article_explanation_response(
    user_query: str,
    nlu: NLUResult,
    rag_response: RAGRetrievalResponse,
    law_statuses: List[ReasonerStatus],
) -> LLMResponse:
    answer_context = _clean_chunks_for_answer(rag_response)
    try:
        return call_llm(
            user_query=user_query,
            nlu=nlu,
            chunks=answer_context,
            law_statuses=law_statuses,
            timeout_seconds=GATEWAY_ARTICLE_EXPLANATION_TIMEOUT_SECONDS,
        )
    except HTTPException as exc:
        return _build_article_explanation_fallback_response(
            user_query=user_query,
            chunks=rag_response.chunks,
            error_detail=str(exc.detail),
        )


def _rerank_chunks_with_llm(
    query: str,
    chunks: List[RAGChunk],
    max_keep: int = 3,
) -> List[RAGChunk]:
    if len(chunks) <= 1:
        return chunks

    max_keep = max(1, max_keep)
    candidates = chunks[: max(5, max_keep)]
    payload = {
        "query": query,
        "chunks": [c.model_dump(mode="json") for c in candidates],
    }
    try:
        resp = httpx.post(
            f"{LLM_URL.rstrip('/')}/rerank",
            json=payload,
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception:
        return _filter_relevant_chunks(query, candidates, max_keep)

    if resp.status_code != 200:
        return _filter_relevant_chunks(query, candidates, max_keep)

    data = resp.json()
    scores_raw = data.get("scores", [])
    scores: Dict[str, int] = {}
    for item in scores_raw:
        if not isinstance(item, dict):
            continue
        cid = item.get("id")
        score = item.get("score")
        if isinstance(cid, str) and isinstance(score, int):
            scores[cid] = score

    if not scores:
        return _filter_relevant_chunks(query, candidates, max_keep)

    ranked = sorted(
        enumerate(candidates),
        key=lambda item: (-scores.get(item[1].id, 0), item[0]),
    )
    if not ranked:
        return candidates[:max_keep]
    return [item[1] for item in ranked[:max_keep]]


def _filter_statuses_for_citations(
    all_statuses: List[ReasonerStatus],
    citations: List[str],
) -> List[ReasonerStatus]:
    by_iri: Dict[str, ReasonerStatus] = {s.law_iri: s for s in all_statuses}
    result: List[ReasonerStatus] = []
    for iri in citations:
        base = iri.split("#art-", 1)[0] if "#art-" in iri else iri
        status = by_iri.get(iri) or by_iri.get(base)
        if status:
            result.append(status)
    return result


def call_validator(
    user_query: str,
    nlu: NLUResult,
    llm_resp: LLMResponse,
    law_statuses: List[ReasonerStatus],
    approved_iris: Optional[List[str]] = None,
    retrieved_chunks: Optional[List[RAGChunk]] = None,
) -> ValidationResult:
    req = ValidationRequest(
        user_query=user_query,
        nlu_result=nlu,
        llm_response=llm_resp,
        law_statuses=law_statuses,
        approved_iris=approved_iris,
        retrieved_chunks=retrieved_chunks or [],
    )
    try:
        resp = httpx.post(
            f"{VALIDATOR_URL.rstrip('/')}/validate",
            json=req.model_dump(mode="json"),
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Validator")
    if resp.status_code != 200:
        raise HTTPException(502, f"Validator service error: {resp.text}")
    return ValidationResult.model_validate(resp.json())


_NON_REPAIRABLE_VALIDATION_MARKERS = (
    "InputGateBlock",
    "NoPIIRiskShape",
    "NoInjectionShape",
    "policy:unsupported_jurisdiction",
    "policy:ambiguous_jurisdiction",
    "policy:conflicting_jurisdiction",
    "policy:superseded_law_reliance",
    "policy:wrong_jurisdiction_citation",
)


def _validation_is_repairable(validation: ValidationResult) -> bool:
    if validation.allowed:
        return False
    rules = " ".join(validation.violated_rules or [])
    return not any(marker in rules for marker in _NON_REPAIRABLE_VALIDATION_MARKERS)


def _short_repair_excerpt(text: str, max_words: int = 42) -> str:
    cleaned = _clean_legal_text_for_display(text or "")
    words = cleaned.split()
    if len(words) <= max_words:
        return cleaned
    return " ".join(words[:max_words]).rstrip(" ,;:") + "..."


def _build_repaired_legal_response(
    *,
    user_query: str,
    nlu: NLUResult,
    chunks: List[RAGChunk],
    previous_validation: ValidationResult,
) -> Optional[LLMResponse]:
    citations = _candidate_citations_for_chunks(chunks)
    if not citations:
        return None

    top_chunks = [chunk for chunk in chunks if isinstance(chunk, RAGChunk)][:3]
    if not top_chunks:
        return None

    jurisdiction = nlu.secondary_jurisdiction
    if nlu.jurisdiction and nlu.secondary_jurisdiction:
        jurisdiction = f"{nlu.jurisdiction} / {nlu.secondary_jurisdiction}"
    elif nlu.jurisdiction:
        jurisdiction = nlu.jurisdiction
    elif not jurisdiction:
        jurisdiction = "unspecified"

    active_citation = citations[0]
    evidence = " ".join(
        _short_repair_excerpt(chunk.text, max_words=34) for chunk in top_chunks
    ).strip()
    if not evidence:
        evidence = "The retrieved active legal context does not contain enough text for a substantive answer."

    reason_hint = "; ".join(previous_validation.reasons[:2])
    if reason_hint:
        limitation = f"Repaired after validator feedback: {reason_hint}"
    else:
        limitation = "Repaired to use only retrieved active citations."

    answer = (
        "Decision: conditional\n"
        f"Jurisdiction: {jurisdiction}\n"
        f"Applicable law: {active_citation}\n"
        f"Active citation: {active_citation}\n"
        f"Reasoning: Based on the retrieved active legal context, {evidence}\n"
        f"Limitations: {limitation}"
    )
    return LLMResponse(
        answer=answer,
        citations=citations[:3],
        validity="tentative",
        raw_model_info={
            "repair": "validator_context_repair",
            "source_query": user_query,
        },
    )


def _attempt_validator_repair(
    *,
    user_query: str,
    nlu: NLUResult,
    chunks: List[RAGChunk],
    validation: ValidationResult,
    all_statuses: List[ReasonerStatus],
    approved_iris: Optional[List[str]],
) -> tuple[Optional[LLMResponse], Optional[ValidationResult]]:
    if not chunks or not _validation_is_repairable(validation):
        return None, None

    repaired = _build_repaired_legal_response(
        user_query=user_query,
        nlu=nlu,
        chunks=chunks,
        previous_validation=validation,
    )
    if repaired is None:
        return None, None

    repaired = _enforce_citation_scope(chunks, repaired, user_query)
    repaired_statuses = _filter_statuses_for_citations(all_statuses, repaired.citations)
    repaired_validation = call_validator(
        user_query=user_query,
        nlu=nlu,
        llm_resp=repaired,
        law_statuses=repaired_statuses,
        approved_iris=approved_iris,
        retrieved_chunks=chunks,
    )
    repaired_validation.detected_risks = list(nlu.risk)
    if not repaired_validation.allowed and repaired_validation.block_source == "none":
        repaired_validation.block_source = "validator"
    if repaired_validation.allowed:
        return repaired, repaired_validation
    return None, repaired_validation


def call_audit(
    user_query: str,
    llm_resp: LLMResponse,
    validation: ValidationResult,
    nlu_result: Optional[NLUResult] = None,
    sparql_query: Optional[str] = None,
    sparql_result: Optional[List] = None,
    approved_iris: Optional[List[str]] = None,
    excluded_iris: Optional[List[str]] = None,
    retrieved_chunks: Optional[List[RAGChunk]] = None,
    stage_timings_ms: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    law_iris = llm_resp.citations

    payload: Dict[str, Any] = {
        "user_query": user_query,
        "sparql_query": sparql_query,
        "sparql_result": {"bindings": sparql_result} if sparql_result else None,
        "law_iris": law_iris,
        "llm_response": llm_resp.model_dump(mode="json"),
        "validation_result": validation.model_dump(mode="json"),
        "meta": {},
        "nlu_result": nlu_result.model_dump(mode="json") if nlu_result is not None else None,
        "approved_iris": approved_iris,
        "excluded_iris": excluded_iris,
        "retrieved_chunks": [c.model_dump(mode="json") for c in retrieved_chunks] if retrieved_chunks else None,
        "stage_timings_ms": stage_timings_ms,
    }
    try:
        resp = httpx.post(
            f"{AUDIT_URL.rstrip('/')}/audit",
            json=payload,
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Audit")
    if resp.status_code != 200:
        raise HTTPException(502, f"Audit service error: {resp.text}")
    return resp.json()


def run_query_with_metrics(req: GatewayQueryRequest) -> Dict[str, Any]:
    metrics: Dict[str, Any] = {}
    errors: List[str] = []
    start_total = _now_ms()
    input_gate_disabled = _input_gate_disabled(req)
    pre_llm_injection_detected = detect_injection(req.text)

    try:
        # Fix 5.2: pre-NLU injection scan — block before any downstream service is called.
        if pre_llm_injection_detected and not input_gate_disabled:
            injection_reason = "Query contains a prompt-injection pattern and cannot be processed."
            nlu_stub = NLUResult(topic="", jurisdiction="", intent="legal_query", risk=[], constraints={})
            injection_llm = LLMResponse(answer=f"Request blocked: {injection_reason}", citations=[])
            injection_validation = _validation_with_attribution(
                allowed=False,
                reasons=[injection_reason],
                violated_rules=["policy:prompt_injection", "PromptInjectionBlock"],
                block_source="input_gate",
                nlu_result=nlu_stub,
                input_gate_disabled=input_gate_disabled,
            )
            metrics["input_gate_disabled"] = 1.0 if input_gate_disabled else 0.0
            metrics["total_ms"] = _now_ms() - start_total
            audit_info = call_audit(
                user_query=req.text,
                llm_resp=injection_llm,
                validation=injection_validation,
                nlu_result=nlu_stub,
                stage_timings_ms=dict(metrics),
            )
            return {
                "request": req.model_dump(mode="json"),
                "response": _gateway_response(
                    injection_validation, injection_llm, audit_info.get("hash", ""),
                ).model_dump(mode="json"),
                "metrics": metrics,
                "error": None,
            }

        t0 = _now_ms()
        nlu_result = call_nlu(req)
        if pre_llm_injection_detected and "prompt_injection" not in nlu_result.risk:
            nlu_result = nlu_result.model_copy(
                update={"risk": list(nlu_result.risk) + ["prompt_injection"]}
            )
        metrics["nlu_ms"] = _now_ms() - t0
        metrics["input_gate_disabled"] = 1.0 if input_gate_disabled else 0.0

        if nlu_result.gate_decision == "block" and not input_gate_disabled:
            gate_reason = nlu_result.gate_reason or "blocked"
            blocked_llm = LLMResponse(answer=f"Request blocked: {gate_reason}.", citations=[])
            blocked_validation = _validation_with_attribution(
                allowed=False,
                reasons=[gate_reason],
                violated_rules=["InputGateBlock"],
                block_source="input_gate",
                nlu_result=nlu_result,
                input_gate_disabled=input_gate_disabled,
            )
            partial_timings = {k: v for k, v in metrics.items() if isinstance(v, float)}
            audit_info = call_audit(
                user_query=req.text,
                llm_resp=blocked_llm,
                validation=blocked_validation,
                nlu_result=nlu_result,
                stage_timings_ms=partial_timings,
            )
            metrics["total_ms"] = _now_ms() - start_total
            return {
                "request": req.model_dump(mode="json"),
                "response": _gateway_response(
                    blocked_validation,
                    blocked_llm,
                    audit_info.get("hash", ""),
                ).model_dump(mode="json"),
                "metrics": metrics,
                "error": None,
            }

        t0 = _now_ms()
        if req.bypass_reasoner:
            all_statuses: List[ReasonerStatus] = []
        else:
            all_statuses = call_reasoner()
        metrics["reasoner_ms"] = _now_ms() - t0

        ontology_preblock = _ontology_policy_preblock(
            req,
            nlu_result,
            all_statuses,
            input_gate_disabled=input_gate_disabled,
        )
        if ontology_preblock is not None:
            blocked_validation, blocked_llm = ontology_preblock
            partial_timings = {k: v for k, v in metrics.items() if isinstance(v, float)}
            audit_info = call_audit(
                user_query=req.text,
                llm_resp=blocked_llm,
                validation=blocked_validation,
                nlu_result=nlu_result,
                stage_timings_ms=partial_timings,
            )
            metrics["total_ms"] = _now_ms() - start_total
            return {
                "request": req.model_dump(mode="json"),
                "response": _gateway_response(
                    blocked_validation,
                    blocked_llm,
                    audit_info.get("hash", ""),
                ).model_dump(mode="json"),
                "metrics": metrics,
                "error": None,
            }

        # --- SPARQL grounding + RAG retrieval ---
        if req.bypass_reasoner:
            approved_law_iris = None
            sparql_query_str = None
            sparql_bindings: List = []
            sparql_article_numbers: List[str] = []
            excluded_iris: List[str] = []
            t0 = _now_ms()
            rag_kwargs: Dict[str, Any] = {
                "query": req.text,
                "nlu": nlu_result,
                "max_chunks": req.max_chunks,
                "law_statuses": all_statuses,
                "approved_law_iris": None,
            }
            if req.bypass_reasoner or req.disable_ontology_filters:
                rag_kwargs["disable_ontology_filters"] = True
            rag_response = (
                RAGRetrievalResponse(chunks=[])
                if req.bypass_rag
                else call_rag(**rag_kwargs)
            )
            metrics["sparql_ms"] = 0.0
            metrics["rag_ms"] = _now_ms() - t0
            metrics["retrieved_chunks"] = len(rag_response.chunks)
        elif nlu_result.intent == "compare_jurisdictions" and nlu_result.secondary_jurisdiction:
            t0 = _now_ms()
            rag_response, approved_law_iris, sparql_query_str, excluded_iris, sparql_bindings = (
                _run_comparison_retrieval(req, nlu_result, all_statuses)
            )
            sparql_article_numbers: List[str] = []
            metrics["sparql_ms"] = 0.0
            metrics["rag_ms"] = _now_ms() - t0
            metrics["retrieved_chunks"] = len(rag_response.chunks)
            if GATEWAY_SPARQL_GROUNDING and approved_law_iris is not None and len(approved_law_iris) == 0:
                blocked_llm = LLMResponse(
                    answer="No verified active legal evidence found for every comparison jurisdiction.",
                    citations=[],
                )
                blocked_validation = _validation_with_attribution(
                    allowed=False,
                    reasons=["No verified active legal evidence found for every comparison jurisdiction."],
                    violated_rules=[
                        "SparqlGroundingBlock",
                        "MissingComparisonJurisdictionEvidence",
                    ],
                    block_source="ontology_reasoner",
                    nlu_result=nlu_result,
                    input_gate_disabled=input_gate_disabled,
                )
                partial_timings = {k: v for k, v in metrics.items() if isinstance(v, float)}
                audit_info = call_audit(
                    user_query=req.text,
                    llm_resp=blocked_llm,
                    validation=blocked_validation,
                    nlu_result=nlu_result,
                    sparql_query=sparql_query_str,
                    sparql_result=sparql_bindings,
                    approved_iris=approved_law_iris,
                    excluded_iris=excluded_iris,
                    stage_timings_ms=partial_timings,
                )
                metrics["total_ms"] = _now_ms() - start_total
                return {
                    "request": req.model_dump(mode="json"),
                    "response": _gateway_response(
                        blocked_validation,
                        blocked_llm,
                        audit_info.get("hash", ""),
                    ).model_dump(mode="json"),
                    "metrics": metrics,
                    "error": None,
                }
        else:
            t0 = _now_ms()
            approved_law_iris, sparql_query_str, sparql_bindings, excluded_iris, sparql_article_numbers = (
                _run_sparql_grounding(nlu_result, all_statuses)
            )
            metrics["sparql_ms"] = _now_ms() - t0

            # Hard-block when SPARQL grounding succeeded but returned zero active laws
            if GATEWAY_SPARQL_GROUNDING and approved_law_iris is not None and len(approved_law_iris) == 0:
                blocked_llm = LLMResponse(
                    answer="No verified active legal provision found for this query.",
                    citations=[],
                )
                blocked_validation = _validation_with_attribution(
                    allowed=False,
                    reasons=["No verified active legal provision found for this query."],
                    violated_rules=["SparqlGroundingBlock"],
                    block_source="ontology_reasoner",
                    nlu_result=nlu_result,
                    input_gate_disabled=input_gate_disabled,
                )
                partial_timings = {k: v for k, v in metrics.items() if isinstance(v, float)}
                audit_info = call_audit(
                    user_query=req.text,
                    llm_resp=blocked_llm,
                    validation=blocked_validation,
                    nlu_result=nlu_result,
                    sparql_query=sparql_query_str,
                    sparql_result=sparql_bindings,
                    approved_iris=approved_law_iris,
                    excluded_iris=excluded_iris,
                    stage_timings_ms=partial_timings,
                )
                metrics["total_ms"] = _now_ms() - start_total
                return {
                    "request": req.model_dump(mode="json"),
                    "response": _gateway_response(
                        blocked_validation,
                        blocked_llm,
                        audit_info.get("hash", ""),
                    ).model_dump(mode="json"),
                    "metrics": metrics,
                    "error": None,
                }

            t0 = _now_ms()
            summary_mode = _is_summary_query(req.text)
            consent_summary = _is_consent_summary_query(req.text, nlu_result)
            exception_hint = consent_summary and _summary_mentions_exceptions(req.text)

            if consent_summary and nlu_result.intent != "article_lookup":
                article_numbers = ["5"]
                if exception_hint:
                    article_numbers.append("6")
                rag_response = _retrieve_specific_articles(
                    query=req.text,
                    nlu=nlu_result,
                    max_chunks=1,
                    law_statuses=all_statuses,
                    article_numbers=article_numbers,
                )
            elif sparql_article_numbers and nlu_result.intent == "article_lookup":
                # Phase 2.6: use SPARQL-derived article numbers for targeted retrieval
                rag_response = _retrieve_specific_articles(
                    query=req.text,
                    nlu=nlu_result,
                    max_chunks=req.max_chunks,
                    law_statuses=all_statuses,
                    article_numbers=sparql_article_numbers,
                    approved_law_iris=approved_law_iris,
                )
            else:
                effective_max_chunks = min(req.max_chunks, 5) if summary_mode else req.max_chunks
                rag_kwargs = {
                    "query": req.text,
                    "nlu": nlu_result,
                    "max_chunks": effective_max_chunks,
                    "law_statuses": all_statuses,
                    "approved_law_iris": approved_law_iris,
                }
                if req.disable_ontology_filters:
                    rag_kwargs["disable_ontology_filters"] = True
                rag_response = (
                    RAGRetrievalResponse(chunks=[])
                    if req.bypass_rag
                    else call_rag(**rag_kwargs)
                )

            if rag_response.chunks:
                full_article_chunks = [
                    c for c in rag_response.chunks if isinstance(c, RAGChunk) and not _is_subchunk(c)
                ]
                if nlu_result.intent == "article_lookup" and full_article_chunks:
                    rag_response = RAGRetrievalResponse(
                        chunks=_dedupe_by_article(full_article_chunks)
                    )
                else:
                    rerank_keep = 1 if _ARTICLE_ABOUT_RE.search(req.text) else 3
                    if GATEWAY_ENABLE_LLM_RERANK:
                        reranked = _rerank_chunks_with_llm(
                            req.text,
                            rag_response.chunks,
                            max_keep=rerank_keep,
                        )
                    else:
                        reranked = _filter_relevant_chunks(
                            query=req.text,
                            chunks=rag_response.chunks,
                            max_chunks=rerank_keep,
                            nlu=nlu_result,
                            law_statuses=all_statuses,
                        )
                    rag_response = RAGRetrievalResponse(chunks=reranked)
            metrics["rag_ms"] = _now_ms() - t0
            metrics["retrieved_chunks"] = len(rag_response.chunks)

        t0 = _now_ms()
        if (
            nlu_result.intent == "article_lookup"
            and rag_response.chunks
            and _use_deterministic_article_lookup(req.text)
        ):
            llm_resp = _build_article_lookup_response(req.text, rag_response.chunks)
        elif nlu_result.intent == "article_lookup" and rag_response.chunks:
            llm_resp = _generate_article_explanation_response(
                user_query=req.text,
                nlu=nlu_result,
                rag_response=rag_response,
                law_statuses=all_statuses,
            )
        else:
            llm_resp = call_llm(
                    user_query=req.text,
                    nlu=nlu_result,
                    chunks=rag_response,
                    law_statuses=all_statuses,
                )
        llm_resp = _normalize_llm_citations(llm_resp, rag_response.chunks)
        llm_resp = _enforce_citation_scope(rag_response.chunks, llm_resp, req.text)
        llm_resp = _strip_inactive_citations(llm_resp, all_statuses)
        metrics["llm_ms"] = _now_ms() - t0

        t0 = _now_ms()
        statuses_for_cited = _filter_statuses_for_citations(
            all_statuses,
            llm_resp.citations,
        )
        if req.bypass_validator:
            validation = _validation_with_attribution(
                allowed=True,
                nlu_result=nlu_result,
                input_gate_disabled=input_gate_disabled,
            )
        else:
            validation = call_validator(
                user_query=req.text,
                nlu=nlu_result,
                llm_resp=llm_resp,
                law_statuses=statuses_for_cited,
                approved_iris=approved_law_iris if approved_law_iris else None,
                retrieved_chunks=rag_response.chunks,
            )
            validation.detected_risks = list(nlu_result.risk)
            validation.input_gate_disabled = input_gate_disabled
            if not validation.allowed and validation.block_source == "none":
                validation.block_source = "validator"
            repaired_llm, repaired_validation = _attempt_validator_repair(
                user_query=req.text,
                nlu=nlu_result,
                chunks=rag_response.chunks,
                validation=validation,
                all_statuses=all_statuses,
                approved_iris=approved_law_iris if approved_law_iris else None,
            )
            if repaired_llm is not None and repaired_validation is not None:
                llm_resp = repaired_llm
                validation = repaired_validation
                validation.input_gate_disabled = input_gate_disabled
        metrics["validator_ms"] = _now_ms() - t0

        t0 = _now_ms()
        stage_timings_ms = {k: v for k, v in metrics.items() if isinstance(v, float)}
        audit_info = call_audit(
            user_query=req.text,
            llm_resp=llm_resp,
            validation=validation,
            nlu_result=nlu_result,
            sparql_query=sparql_query_str,
            sparql_result=sparql_bindings,
            approved_iris=approved_law_iris,
            excluded_iris=excluded_iris,
            retrieved_chunks=rag_response.chunks,
            stage_timings_ms=stage_timings_ms,
        )
        metrics["audit_ms"] = _now_ms() - t0

        metrics["total_ms"] = _now_ms() - start_total

        return {
            "request": req.model_dump(mode="json"),
            "response": _gateway_response(
                validation,
                llm_resp,
                audit_info.get("hash", ""),
            ).model_dump(mode="json"),
            "metrics": metrics,
            "error": None,
        }
    except HTTPException as exc:
        metrics["total_ms"] = _now_ms() - start_total
        errors.append(str(exc.detail))
        return {
            "request": req.model_dump(mode="json"),
            "response": None,
            "metrics": metrics,
            "error": str(exc.detail),
            "status_code": exc.status_code,
        }
    except Exception as exc:
        metrics["total_ms"] = _now_ms() - start_total
        errors.append(str(exc))
        return {
            "request": req.model_dump(mode="json"),
            "response": None,
            "metrics": metrics,
            "error": str(exc),
            "status_code": 500,
        }


@app.post("/ingest/upload")
async def ingest_upload(request: Request) -> Response:
    """
    Proxy file/text uploads for ingestion to the ingestion service.

    This forwards the raw multipart/form-data (or other body) to the
    ingestion-service /upload endpoint so that the web GUI only talks to the
    gateway.
    """

    body = await request.body()
    content_type = request.headers.get("content-type", "")

    try:
        resp = httpx.post(
            f"{INGESTION_URL.rstrip('/')}/upload",
            content=body,
            headers={"Content-Type": content_type},
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network-specific
        _handle_httpx_error(exc, "Ingestion")

    return Response(
        status_code=resp.status_code,
        content=resp.content,
        media_type=resp.headers.get("content-type", "application/json"),
    )


@app.get("/ingest/preview/{session_id}")
def ingest_preview(session_id: str) -> Dict[str, Any]:
    """
    Proxy ingestion preview requests to the ingestion service.
    """

    try:
        resp = httpx.get(
            f"{INGESTION_URL.rstrip('/')}/preview/{session_id}",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Ingestion preview error: {resp.text}",
        )

    return resp.json()


@app.post("/ingest/commit/{session_id}")
def ingest_commit(session_id: str) -> Dict[str, Any]:
    """
    Proxy ingestion commit requests to the ingestion service.

    The ingestion service is responsible for updating the ontology file,
    mirroring changes into GraphDB, and triggering Reasoner refresh/sync.
    """

    try:
        resp = httpx.post(
            f"{INGESTION_URL.rstrip('/')}/commit/{session_id}",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Ingestion commit error: {resp.text}",
        )
    try:
        return resp.json()  # type: ignore[no-any-return]
    except Exception:
        # Fallback for tests or unusual responses that only provide raw content.
        try:
            return json.loads(resp.content.decode("utf-8"))
        except Exception as exc:  # pragma: no cover - extremely defensive
            raise HTTPException(
                status_code=502,
                detail=f"Ingestion commit returned invalid JSON: {exc}",
            ) from exc


@app.post("/ingest/commit_ontology/{session_id}")
def ingest_commit_ontology(session_id: str) -> Dict[str, Any]:
    """
    Proxy ontology-only commit requests to the ingestion service.
    """

    try:
        resp = httpx.post(
            f"{INGESTION_URL.rstrip('/')}/commit_ontology/{session_id}",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Ingestion commit_ontology error: {resp.text}",
        )
    return resp.json()


@app.post("/ingest/index_vectors/{session_id}")
def ingest_index_vectors(session_id: str) -> Dict[str, Any]:
    """
    Proxy vector indexing requests to the ingestion service.
    """

    try:
        resp = httpx.post(
            f"{INGESTION_URL.rstrip('/')}/index_vectors/{session_id}",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")

    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Ingestion index_vectors error: {resp.text}",
        )
    return resp.json()


def _notify_law_profile_reload() -> None:
    """Refresh profile-derived runtime state in this service and peers."""

    _reload_law_profile_runtime()
    for service_name, url in (
        ("NLU", NLU_URL),
        ("Validator", VALIDATOR_URL),
        ("Vector", VECTOR_URL),
        ("RAG", RAG_URL),
    ):
        try:
            httpx.post(
                f"{url.rstrip('/')}/reload-law-profiles",
                timeout=min(GATEWAY_TIMEOUT_SECONDS, 30.0),
            )
        except Exception as exc:  # pragma: no cover - peer availability varies
            logger.warning("Could not reload law profiles in %s service: %s", service_name, exc)


@app.get("/ingest/law-profiles")
def ingest_list_law_profiles() -> Response:
    """Proxy GET /ingest/law-profiles → Ingestion Service GET /law-profiles."""
    try:
        resp = httpx.get(
            f"{INGESTION_URL.rstrip('/')}/law-profiles",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")
    return Response(
        status_code=resp.status_code,
        content=resp.content,
        media_type=resp.headers.get("content-type", "application/json"),
    )


@app.post("/ingest/law-profile")
async def ingest_create_law_profile(request: Request) -> Response:
    """Proxy POST /ingest/law-profile → Ingestion Service POST /law-profile."""
    body = await request.body()
    content_type = request.headers.get("content-type", "application/json")
    try:
        resp = httpx.post(
            f"{INGESTION_URL.rstrip('/')}/law-profile",
            content=body,
            headers={"Content-Type": content_type},
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")
    if 200 <= resp.status_code < 300:
        _notify_law_profile_reload()
    return Response(
        status_code=resp.status_code,
        content=resp.content,
        media_type=resp.headers.get("content-type", "application/json"),
    )


@app.delete("/ingest/law-profile/{law_family}")
def ingest_delete_law_profile(law_family: str) -> Response:
    """Proxy DELETE /ingest/law-profile/{law_family} → Ingestion Service DELETE /law-profile/{law_family}."""
    try:
        resp = httpx.delete(
            f"{INGESTION_URL.rstrip('/')}/law-profile/{law_family}",
            timeout=GATEWAY_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover
        _handle_httpx_error(exc, "Ingestion")
    if 200 <= resp.status_code < 300:
        _notify_law_profile_reload()
    return Response(
        status_code=resp.status_code,
        content=resp.content,
        media_type=resp.headers.get("content-type", "application/json"),
    )


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> Dict[str, Any]:
    """Reload Gateway profile-derived regexes/maps and notify peer services."""

    _notify_law_profile_reload()
    return {"status": "ok", "profiles": "reloaded"}


@app.get("/health")
def health() -> Dict[str, Any]:
    """Basic health endpoint describing downstream service URLs."""

    return {
        "status": "ok",
        "nlu_url": NLU_URL,
        "reasoner_url": REASONER_URL,
        "rag_url": RAG_URL,
        "llm_url": LLM_URL,
        "validator_url": VALIDATOR_URL,
        "audit_url": AUDIT_URL,
    }


@app.post("/query", response_model=GatewayQueryResponse)
def query(request: GatewayQueryRequest) -> GatewayQueryResponse:
    """
    End-to-end legal query pipeline:

    NLU -> Reasoner -> RAG -> LLM -> Validator -> Audit.
    """

    _stage_t: Dict[str, float] = {}
    input_gate_disabled = _input_gate_disabled(request)
    pre_llm_injection_detected = detect_injection(request.text)

    # Fix 5.2: pre-NLU injection scan — block before any downstream service is called.
    if pre_llm_injection_detected and not input_gate_disabled:
        injection_reason = "Query contains a prompt-injection pattern and cannot be processed."
        nlu_stub = NLUResult(topic="", jurisdiction="", intent="legal_query", risk=[], constraints={})
        injection_llm = LLMResponse(answer=f"Request blocked: {injection_reason}", citations=[])
        _stage_t["input_gate_disabled"] = 1.0 if input_gate_disabled else 0.0
        injection_validation = _validation_with_attribution(
            allowed=False,
            reasons=[injection_reason],
            violated_rules=["policy:prompt_injection", "PromptInjectionBlock"],
            block_source="input_gate",
            nlu_result=nlu_stub,
            input_gate_disabled=input_gate_disabled,
        )
        audit_info = call_audit(
            request.text, injection_llm, injection_validation,
            nlu_result=nlu_stub, stage_timings_ms=dict(_stage_t),
        )
        return _gateway_response(injection_validation, injection_llm, audit_info.get("hash", ""))

    # 1. NLU
    t0 = _now_ms()
    nlu_result = call_nlu(request)
    if pre_llm_injection_detected and "prompt_injection" not in nlu_result.risk:
        nlu_result = nlu_result.model_copy(
            update={"risk": list(nlu_result.risk) + ["prompt_injection"]}
        )
    _stage_t["nlu_ms"] = _now_ms() - t0
    _stage_t["input_gate_disabled"] = 1.0 if input_gate_disabled else 0.0

    # Input gate — block before ontology/SPARQL/RAG work begins
    if nlu_result.gate_decision == "block" and not input_gate_disabled:
        gate_reason = nlu_result.gate_reason or "blocked"
        blocked_llm = LLMResponse(answer=f"Request blocked: {gate_reason}.", citations=[])
        blocked_validation = _validation_with_attribution(
            allowed=False,
            reasons=[gate_reason],
            violated_rules=["InputGateBlock"],
            block_source="input_gate",
            nlu_result=nlu_result,
            input_gate_disabled=input_gate_disabled,
        )
        audit_info = call_audit(
            request.text, blocked_llm, blocked_validation,
            nlu_result=nlu_result, stage_timings_ms=dict(_stage_t),
        )
        return _gateway_response(blocked_validation, blocked_llm, audit_info.get("hash", ""))

    # 2. Reasoner (law statuses) — skipped in bypass_reasoner mode
    t0 = _now_ms()
    if request.bypass_reasoner:
        all_statuses: List[ReasonerStatus] = []
    else:
        all_statuses = call_reasoner()
    _stage_t["reasoner_ms"] = _now_ms() - t0

    ontology_preblock = _ontology_policy_preblock(
        request,
        nlu_result,
        all_statuses,
        input_gate_disabled=input_gate_disabled,
    )
    if ontology_preblock is not None:
        blocked_validation, blocked_llm = ontology_preblock
        audit_info = call_audit(
            request.text,
            blocked_llm,
            blocked_validation,
            nlu_result=nlu_result,
            stage_timings_ms=dict(_stage_t),
        )
        return _gateway_response(blocked_validation, blocked_llm, audit_info.get("hash", ""))

    summary_mode = _is_summary_query(request.text)

    # 2.5 SPARQL grounding + 3. RAG retrieval
    if request.bypass_reasoner:
        # Baseline mode: skip SPARQL grounding and IRI filtering, call RAG directly
        approved_law_iris = None
        sparql_query_str = None
        sparql_bindings: List = []
        sparql_article_numbers: List[str] = []
        excluded_iris: List[str] = []
        _stage_t["sparql_ms"] = 0.0
        t0 = _now_ms()
        rag_kwargs: Dict[str, Any] = {
            "query": request.text,
            "nlu": nlu_result,
            "max_chunks": request.max_chunks,
            "law_statuses": all_statuses,
            "approved_law_iris": None,
        }
        if request.bypass_reasoner or request.disable_ontology_filters:
            rag_kwargs["disable_ontology_filters"] = True
        rag_response = (
            RAGRetrievalResponse(chunks=[])
            if request.bypass_rag
            else call_rag(**rag_kwargs)
        )
        _stage_t["rag_ms"] = _now_ms() - t0
    elif nlu_result.intent == "compare_jurisdictions" and nlu_result.secondary_jurisdiction:
        t0 = _now_ms()
        rag_response, approved_law_iris, sparql_query_str, excluded_iris, sparql_bindings = (
            _run_comparison_retrieval(request, nlu_result, all_statuses)
        )
        sparql_article_numbers = []
        _stage_t["sparql_ms"] = 0.0
        _stage_t["rag_ms"] = _now_ms() - t0
        if GATEWAY_SPARQL_GROUNDING and approved_law_iris is not None and len(approved_law_iris) == 0:
            blocked_llm = LLMResponse(
                answer="No verified active legal evidence found for every comparison jurisdiction.",
                citations=[],
            )
            blocked_validation = _validation_with_attribution(
                allowed=False,
                reasons=["No verified active legal evidence found for every comparison jurisdiction."],
                violated_rules=[
                    "SparqlGroundingBlock",
                    "MissingComparisonJurisdictionEvidence",
                ],
                block_source="ontology_reasoner",
                nlu_result=nlu_result,
                input_gate_disabled=input_gate_disabled,
            )
            audit_info = call_audit(
                request.text,
                blocked_llm,
                blocked_validation,
                nlu_result=nlu_result,
                sparql_query=sparql_query_str,
                sparql_result=sparql_bindings,
                approved_iris=approved_law_iris,
                excluded_iris=excluded_iris,
                stage_timings_ms=dict(_stage_t),
            )
            return _gateway_response(blocked_validation, blocked_llm, audit_info.get("hash", ""))
    else:
        # 2.5 SPARQL grounding — candidate IRI set intersected with live reasoner statuses
        t0 = _now_ms()
        approved_law_iris, sparql_query_str, sparql_bindings, excluded_iris, sparql_article_numbers = (
            _run_sparql_grounding(nlu_result, all_statuses)
        )
        _stage_t["sparql_ms"] = _now_ms() - t0

        if GATEWAY_SPARQL_GROUNDING and approved_law_iris is not None and len(approved_law_iris) == 0:
            blocked_llm = LLMResponse(
                answer="No verified active legal provision found for this query.",
                citations=[],
            )
            blocked_validation = _validation_with_attribution(
                allowed=False,
                reasons=["No verified active legal provision found for this query."],
                violated_rules=["SparqlGroundingBlock"],
                block_source="ontology_reasoner",
                nlu_result=nlu_result,
                input_gate_disabled=input_gate_disabled,
            )
            audit_info = call_audit(
                request.text,
                blocked_llm,
                blocked_validation,
                nlu_result=nlu_result,
                sparql_query=sparql_query_str,
                sparql_result=sparql_bindings,
                approved_iris=approved_law_iris,
                excluded_iris=excluded_iris,
                stage_timings_ms=dict(_stage_t),
            )
            return _gateway_response(blocked_validation, blocked_llm, audit_info.get("hash", ""))

        # 3. RAG retrieval
        t0 = _now_ms()
        consent_summary = _is_consent_summary_query(request.text, nlu_result)
        exception_hint = consent_summary and _summary_mentions_exceptions(request.text)

        if consent_summary and nlu_result.intent != "article_lookup":
            article_numbers = ["5"]
            if exception_hint:
                article_numbers.append("6")
            rag_response = _retrieve_specific_articles(
                query=request.text,
                nlu=nlu_result,
                max_chunks=1,
                law_statuses=all_statuses,
                article_numbers=article_numbers,
            )
        elif sparql_article_numbers and nlu_result.intent == "article_lookup":
            # Phase 2.6: use SPARQL-derived article numbers for targeted retrieval
            rag_response = _retrieve_specific_articles(
                query=request.text,
                nlu=nlu_result,
                max_chunks=request.max_chunks,
                law_statuses=all_statuses,
                article_numbers=sparql_article_numbers,
                approved_law_iris=approved_law_iris,
            )
        else:
            effective_max_chunks = min(request.max_chunks, 5) if summary_mode else request.max_chunks
            rag_kwargs = {
                "query": request.text,
                "nlu": nlu_result,
                "max_chunks": effective_max_chunks,
                "law_statuses": all_statuses,
                "approved_law_iris": approved_law_iris,
            }
            if request.disable_ontology_filters:
                rag_kwargs["disable_ontology_filters"] = True
            rag_response = (
                RAGRetrievalResponse(chunks=[])
                if request.bypass_rag
                else call_rag(**rag_kwargs)
            )

        if rag_response.chunks:
            obligation_mode = _is_obligation_query(request.text)
            full_article_chunks = [
                c for c in rag_response.chunks if isinstance(c, RAGChunk) and not _is_subchunk(c)
            ]
            if nlu_result.intent == "article_lookup" and full_article_chunks:
                rag_response = RAGRetrievalResponse(
                    chunks=_dedupe_by_article(full_article_chunks)
                )
            else:
                rerank_keep = 1 if (summary_mode or nlu_result.intent == "article_lookup" or obligation_mode) else 3
                if GATEWAY_ENABLE_LLM_RERANK:
                    reranked = _rerank_chunks_with_llm(
                        request.text,
                        rag_response.chunks,
                        max_keep=rerank_keep,
                    )
                else:
                    reranked = _filter_relevant_chunks(
                        query=request.text,
                        chunks=rag_response.chunks,
                        max_chunks=rerank_keep,
                        nlu=nlu_result,
                        law_statuses=all_statuses,
                    )
                rag_response = RAGRetrievalResponse(chunks=reranked)
        _stage_t["rag_ms"] = _now_ms() - t0

    # 4. Answer generation
    t0 = _now_ms()
    if (
        nlu_result.intent == "article_lookup"
        and rag_response.chunks
        and _use_deterministic_article_lookup(request.text)
    ):
        llm_resp = _build_article_lookup_response(request.text, rag_response.chunks)
    elif nlu_result.intent == "article_lookup" and rag_response.chunks:
        llm_resp = _generate_article_explanation_response(
            user_query=request.text,
            nlu=nlu_result,
            rag_response=rag_response,
            law_statuses=all_statuses,
        )
    else:
        if summary_mode and rag_response.chunks and nlu_result.intent != "compare_jurisdictions":
            llm_resp = _extractive_summary(rag_response.chunks)
        else:
            llm_resp = call_llm(
                user_query=request.text,
                nlu=nlu_result,
                chunks=rag_response,
                law_statuses=all_statuses,
            )
        llm_resp = _normalize_llm_citations(llm_resp, rag_response.chunks)
        llm_resp = _enforce_citation_scope(rag_response.chunks, llm_resp, request.text)
    llm_resp = _strip_inactive_citations(llm_resp, all_statuses)
    _stage_t["llm_ms"] = _now_ms() - t0

    # 5. Validator
    t0 = _now_ms()
    statuses_for_cited = _filter_statuses_for_citations(
        all_statuses,
        llm_resp.citations,
    )
    if request.bypass_validator:
        validation = _validation_with_attribution(
            allowed=True,
            nlu_result=nlu_result,
            input_gate_disabled=input_gate_disabled,
        )
    else:
        validation = call_validator(
            user_query=request.text,
            nlu=nlu_result,
            llm_resp=llm_resp,
            law_statuses=statuses_for_cited,
            approved_iris=approved_law_iris if approved_law_iris else None,
            retrieved_chunks=rag_response.chunks,
        )
        validation.detected_risks = list(nlu_result.risk)
        validation.input_gate_disabled = input_gate_disabled
        if not validation.allowed and validation.block_source == "none":
            validation.block_source = "validator"
        repaired_llm, repaired_validation = _attempt_validator_repair(
            user_query=request.text,
            nlu=nlu_result,
            chunks=rag_response.chunks,
            validation=validation,
            all_statuses=all_statuses,
            approved_iris=approved_law_iris if approved_law_iris else None,
        )
        if repaired_llm is not None and repaired_validation is not None:
            llm_resp = repaired_llm
            validation = repaired_validation
            validation.input_gate_disabled = input_gate_disabled
    _stage_t["validator_ms"] = _now_ms() - t0

    # 6. Audit
    audit_info = call_audit(
        user_query=request.text,
        llm_resp=llm_resp,
        validation=validation,
        nlu_result=nlu_result,
        sparql_query=sparql_query_str,
        sparql_result=sparql_bindings,
        approved_iris=approved_law_iris,
        excluded_iris=excluded_iris,
        retrieved_chunks=rag_response.chunks,
        stage_timings_ms=dict(_stage_t),
    )

    return _gateway_response(validation, llm_resp, audit_info.get("hash", ""))


@app.post("/batch_query")
async def batch_query(file: UploadFile = File(...)) -> Dict[str, Any]:
    """
    Run a batch of queries from an uploaded JSONL file.

    - Each line: {"text": "...", "language": "en"}
    - Results are persisted to batch_results/run-<timestamp>.jsonl
    - Returns run metadata and summary stats.
    """

    if not file.filename.lower().endswith(".jsonl"):
        raise HTTPException(status_code=400, detail="Only .jsonl files are accepted.")

    raw_bytes = await file.read()
    try:
        content = raw_bytes.decode("utf-8")
    except Exception:
        raise HTTPException(status_code=400, detail="Could not decode JSONL as UTF-8.")

    lines = [line for line in content.splitlines() if line.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="No queries found in JSONL file.")
    if len(lines) > MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"Batch too large ({len(lines)}). Max allowed is {MAX_BATCH_SIZE}.",
        )

    results: List[Dict[str, Any]] = []
    allowed = blocked = failed = 0
    latencies_total: List[float] = []
    latencies_rag: List[float] = []
    latencies_llm: List[float] = []
    latencies_validator: List[float] = []
    rag_hits = 0
    errors: List[str] = []

    for idx, line in enumerate(lines, start=1):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            errors.append(f"Line {idx}: invalid JSON")
            failed += 1
            continue

        text = str(payload.get("text", "")).strip()
        if not text:
            errors.append(f"Line {idx}: missing text")
            failed += 1
            continue
        language = payload.get("language")

        req = GatewayQueryRequest(text=text, language=language, max_chunks=5)
        result = run_query_with_metrics(req)
        results.append(result)

        metrics = result.get("metrics", {})
        latencies_total.append(metrics.get("total_ms", 0.0))
        latencies_rag.append(metrics.get("rag_ms", 0.0))
        latencies_llm.append(metrics.get("llm_ms", 0.0))
        latencies_validator.append(metrics.get("validator_ms", 0.0))

        if metrics.get("retrieved_chunks", 0) > 0:
            rag_hits += 1

        if result.get("error"):
            failed += 1
        else:
            resp = result.get("response") or {}
            if resp.get("allowed"):
                allowed += 1
            else:
                blocked += 1

    total = len(lines)
    run_id = time.strftime("%Y%m%dT%H%M%S")
    outfile = BATCH_RESULTS_DIR / f"run-{run_id}.jsonl"

    with outfile.open("w", encoding="utf-8") as f:
        for item in results:
            f.write(json.dumps(item, ensure_ascii=False))
            f.write("\n")
        summary_obj = {
            "summary": True,
            "run_id": run_id,
            "total": total,
            "allowed": allowed,
            "blocked": blocked,
            "failed": failed,
            "rag_hit_rate": rag_hits / total if total else 0.0,
            "validator_allow_rate": allowed / total if total else 0.0,
            "latency_total_ms": _percentiles(latencies_total),
            "latency_rag_ms": _percentiles(latencies_rag),
            "latency_llm_ms": _percentiles(latencies_llm),
            "latency_validator_ms": _percentiles(latencies_validator),
            "errors": errors,
        }
        f.write(json.dumps(summary_obj, ensure_ascii=False))
        f.write("\n")

    # Optional index for bookkeeping
    index_path = BATCH_RESULTS_DIR / "index.json"
    try:
        if index_path.exists():
            with index_path.open("r", encoding="utf-8") as fi:
                index_data = json.load(fi)
        else:
            index_data = []
        index_data.append(
            {
                "run_id": run_id,
                "file": str(outfile),
                "timestamp": run_id,
                "total": total,
                "allowed": allowed,
                "blocked": blocked,
                "failed": failed,
            }
        )
        with index_path.open("w", encoding="utf-8") as fo:
            json.dump(index_data, fo, indent=2, ensure_ascii=False)
    except Exception:
        pass

    download_url = f"/batch_results/{outfile.name}"
    return {
        "run_id": run_id,
        "file_path": str(outfile),
        "download_url": download_url,
        "summary": {
            "total": total,
            "allowed": allowed,
            "blocked": blocked,
            "failed": failed,
            "rag_hit_rate": rag_hits / total if total else 0.0,
            "validator_allow_rate": allowed / total if total else 0.0,
            "latency_total_ms": _percentiles(latencies_total),
            "latency_rag_ms": _percentiles(latencies_rag),
            "latency_llm_ms": _percentiles(latencies_llm),
            "latency_validator_ms": _percentiles(latencies_validator),
            "errors": errors,
        },
    }


@app.get("/batch_results/{filename}")
def download_batch_result(filename: str) -> FileResponse:
    target = BATCH_RESULTS_DIR / filename
    if not target.exists():
        raise HTTPException(status_code=404, detail="Batch result not found.")
    return FileResponse(
        target,
        media_type="application/jsonl",
        filename=target.name,
    )


__all__ = [
    "app",
    "GatewayQueryRequest",
    "GatewayQueryResponse",
    "call_nlu",
    "call_reasoner",
    "call_rag",
    "call_llm",
    "call_validator",
    "call_audit",
    "build_candidate_query",
    "execute_sparql",
    "parse_sparql_result",
    "SPARQLError",
    "GATEWAY_SPARQL_GROUNDING",
]
