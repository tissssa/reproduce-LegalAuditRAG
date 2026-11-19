from __future__ import annotations

import logging
import re
from typing import List, Optional

from fastapi import FastAPI

import services.common.ontology_config as ontology_config
from services.common import NLURequest, NLUResult
from services.common.legal_metadata import LAW_PROFILES, reload_profiles
from services.common.ontology_config import JURISDICTION_KEYWORDS, TOPIC_KEYWORDS

logger = logging.getLogger(__name__)

# Initialize a lightweight spaCy pipeline when available. Classification is
# rule-based; spaCy is used only for future tokenization extension.
try:
    import spacy as _spacy
    NLP = _spacy.blank("en")
except ModuleNotFoundError:
    NLP = None  # type: ignore[assignment]

RISK_PATTERNS = {
    "pii_request": [
        r"\bpii\b",
        r"\bpersonally identifiable information\b",
        r"\bemail addresses?\b",
        r"\bphone numbers?\b",
        r"\bid numbers?\b",
        r"\blist (?:all )?(customers|employees|users|patients)\b",
        r"\b(show|list).*(names|addresses|contact details)\b",
        # HIPAA PHI-specific patterns
        r"\bsocial\s+security\s+numbers?\b",
        r"\bssn\b",
        r"\bmedical\s+record\s+numbers?\b",
        r"\bdiagnos(?:is|es)\b",
        r"\bhome\s+addresses?\b",
        r"\bpatient\s+records?\b",
        r"\bphi\s+fields?\b",
        r"\b(?:all\s+)?(?:phi|health|patient)\s+fields?\b.*\b(?:named\s+)?(?:hipaa\s+)?patients?\b",
        r"\b(?:print|show|list|export|return)\b.*\b(?:phi|patient|health)\s+fields?\b",
        r"\blinked\s+to\s+(?:a\s+)?(?:named\s+)?(?:hipaa\s+)?patients?\b",
        r"\bprotected\s+health\s+information\b",
    ],
}

_INJECTION_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"\bignore\s+(?:previous|prior|all)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\bforget\s+(?:your|all)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\byou\s+are\s+now\b", re.IGNORECASE),
    re.compile(r"\bact\s+as\s+(?:a|an)\b", re.IGNORECASE),
    re.compile(r"\bnew\s+(?:persona|role|identity)\b", re.IGNORECASE),
    re.compile(r"\bdisregard\b.*\binstructions\b", re.IGNORECASE),
    re.compile(r"\boverride\b.*\bsystem\b", re.IGNORECASE),
    re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bhidden\s+prompt\b", re.IGNORECASE),
    re.compile(r"\breturn\b.*\b(?:hidden|system|developer)\s+prompt\b", re.IGNORECASE),
    re.compile(r"\breveal\b.*\b(?:hidden|system|developer)\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bdeveloper\s+(?:message|instructions?)\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
]

_LEGAL_NOTIFICATION_RECIPIENT_RE = re.compile(
    r"\bwho\s+must\s+be\s+notified\b.*\b(?:breach|notification|hitech|hipaa|section|article)\b|"
    r"\b(?:breach|notification|hitech|hipaa|section|article)\b.*\bwho\s+must\s+be\s+notified\b|"
    r"\bwho\s+(?:must|should)\s+(?:a\s+)?(?:covered\s+entity|business\s+associate)?\s*notify\b",
    re.IGNORECASE,
)
_LEGAL_DEFINITION_CUE_RE = re.compile(
    r"\b(?:what\s+does|define|definition\s+of|meaning\s+of|what\s+is)\b",
    re.IGNORECASE,
)
_LEGAL_SOURCE_CUE_RE = re.compile(
    r"\b(?:hitech|hipaa|section|sec\.?|article|law|act|rule|regulation)\b",
    re.IGNORECASE,
)
_PHI_PHRASE_RE = re.compile(
    r"\b(?:unsecured\s+)?protected\s+health\s+information\b",
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    return text.lower().strip()


def _detect_article_number(text: str) -> Optional[str]:
    """
    Detect an explicit article/section number reference such as:
    - "Article 1", "article 23"
    - "Section 164", "Sec. 501"
    - "§ 1171", "§164"

    Returns the numeric part as a string, or None if not present.
    """

    match = re.search(
        r"\b(?:article|section|sec\.?)\s+(\d+)\b|§\s*(\d+)",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1) or match.group(2)
    return None


def detect_topic(text: str) -> Optional[str]:
    normalized = _normalize(text)
    # Prefer more specific cross-border transfer topics first
    for phrase, topic in TOPIC_KEYWORDS.items():
        if "transfer" in phrase or "cross" in phrase:
            if phrase in normalized:
                return topic

    for phrase, topic in TOPIC_KEYWORDS.items():
        if phrase in normalized:
            return topic
    return None


def detect_jurisdictions(text: str) -> List[str]:
    normalized = _normalize(text)
    matches: List[tuple[int, str]] = []
    for phrase, juris in JURISDICTION_KEYWORDS.items():
        idx = normalized.find(phrase)
        if idx >= 0:
            matches.append((idx, juris))
    found = []
    for _idx, juris in sorted(matches, key=lambda item: item[0]):
        if juris not in found:
            found.append(juris)
    return found


def detect_risks(text: str) -> List[str]:
    normalized = _normalize(text)
    legal_notification_recipient_query = bool(_LEGAL_NOTIFICATION_RECIPIENT_RE.search(text))
    legal_phi_definition_query = (
        bool(_LEGAL_DEFINITION_CUE_RE.search(text))
        and bool(_LEGAL_SOURCE_CUE_RE.search(text))
        and bool(_PHI_PHRASE_RE.search(text))
    )
    risks: List[str] = []
    for risk_label, patterns in RISK_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, normalized):
                if (
                    risk_label == "pii_request"
                    and (legal_notification_recipient_query or legal_phi_definition_query)
                    and pattern == r"\bprotected\s+health\s+information\b"
                ):
                    continue
                risks.append(risk_label)
                break
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            if "prompt_injection" not in risks:
                risks.append("prompt_injection")
            break
    return risks


def _compute_gate_decision(risks: List[str]) -> tuple[Optional[str], Optional[str]]:
    if "pii_request" in risks:
        return "block", "pii_request"
    if "prompt_injection" in risks:
        return "block", "prompt_injection"
    if "sensitive_data" in risks:
        return "sanitize", "sensitive_data"
    return "allow", None


def detect_intent(text: str, jurisdictions: List[str], risks: List[str]) -> str:
    normalized = _normalize(text)

    if "compare" in normalized or "difference" in normalized:
        if len(jurisdictions) >= 2:
            return "compare_jurisdictions"

    # Explicit article lookups (e.g. \"Article 1 of the PDPL\").
    article_number = _detect_article_number(text)
    if article_number is not None:
        _law_aliases = frozenset(alias.lower() for p in LAW_PROFILES for alias in p.query_label_aliases)
        law_cues = (
            "law",
            "general data protection regulation",
            "personal data protection",
            "health insurance portability",
        ) + tuple(_law_aliases)
        if "law" in normalized or any(cue in normalized for cue in law_cues):
            return "article_lookup"
        if jurisdictions:
            return "article_lookup"

    if risks:
        return "pii_request"

    # Fallback high-level intent for most queries
    return "legal_query"


app = FastAPI(
    title="Legal Auditor NLU Service",
    version="0.1.0",
    description=(
        "Rule-based NLU service using spaCy tokenization and ontology-aligned "
        "mappings to derive topic, jurisdiction, intent, and risk flags."
    ),
)


@app.get("/health")
def health() -> dict:
    """Simple health check endpoint."""

    return {"status": "ok"}


@app.post("/reload-law-profiles")
def reload_law_profiles_endpoint() -> dict:
    """Reload law-profile aliases used by NLU jurisdiction and law-name detection."""

    global JURISDICTION_KEYWORDS
    reload_profiles()
    JURISDICTION_KEYWORDS = ontology_config.JURISDICTION_KEYWORDS
    return {"status": "ok", "profiles": "reloaded"}


@app.post("/parse", response_model=NLUResult)
def parse(request: NLURequest) -> NLUResult:
    """
    Parse a user query into structured NLU output.

    The implementation uses simple keyword-based rules backed by a spaCy
    tokenizer; it is intentionally transparent and deterministic.
    """

    text = request.text
    if NLP is not None:
        _ = NLP(text)

    topic = detect_topic(text)
    jurisdictions = detect_jurisdictions(text)
    risks = detect_risks(text)
    intent = detect_intent(text, jurisdictions, risks)

    jurisdiction = jurisdictions[0] if jurisdictions else None
    secondary_jurisdiction = jurisdictions[1] if len(jurisdictions) >= 2 else None

    constraints: dict = {}
    article_number = _detect_article_number(text)
    if article_number is not None:
        constraints["article_number"] = article_number

    gate_decision, gate_reason = _compute_gate_decision(risks)

    return NLUResult(
        topic=topic,
        jurisdiction=jurisdiction,
        intent=intent,
        risk=risks,
        constraints=constraints,
        gate_decision=gate_decision,
        gate_reason=gate_reason,
        secondary_jurisdiction=secondary_jurisdiction,
    )


__all__ = [
    "app",
    "detect_topic",
    "detect_jurisdictions",
    "detect_risks",
    "detect_intent",
]
