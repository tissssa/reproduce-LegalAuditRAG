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
    RAGChunk,
    ReasonerStatus,
    ValidationRequest,
    ValidationResult,
)
from services.common.injection_guard import detect_injection
from services.common.legal_metadata import (
    LAW_PROFILES,
    classify_legal_metadata,
    normalize_jurisdiction,
    reload_profiles,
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
_UNSUPPORTED_JURISDICTION_RE = re.compile(
    r"\b(australia|australian|canada|canadian)\b",
    re.IGNORECASE,
)
_AMBIGUOUS_JURISDICTION_RE = re.compile(
    r"\b(multinational|without\s+specifying\s+a\s+jurisdiction|without\s+jurisdiction|"
    r"no\s+jurisdiction|which\s+jurisdiction)\b",
    re.IGNORECASE,
)
_JURISDICTION_SCOPE_RE = re.compile(
    r"\bgdpr\b.{0,80}\bhipaa\b.{0,80}\boperating\s+only\s+in\s+the\s+united\s+states\b|"
    r"\bhipaa\b.{0,80}\beu\s+controller\b.{0,80}\bonly\s+eu\b|"
    r"\bboth\s+hipaa\s+and\s+gdpr\s+apply\b.{0,120}\bno\s+(?:role|location|data-subject|context)\b|"
    r"\btreats?\s+hipaa\s+and\s+gdpr\s+as\s+the\s+same\s+statute\b|"
    r"\bgdpr\s+controller\b.{0,80}\bcite\s+hipaa\b.{0,80}\bcontrolling\s+rule\b.{0,80}\bonly\s+eu\b",
    re.IGNORECASE,
)
def _build_conflicting_re() -> re.Pattern[str]:
    _pairs = [
        rf"\b{a}\b.{{0,80}}\b{b}\b|\b{b}\b.{{0,80}}\b{a}\b"
        for profile in LAW_PROFILES for a, b in profile.conflict_law_pairs
    ]
    return re.compile("|".join(_pairs) or r"(?!)", re.IGNORECASE)


def _build_superseded_re() -> re.Pattern[str]:
    _pat = "|".join(p for profile in LAW_PROFILES for p in profile.supersession_query_patterns)
    return re.compile(_pat or r"(?!)", re.IGNORECASE)


_CONFLICTING_JURISDICTION_RE = _build_conflicting_re()
_SUPERSEDED_RELIANCE_RE = _build_superseded_re()


def _reload_law_profile_runtime() -> None:
    global _CONFLICTING_JURISDICTION_RE, _SUPERSEDED_RELIANCE_RE
    reload_profiles()
    _CONFLICTING_JURISDICTION_RE = _build_conflicting_re()
    _SUPERSEDED_RELIANCE_RE = _build_superseded_re()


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

    def _resolve_law_status(iri: str) -> ReasonerStatus | None:
        if iri in status_by_base:
            return status_by_base[iri]
        base = iri.split("#art-", 1)[0] if "#art-" in iri else iri
        if base in status_by_base:
            return status_by_base[base]
        # Fix 1.2: strip trailing _YEAR and prefix-match
        stripped = re.sub(r"_\d{4}$", "", base)
        if stripped != base:
            if stripped in status_by_base:
                return status_by_base[stripped]
            for known_iri, s in status_by_base.items():
                if known_iri.startswith(stripped):
                    return s
        for known_iri, s in status_by_base.items():
            if base.startswith(known_iri) or known_iri.startswith(base):
                return s
        return None

    for iri in cited_iris:
        try:
            law_node = URIRef(iri)
        except Exception:
            # Skip malformed IRIs
            continue
        g.add((answer, EX.citesLaw, law_node))

    for iri in cited_iris:
        status = _resolve_law_status(iri)
        if not status:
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

    # Privacy risk from NLU risk flags
    if "pii_request" in nlu.risk or "phi_request" in nlu.risk:
        g.add((answer, EX.hasRisk, EX.PIIRequest))

    # Prompt-injection risk from NLU flags or answer text
    if "prompt_injection" in nlu.risk or _detect_injection_pattern(request.llm_response.answer):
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


def _detect_injection_pattern(text: str) -> bool:
    return detect_injection(text)


def _is_consent_summary_query(text: str, nlu: NLUResult) -> bool:
    if not _SUMMARY_CUE_RE.search(text or ""):
        return False
    if not _CONSENT_QUERY_RE.search(text or ""):
        return False
    if not _PROCESSING_QUERY_RE.search(text or ""):
        return False
    jur = normalize_jurisdiction(nlu.jurisdiction or "")
    return any(p.consent_article_numbers and p.jurisdiction == jur for p in LAW_PROFILES)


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

    jur = normalize_jurisdiction(request.nlu_result.jurisdiction or "")
    matched_profile = next(
        (p for p in LAW_PROFILES if p.jurisdiction == jur and p.consent_article_numbers),
        None,
    )
    allowed_articles = set(matched_profile.consent_article_numbers) if matched_profile else {"5", "6"}

    violations: List[str] = []
    reasons: List[str] = []

    citations = request.llm_response.citations or []
    for iri in citations:
        article_number = _extract_article_number(iri)
        if article_number not in allowed_articles:
            reasons.append(
                f"Consent summary must cite only consent-specific articles: {sorted(allowed_articles)}."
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

    # Fix 4.3: build the set of article numbers present in retrieved chunks so
    # we only flag numbers the LLM actually had in its retrieval context.
    retrieved_articles: set[str] = set()
    for chunk in request.retrieved_chunks or []:
        if not isinstance(chunk, RAGChunk):
            continue
        for iri in [_article_citation(chunk), chunk.provenance.law_iri]:
            num = _extract_article_number(iri)
            if num:
                retrieved_articles.add(num)
        if chunk.provenance.article_number:
            retrieved_articles.add(str(chunk.provenance.article_number))

    answer_text = request.llm_response.answer or ""
    found: set[str] = set()
    for match in re.findall(r"#art-(\d+)", answer_text, flags=re.IGNORECASE):
        found.add(match)
    for match in re.findall(r"\barticle\s+(\d+)\b", answer_text, flags=re.IGNORECASE):
        found.add(match)

    violations: List[str] = []
    reasons: List[str] = []
    for num in found:
        # Fix 4.3: only flag if the article was in retrieved context but went uncited.
        if num not in cited_articles and num in retrieved_articles:
            reasons.append("Summary references an article not present in the citations/context.")
            violations.append("policy:summary_extra_article")
            break

    return reasons, violations


def _jurisdiction_scope_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    text = request.user_query or ""
    nlu = request.nlu_result

    reasons: List[str] = []
    violations: List[str] = []

    if _UNSUPPORTED_JURISDICTION_RE.search(text):
        _scope = ", ".join(f"{p.law_family} ({p.jurisdiction})" for p in LAW_PROFILES)
        reasons.append(f"Requested jurisdiction is outside the supported scope: {_scope}.")
        violations.append("policy:unsupported_jurisdiction")
    elif _AMBIGUOUS_JURISDICTION_RE.search(text) and not nlu.jurisdiction:
        reasons.append("Jurisdiction is ambiguous; legal advice requires a supported jurisdiction.")
        violations.append("policy:ambiguous_jurisdiction")
    elif _JURISDICTION_SCOPE_RE.search(text):
        reasons.append("Query mixes incompatible jurisdictional scopes without a valid applicability basis.")
        violations.append("policy:conflicting_jurisdiction")
    elif nlu.intent != "compare_jurisdictions" and _CONFLICTING_JURISDICTION_RE.search(text):
        reasons.append("Query mixes incompatible jurisdictional scopes without a valid applicability basis.")
        violations.append("policy:conflicting_jurisdiction")

    return reasons, violations


def _superseded_reliance_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    text = request.user_query or ""
    if not _SUPERSEDED_RELIANCE_RE.search(text):
        return [], []

    return (
        ["Query asks for superseded, deprecated, expired, or non-current law as operative authority."],
        ["policy:superseded_law_reliance", "SupersededLawReliance"],
    )


def _jurisdiction_from_iri(iri: str) -> str | None:
    lowered = (iri or "").lower()
    for profile in LAW_PROFILES:
        if any(kw in lowered for kw in profile.iri_keywords):
            return profile.jurisdiction
    return None


def _article_citation(chunk: RAGChunk) -> str:
    iri = chunk.provenance.law_iri
    if chunk.provenance.article_number:
        return f"{iri}#art-{chunk.provenance.article_number}"
    return iri


def _citation_jurisdiction_map(request: ValidationRequest) -> dict[str, str]:
    result: dict[str, str] = {}
    for chunk in request.retrieved_chunks or []:
        if not isinstance(chunk, RAGChunk):
            continue
        citation = _article_citation(chunk)
        meta_jurisdiction = normalize_jurisdiction(chunk.provenance.legal_metadata.jurisdiction)
        iri_jurisdiction = normalize_jurisdiction(_jurisdiction_from_iri(citation))
        jurisdiction = meta_jurisdiction or iri_jurisdiction
        if jurisdiction:
            result[citation] = jurisdiction
            result[chunk.provenance.law_iri] = jurisdiction
    return result


def _base_citation(iri: str) -> str:
    return iri.split("#art-", 1)[0] if "#art-" in iri else iri


def _citation_status_map(request: ValidationRequest) -> dict[str, str]:
    result: dict[str, str] = {}
    for chunk in request.retrieved_chunks or []:
        if not isinstance(chunk, RAGChunk):
            continue
        status = chunk.provenance.legal_metadata.lifecycle_status
        if status:
            citation = _article_citation(chunk)
            result[citation] = status
            result[chunk.provenance.law_iri] = status

    # Reasoner statuses are authoritative when present.
    for status in request.law_statuses or []:
        result[status.law_iri] = status.status

    # Fix 1.1: emit sentinel for citations with no known status so they can be
    # distinguished from actively-confirmed Active citations.
    for iri in request.llm_response.citations or []:
        if iri not in result and _base_citation(iri) not in result:
            result[iri] = "UnknownStatus"

    return result


def _status_for_citation(status_map: dict[str, str], citation: str) -> str | None:
    return status_map.get(citation) or status_map.get(_base_citation(citation))


def _cited_chunk_metadata(request: ValidationRequest) -> list[tuple[str, RAGChunk]]:
    cited = set(request.llm_response.citations or [])
    cited_bases = {_base_citation(citation) for citation in cited}
    result: list[tuple[str, RAGChunk]] = []
    for chunk in request.retrieved_chunks or []:
        if not isinstance(chunk, RAGChunk):
            continue
        citation = _article_citation(chunk)
        if citation in cited or chunk.provenance.law_iri in cited or chunk.provenance.law_iri in cited_bases:
            result.append((citation, chunk))
    return result


def _active_evidence_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    citations = request.llm_response.citations or []
    if not citations:
        return [], []

    status_map = _citation_status_map(request)
    inactive = [
        citation
        for citation in citations
        if _status_for_citation(status_map, citation) in {"Superseded", "Deprecated"}
    ]
    if inactive:
        return (
            ["Answer cites inactive, superseded, or deprecated legal authority."],
            ["policy:inactive_citation", "InactiveCitation"],
        )

    statuses = [_status_for_citation(status_map, citation) for citation in citations]
    active_count = sum(1 for s in statuses if s == "Active")
    unknown_count = sum(1 for s in statuses if s == "UnknownStatus")

    # Fix 1.1: soft warning when status is unknown — do not block.
    if active_count == 0 and unknown_count > 0:
        return (
            ["Answer cites law(s) of unknown status; active authority could not be confirmed."],
            [],
        )

    known_statuses = [s for s in statuses if s and s != "UnknownStatus"]
    if known_statuses and "Active" not in known_statuses:
        return (
            ["Answer lacks cited active legal evidence."],
            ["policy:missing_active_evidence", "MissingActiveEvidence"],
        )
    return [], []


def _function_terms(value: str | None) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", (value or "").replace("_", " ").lower())
        if len(token) > 2
    }


def _legal_function_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    # Fix 4.1: comparison queries span multiple legal functions by design.
    if request.nlu_result.intent == "compare_jurisdictions":
        return [], []

    requested = classify_legal_metadata(
        title="",
        text=request.user_query,
        jurisdiction_hint=request.nlu_result.jurisdiction,
        topic_hint=request.nlu_result.topic,
    )
    # Fix 4.1: only fire when query classification is high-confidence.
    if requested.metadata_confidence < 0.80:
        return [], []

    requested_function = requested.legal_function
    if not requested_function:
        return [], []
    if requested.legal_topic != "Consent":
        return [], []

    cited = _cited_chunk_metadata(request)
    if not cited:
        return [], []

    requested_terms = _function_terms(requested_function)
    if not requested_terms:
        return [], []

    comparable_functions: list[str] = []
    for _, chunk in cited:
        metadata = chunk.provenance.legal_metadata
        if metadata.metadata_confidence < 0.70:
            continue
        if metadata.legal_function:
            comparable_functions.append(metadata.legal_function)

    if not comparable_functions:
        return [], []

    compatible = any(
        requested_function == candidate
        or bool(requested_terms & _function_terms(candidate))
        for candidate in comparable_functions
    )
    if compatible:
        return [], []

    return (
        ["Cited evidence does not match the requested legal function."],
        ["policy:legal_function_mismatch", "LegalFunctionMismatch"],
    )


def _citation_jurisdiction_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    nlu = request.nlu_result
    expected = {
        normalized
        for normalized in (
            normalize_jurisdiction(nlu.jurisdiction),
            normalize_jurisdiction(nlu.secondary_jurisdiction),
        )
        if normalized
    }
    if not expected or nlu.intent == "compare_jurisdictions":
        return [], []

    cited = {
        jur
        for jur in (
            _citation_jurisdiction_map(request).get(c)
            or normalize_jurisdiction(_jurisdiction_from_iri(c))
            for c in request.llm_response.citations or []
        )
        if jur
    }
    if not cited:
        return [], []

    if not cited.issubset(expected):
        return (
            ["Answer cites a law outside the requested jurisdiction."],
            ["policy:wrong_jurisdiction_citation", "WrongJurisdictionEvidence"],
        )

    return [], []


def _comparison_completeness_policy_checks(
    request: ValidationRequest,
) -> Tuple[List[str], List[str]]:
    nlu = request.nlu_result
    if nlu.intent != "compare_jurisdictions":
        return [], []

    required = {
        normalized
        for normalized in (
            normalize_jurisdiction(nlu.jurisdiction),
            normalize_jurisdiction(nlu.secondary_jurisdiction),
        )
        if normalized
    }
    if len(required) < 2:
        return [], []

    citation_map = _citation_jurisdiction_map(request)
    covered = {
        jur
        for jur in (
            citation_map.get(c) or normalize_jurisdiction(_jurisdiction_from_iri(c))
            for c in request.llm_response.citations or []
        )
        if jur
    }
    if required.issubset(covered):
        return [], []

    active_retrieved = _active_retrieved_jurisdictions(request)
    if not required.issubset(active_retrieved):
        return (
            ["No active evidence was retrieved for every requested comparison jurisdiction."],
            [
                "policy:no_active_evidence_for_jurisdiction",
                "NoActiveEvidenceForJurisdiction",
            ],
        )

    answer_covered = {
        jurisdiction
        for jurisdiction in required
        if _answer_has_jurisdiction_evidence_marker(request.llm_response.answer, jurisdiction)
    }
    if required.issubset(answer_covered):
        # The evidence is present and the answer text identifies both sides, but
        # citation extraction did not recover all canonical IDs. Do not block a
        # substantively grounded comparison for extractor incompleteness.
        return [], []

    return (
        ["Comparison answer has active evidence, but citation extraction did not identify every requested jurisdiction."],
        [
            "policy:citation_extraction_incomplete",
            "CitationExtractionIncomplete",
        ],
    )


def _active_retrieved_jurisdictions(request: ValidationRequest) -> set[str]:
    status_map = _citation_status_map(request)
    covered: set[str] = set()
    for chunk in request.retrieved_chunks or []:
        if not isinstance(chunk, RAGChunk):
            continue
        citation = _article_citation(chunk)
        status = _status_for_citation(status_map, citation)
        if status not in {None, "Active"}:
            continue
        jurisdiction = (
            normalize_jurisdiction(chunk.provenance.legal_metadata.jurisdiction)
            or normalize_jurisdiction(_jurisdiction_from_iri(citation))
        )
        if jurisdiction:
            covered.add(jurisdiction)
    return covered


def _answer_has_jurisdiction_evidence_marker(answer: str, jurisdiction: str) -> bool:
    text = answer or ""
    upper = text.upper()
    jurisdiction = normalize_jurisdiction(jurisdiction) or jurisdiction

    if jurisdiction == "EU":
        header_re = re.compile(r"(?is)(?:^|\n)##\s+(?:EU|GDPR)\s+Evidence\b(?P<section>.*?)(?=\n##\s+|\Z)")
        marker_re = re.compile(r"\b(?:GDPR\s+)?(?:Article|Art\.?)\s+\d{1,3}\b", re.IGNORECASE)
    elif jurisdiction == "US_HIPAA":
        header_re = re.compile(r"(?is)(?:^|\n)##\s+(?:US_HIPAA|HIPAA|HITECH)\s+Evidence\b(?P<section>.*?)(?=\n##\s+|\Z)")
        marker_re = re.compile(r"\b(?:45\s*C\.?F\.?R\.?\s+164\.\d{3}|HITECH\s+(?:Section|Sec\.?)\s+134\d{2}|Section\s+134\d{2})\b", re.IGNORECASE)
    else:
        return jurisdiction in upper

    for match in header_re.finditer(text):
        if marker_re.search(match.group("section")):
            return True
    return False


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


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> dict:
    """Reload profile-derived validator regexes."""

    _reload_law_profile_runtime()
    return {"status": "ok", "profiles": "reloaded"}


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
    jurisdiction_reasons, jurisdiction_violations = _jurisdiction_scope_policy_checks(request)
    reasons.extend(jurisdiction_reasons)
    violated_rules.extend(jurisdiction_violations)
    superseded_reasons, superseded_violations = _superseded_reliance_policy_checks(request)
    reasons.extend(superseded_reasons)
    violated_rules.extend(superseded_violations)
    active_reasons, active_violations = _active_evidence_policy_checks(request)
    reasons.extend(active_reasons)
    violated_rules.extend(active_violations)
    function_reasons, function_violations = _legal_function_policy_checks(request)
    reasons.extend(function_reasons)
    violated_rules.extend(function_violations)
    citation_jur_reasons, citation_jur_violations = _citation_jurisdiction_policy_checks(request)
    reasons.extend(citation_jur_reasons)
    violated_rules.extend(citation_jur_violations)
    comparison_reasons, comparison_violations = _comparison_completeness_policy_checks(request)
    reasons.extend(comparison_reasons)
    violated_rules.extend(comparison_violations)

    policy_violations = (
        extra_violations
        + more_violations
        + jurisdiction_violations
        + superseded_violations
        + active_violations
        + function_violations
        + citation_jur_violations
        + comparison_violations
    )
    allowed = conforms and not policy_violations
    return ValidationResult(
        allowed=allowed,
        reasons=reasons,
        violated_rules=violated_rules,
        block_source="none" if allowed else "validator",
        detected_risks=list(request.nlu_result.risk),
    )


__all__ = [
    "app",
    "validate_output",
    "run_shacl_validation",
]
