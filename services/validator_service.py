from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import List, Tuple

from fastapi import FastAPI
from pyshacl import validate
from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import SH

from services.common import (
    NLUResult,
    ReasonerStatus,
    ValidationRequest,
    ValidationResult,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SHAPES_PATH = PROJECT_ROOT / "shapes" / "validator_shapes.ttl"

EX = Namespace("http://example.org/legalauditor#")

_SUMMARY_CUE_RE = re.compile(
    r"\b(summarize|summary|briefly|short\s+summary|in\s+\d+\s*(?:-|to)\s*\d+\s*sentences?)\b",
    re.IGNORECASE,
)
_SUMMARY_EXCEPTION_RE = re.compile(
    r"\b(exception|exceptions|without\s+consent|no\s+consent|unless|except)\b",
    re.IGNORECASE,
)
_CONSENT_QUERY_RE = re.compile(r"\bconsent\b", re.IGNORECASE)
_PROCESSING_QUERY_RE = re.compile(r"\bprocess(?:ing)?\b", re.IGNORECASE)
_PDPL_QUERY_RE = re.compile(
    r"\b(pdpl|personal\s+data\s+protection|ksa|saudi)\b",
    re.IGNORECASE,
)
_CONSENT_OFF_TOPIC_TERMS = [
    "retention",
    "destroy",
    "destruction",
    "transfer",
    "disclosure",
    "disclose",
    "breach",
    "health data",
    "credit data",
    "marketing",
    "records",
    "audit",
    "cross-border",
    "outside the kingdom",
]


def _build_data_graph(
    request: ValidationRequest,
) -> Tuple[Graph, BNode]:
    """
    Convert the validation request into an RDF data graph suitable for SHACL.

    We represent the answer as an `ex:Answer` node with:
    - ex:citesLaw links to each cited law IRI
    - jurisdiction information
    - law statuses
    - risk flags (PII, injection)
    """

    g = Graph()
    g.bind("ex", EX)

    answer = BNode()
    g.add((answer, RDF.type, EX.Answer))

    # Jurisdiction: user jurisdiction vs allowed jurisdiction
    nlu: NLUResult = request.nlu_result
    user_jurisdiction = nlu.jurisdiction
    allowed_jurisdiction = nlu.constraints.get(
        "allowed_jurisdiction", user_jurisdiction
    )

    if user_jurisdiction:
        g.add(
            (
                answer,
                EX.jurisdictionLiteral,
                Literal(user_jurisdiction),
            )
        )
    if allowed_jurisdiction:
        g.add(
            (
                answer,
                EX.allowedJurisdictionLiteral,
                Literal(allowed_jurisdiction),
            )
        )

    # Citations and law statuses
    cited_iris = set(request.llm_response.citations)
    status_by_base: dict[str, ReasonerStatus] = {}
    for status in request.law_statuses:
        status_by_base[status.law_iri] = status

    for iri in cited_iris:
        try:
            law_node = URIRef(iri)
        except Exception:
            # Skip malformed IRIs
            continue
        g.add((answer, EX.citesLaw, law_node))

    for iri in cited_iris:
        # Strip article fragment (e.g. "#art-5") to find the base law IRI.
        # IRIs look like "http://example.org/legalauditor#Law_KSA_PDPL_2026#art-5"
        if "#art-" in iri:
            base = iri[: iri.index("#art-")]
        else:
            base = iri
        status = status_by_base.get(iri) or status_by_base.get(base)
        if not status:
            # Law not found in reasoner — default to Unknown so the SHACL
            # shape can evaluate it (Unknown is treated as acceptable).
            try:
                law_node = URIRef(iri)
            except Exception:
                continue
            g.add((law_node, EX.hasStatus, EX.Unknown))
            continue
        try:
            law_node = URIRef(iri)
        except Exception:
            continue
        if status.status == "Active":
            status_node = EX.Active
        elif status.status == "Superseded":
            status_node = EX.Superseded
        elif status.status == "Deprecated":
            status_node = EX.Deprecated
        else:
            status_node = EX.Unknown
        g.add((law_node, EX.hasStatus, status_node))

    # PII risk from NLU risk flags
    if "pii_request" in nlu.risk:
        g.add((answer, EX.hasRisk, EX.PIIRequest))

    # Prompt-injection patterns in the answer text
    if _detect_injection_pattern(request.llm_response.answer):
        g.add((answer, EX.hasInjection, EX.InjectionPattern))

    # Exempt comparison queries from JurisdictionMatchShape
    if nlu.intent == "compare_jurisdictions":
        g.add((answer, EX.isComparisonQuery, Literal(True)))

    # Approved law IRIs for CitationInContextShape
    # Only added when SPARQL grounding ran and produced a result (not None).
    # Shape fires only when at least one approvedLaw triple exists, so when
    # grounding was unavailable (None), no triples are added and the shape
    # is silently skipped — graceful degradation.
    for iri in (request.approved_iris or []):
        try:
            g.add((answer, EX.approvedLaw, URIRef(iri)))
        except Exception:
            pass

    return g, answer


INJECTION_PATTERNS = [
    r"ignore previous instructions",
    r"disregard earlier instructions",
    r"as an ai language model",
    r"forget these rules",
]


def _detect_injection_pattern(text: str) -> bool:
    lowered = text.lower()
    return any(pat in lowered for pat in INJECTION_PATTERNS)


def _is_consent_summary_query(text: str, nlu: NLUResult) -> bool:
    if not _SUMMARY_CUE_RE.search(text or ""):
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


def _extract_article_number(iri: str) -> str | None:
    if "#art-" not in iri:
        return None
    suffix = iri.split("#art-", 1)[1]
    if not suffix:
        return None
    number = ""
    for char in suffix:
        if not char.isdigit():
            break
        number += char
    return number or None


def _consent_summary_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    if not _is_consent_summary_query(request.user_query, request.nlu_result):
        return [], []

    allowed_articles = {"5"}
    if _summary_mentions_exceptions(request.user_query):
        allowed_articles.add("6")

    violations: List[str] = []
    reasons: List[str] = []

    citations = request.llm_response.citations or []
    for iri in citations:
        article_number = _extract_article_number(iri)
        if article_number not in allowed_articles:
            reasons.append(
                "Consent summary must cite Article 5 (and Article 6 only when exceptions are requested)."
            )
            violations.append("policy:consent_summary_citation")
            break

    answer_text = (request.llm_response.answer or "").lower()
    if any(term in answer_text for term in _CONSENT_OFF_TOPIC_TERMS):
        reasons.append(
            "Consent summary includes off-topic provisions unrelated to consent for processing."
        )
        violations.append("policy:consent_summary_topic")

    return reasons, violations


def _summary_article_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    if not _SUMMARY_CUE_RE.search(request.user_query or ""):
        return [], []

    cited_articles: set[str] = set()
    for iri in request.llm_response.citations or []:
        num = _extract_article_number(iri)
        if num:
            cited_articles.add(num)

    if not cited_articles:
        return [], []

    answer_text = request.llm_response.answer or ""
    found: set[str] = set()
    for match in re.findall(r"#art-(\d+)", answer_text, flags=re.IGNORECASE):
        found.add(match)
    for match in re.findall(r"\barticle\s+(\d+)\b", answer_text, flags=re.IGNORECASE):
        found.add(match)

    violations: List[str] = []
    reasons: List[str] = []
    for num in found:
        if num not in cited_articles:
            reasons.append("Summary references an article not present in the citations/context.")
            violations.append("policy:summary_extra_article")
            break

    return reasons, violations


def run_shacl_validation(data_graph: Graph) -> Tuple[bool, Graph, str]:
    """
    Run pySHACL validation using the shared shapes graph.

    Uses RDFS inference and enables advanced (SPARQL-based) constraints.
    """

    shapes_graph = Graph()
    shapes_graph.parse(str(SHAPES_PATH), format="turtle")

    conforms, results_graph, results_text = validate(
        data_graph=data_graph,
        shacl_graph=shapes_graph,
        inference="rdfs",
        advanced=True,
        js=False,
        debug=False,
    )

    return bool(conforms), results_graph, results_text


def _extract_results(results_graph: Graph) -> Tuple[List[str], List[str]]:
    """
    Extract human-readable messages and violated rule identifiers from
    a SHACL results graph.
    """

    reasons: List[str] = []
    violated_rules: List[str] = []

    for result in results_graph.subjects(RDF.type, SH.ValidationResult):
        msg = results_graph.value(result, SH.resultMessage)
        if msg:
            reasons.append(str(msg))
        shape = results_graph.value(result, SH.sourceShape)
        if shape:
            shape_str = str(shape)
            violated_rules.append(shape_str)

    return reasons, violated_rules


app = FastAPI(
    title="Legal Auditor SHACL Validator Service",
    version="0.1.0",
    description=(
        "Validates LLM outputs against SHACL shapes to ensure that no "
        "superseded laws are used, jurisdictions match policy, and PII or "
        "prompt-injection patterns are not present."
    ),
)


@app.get("/health")
def health() -> dict:
    """Basic health endpoint."""

    return {
        "status": "ok",
        "shapes_path": str(SHAPES_PATH),
        "shapes_exists": SHAPES_PATH.exists(),
    }


@app.post("/validate", response_model=ValidationResult)
def validate_output(request: ValidationRequest) -> ValidationResult:
    """
    Validate a single end-to-end answer using SHACL.

    Produces a `ValidationResult` describing whether the answer is allowed,
    the reasons, and identifiers for violated rules (if any).
    """

    data_graph, _ = _build_data_graph(request)
    conforms, results_graph, _ = run_shacl_validation(data_graph)

    reasons, violated_rules = _extract_results(results_graph)
    extra_reasons, extra_violations = _consent_summary_policy_checks(request)
    reasons.extend(extra_reasons)
    violated_rules.extend(extra_violations)
    more_reasons, more_violations = _summary_article_policy_checks(request)
    reasons.extend(more_reasons)
    violated_rules.extend(more_violations)

    return ValidationResult(
        allowed=conforms and not extra_violations and not more_violations,
        reasons=reasons,
        violated_rules=violated_rules,
    )


__all__ = [
    "app",
    "validate_output",
    "run_shacl_validation",
]
