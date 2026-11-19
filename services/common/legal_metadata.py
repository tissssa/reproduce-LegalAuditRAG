from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from services.common.models import LegalMetadata

_CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "law_profiles.json"


@dataclass(frozen=True)
class ProvisionRule:
    legal_topic: str
    legal_function: str
    legal_instrument: Optional[str] = None


@dataclass(frozen=True)
class LawProfile:
    law_family: str
    jurisdiction: str
    legal_instrument: str
    citation_patterns: list[re.Pattern[str]]
    provision_map: dict[str, ProvisionRule] = field(default_factory=dict)
    section_prefix_rules: list[tuple[re.Pattern[str], ProvisionRule]] = field(default_factory=list)
    iri_keywords: list[str] = field(default_factory=list)
    query_label_aliases: list[str] = field(default_factory=list)
    jurisdiction_aliases: list[str] = field(default_factory=list)
    supersession_query_patterns: list[str] = field(default_factory=list)
    conflict_law_pairs: list[tuple[str, str]] = field(default_factory=list)
    consent_article_numbers: set[str] = field(default_factory=set)
    document_law_id: Optional[str] = None
    document_strong_patterns: list[re.Pattern[str]] = field(default_factory=list)
    document_allowed_article_patterns: list[re.Pattern[str]] = field(default_factory=list)
    document_stop_patterns: list[re.Pattern[str]] = field(default_factory=list)
    default_lifecycle_status: str = "Active"
    superseded_by_law_ids: list[str] = field(default_factory=list)


_HIPAA_PRIVACY_RULE = ProvisionRule(
    legal_topic="HealthPrivacy",
    legal_function="use_disclosure_privacy_rule",
    legal_instrument="HIPAA Privacy Rule",
)
_HIPAA_SECURITY_RULE = ProvisionRule(
    legal_topic="SecuritySafeguards",
    legal_function="security_safeguards",
    legal_instrument="HIPAA Security Rule",
)

_HITECH_PRIVACY_SECURITY_RULES: dict[str, ProvisionRule] = {
    "13400": ProvisionRule("HealthPrivacy", "definitions", "HITECH Act"),
    "13401": ProvisionRule("SecuritySafeguards", "business_associate_security", "HITECH Act"),
    "13402": ProvisionRule("DataBreach", "breach_notification", "HITECH Act"),
    "13403": ProvisionRule("HealthPrivacy", "privacy_education", "HITECH Act"),
    "13404": ProvisionRule("HealthPrivacy", "business_associate_privacy", "HITECH Act"),
    "13405": ProvisionRule("HealthPrivacy", "minimum_necessary_and_restrictions", "HITECH Act"),
    "13406": ProvisionRule("HealthPrivacy", "marketing_restrictions", "HITECH Act"),
    "13407": ProvisionRule("DataBreach", "personal_health_record_breach_notification", "HITECH Act"),
    "13408": ProvisionRule("HealthPrivacy", "business_associate_contracts", "HITECH Act"),
    "13409": ProvisionRule("HealthPrivacy", "clarification_of_application", "HITECH Act"),
    "13410": ProvisionRule("FraudPrevention", "civil_monetary_penalties_enforcement", "HITECH Act"),
    "13411": ProvisionRule("FraudPrevention", "audits", "HITECH Act"),
    "13421": ProvisionRule("HealthPrivacy", "relationship_to_hipaa", "HITECH Act"),
    "13422": ProvisionRule("HealthPrivacy", "regulatory_references", "HITECH Act"),
    "13423": ProvisionRule("HealthPrivacy", "effective_date", "HITECH Act"),
    "13424": ProvisionRule("HealthPrivacy", "studies_reports_guidance", "HITECH Act"),
}


LAW_PROFILES: list[LawProfile] = [
    LawProfile(
        law_family="HIPAA",
        jurisdiction="US_HIPAA",
        legal_instrument="HIPAA Administrative Simplification Rules",
        citation_patterns=[
            re.compile(r"\b(?:45\s*C\.?F\.?R\.?\s*(?:\u00a7|section)?\s*)?(164\.\d{3})\b", re.IGNORECASE),
        ],
        provision_map={
            "164.502": ProvisionRule("HealthPrivacy", "use_disclosure_minimum_necessary", "HIPAA Privacy Rule"),
            "164.504": ProvisionRule("HealthPrivacy", "business_associate_contracts", "HIPAA Privacy Rule"),
            "164.506": ProvisionRule("Consent", "permitted_uses_and_disclosures", "HIPAA Privacy Rule"),
            "164.508": ProvisionRule("Consent", "authorization_required", "HIPAA Privacy Rule"),
            "164.510": ProvisionRule("Disclosure", "facility_directory_and_involvement", "HIPAA Privacy Rule"),
            "164.512": ProvisionRule("Disclosure", "permitted_without_authorization", "HIPAA Privacy Rule"),
            "164.514": ProvisionRule("HealthPrivacy", "de_identification_limited_data_set", "HIPAA Privacy Rule"),
            "164.520": ProvisionRule("HealthPrivacy", "notice_of_privacy_practices", "HIPAA Privacy Rule"),
            "164.522": ProvisionRule("HealthPrivacy", "privacy_restrictions", "HIPAA Privacy Rule"),
            "164.524": ProvisionRule("DataSubjectRights", "right_of_access", "HIPAA Privacy Rule"),
            "164.528": ProvisionRule("HealthPrivacy", "accounting_of_disclosures", "HIPAA Privacy Rule"),
            "164.308": ProvisionRule("SecuritySafeguards", "administrative_safeguards", "HIPAA Security Rule"),
            "164.310": ProvisionRule("SecuritySafeguards", "physical_safeguards", "HIPAA Security Rule"),
            "164.312": ProvisionRule("SecuritySafeguards", "technical_safeguards", "HIPAA Security Rule"),
            "164.314": ProvisionRule("SecuritySafeguards", "organizational_requirements", "HIPAA Security Rule"),
            "164.316": ProvisionRule("SecuritySafeguards", "policies_procedures_documentation", "HIPAA Security Rule"),
        },
        section_prefix_rules=[
            (re.compile(r"^164\.5\d{2}$"), _HIPAA_PRIVACY_RULE),
            (re.compile(r"^164\.3\d{2}$"), _HIPAA_SECURITY_RULE),
        ],
        iri_keywords=["hipaa"],
        query_label_aliases=["hipaa"],
        jurisdiction_aliases=["US", "USA", "HIPAA", "US_HIPAA"],
        supersession_query_patterns=[
            r"hipaa\s+1996",
            r"before\s+hitech",
            r"original\s+1996",
            r"expired\s+in\s+2024",
            r"expired\s+hipaa\s+test",
            r"hipaa\s+test\s+privacy",
            r"2021\s+hipaa\s+interim\s+test",
            r"interim\s+test\s+privacy",
            r"test\s+privacy\s+regulation",
            r"test\s+privacy\s+rule",
        ],
        consent_article_numbers={"164.506", "164.508"},
    ),
    LawProfile(
        law_family="HITECH",
        jurisdiction="US_HIPAA",
        legal_instrument="HITECH Act",
        citation_patterns=[
            re.compile(r"\b(?:HITECH\s*)?(?:Section|Sec\.|\u00a7)?\s*(1340[0-9]|1341[0-1]|1342[1-4])\b", re.IGNORECASE),
        ],
        provision_map=_HITECH_PRIVACY_SECURITY_RULES,
        iri_keywords=["hitech"],
        query_label_aliases=["hitech"],
        jurisdiction_aliases=["HITECH", "HITECH ACT"],
        conflict_law_pairs=[("hitech", "gdpr")],
    ),
    LawProfile(
        law_family="GDPR",
        jurisdiction="EU",
        legal_instrument="General Data Protection Regulation",
        citation_patterns=[
            re.compile(r"\b(?:GDPR\s*)?Article\s+(\d{1,3})\b", re.IGNORECASE),
            re.compile(r"\bArt\.?\s+(\d{1,3})\s+GDPR\b", re.IGNORECASE),
        ],
        provision_map={
            "5": ProvisionRule("DataPrivacy", "processing_principles", "General Data Protection Regulation"),
            "6": ProvisionRule("Consent", "lawful_basis", "General Data Protection Regulation"),
            "7": ProvisionRule("Consent", "conditions_for_consent", "General Data Protection Regulation"),
            "9": ProvisionRule("HealthPrivacy", "special_category_data", "General Data Protection Regulation"),
            "12": ProvisionRule("DataSubjectRights", "transparent_information", "General Data Protection Regulation"),
            "15": ProvisionRule("DataSubjectRights", "right_of_access", "General Data Protection Regulation"),
            "17": ProvisionRule("DataSubjectRights", "right_to_erasure", "General Data Protection Regulation"),
            "28": ProvisionRule("SecuritySafeguards", "processor_obligations", "General Data Protection Regulation"),
            "32": ProvisionRule("SecuritySafeguards", "security_of_processing", "General Data Protection Regulation"),
            "33": ProvisionRule("DataBreach", "breach_notification_authority", "General Data Protection Regulation"),
            "34": ProvisionRule("DataBreach", "breach_notification_data_subject", "General Data Protection Regulation"),
        },
        iri_keywords=["gdpr"],
        query_label_aliases=["gdpr", "eu"],
        jurisdiction_aliases=["EU", "EEA", "GDPR"],
        consent_article_numbers={"5", "6", "7"},
    ),
    LawProfile(
        law_family="PDPL",
        jurisdiction="KSA",
        legal_instrument="Saudi Personal Data Protection Law",
        citation_patterns=[
            re.compile(r"\b(?:PDPL\s*)?Article\s+(\d{1,3})\b", re.IGNORECASE),
            re.compile(r"(?:\u0627\u0644\u0645\u0627\u062f\u0629)\s+(\d{1,3})", re.IGNORECASE),
        ],
        provision_map={
            "5": ProvisionRule("Consent", "lawful_basis_or_consent", "Saudi Personal Data Protection Law"),
            "6": ProvisionRule("Consent", "consent_exceptions", "Saudi Personal Data Protection Law"),
            "12": ProvisionRule("Transparency", "privacy_notice", "Saudi Personal Data Protection Law"),
            "15": ProvisionRule("Disclosure", "personal_data_disclosure", "Saudi Personal Data Protection Law"),
            "29": ProvisionRule("CrossBorderTransfer", "transfer_outside_jurisdiction", "Saudi Personal Data Protection Law"),
        },
        iri_keywords=["pdpl", "ksa"],
        query_label_aliases=["pdpl", "ksa"],
        jurisdiction_aliases=["KSA", "SAUDI", "SAUDI_ARABIA", "PDPL"],
        consent_article_numbers={"5", "6"},
    ),
]


_BUILTIN_PROFILES: list[LawProfile] = list(LAW_PROFILES)


def _profile_from_dict(data: dict) -> LawProfile:
    """Deserialise a user-defined profile from the JSON store."""
    return LawProfile(
        law_family=data["law_family"],
        jurisdiction=data["jurisdiction"],
        legal_instrument=data["legal_instrument"],
        citation_patterns=[re.compile(p, re.IGNORECASE) for p in data.get("citation_patterns", [])],
        provision_map={
            k: ProvisionRule(
                legal_topic=v["legal_topic"],
                legal_function=v["legal_function"],
                legal_instrument=v.get("legal_instrument"),
            )
            for k, v in data.get("provision_map", {}).items()
        },
        iri_keywords=data.get("iri_keywords", []),
        query_label_aliases=data.get("query_label_aliases", []),
        jurisdiction_aliases=data.get("jurisdiction_aliases", []),
        supersession_query_patterns=data.get("supersession_query_patterns", []),
        conflict_law_pairs=[tuple(p) for p in data.get("conflict_law_pairs", [])],  # type: ignore[misc]
        consent_article_numbers=set(data.get("consent_article_numbers", [])),
        document_law_id=data.get("document_law_id"),
        document_strong_patterns=[re.compile(p, re.IGNORECASE) for p in data.get("document_strong_patterns", [])],
        document_allowed_article_patterns=[
            re.compile(p, re.IGNORECASE) for p in data.get("document_allowed_article_patterns", [])
        ],
        document_stop_patterns=[re.compile(p, re.IGNORECASE) for p in data.get("document_stop_patterns", [])],
        default_lifecycle_status=data.get("default_lifecycle_status", "Active"),
        superseded_by_law_ids=list(data.get("superseded_by_law_ids", [])),
    )


def _load_user_profiles() -> list[LawProfile]:
    try:
        if not _CONFIG_PATH.exists():
            return []
        raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        return [_profile_from_dict(d) for d in raw if isinstance(d, dict)]
    except Exception:
        return []


_JURISDICTION_ALIAS_MAP: dict[str, str] = {}


def _rebuild_jurisdiction_alias_map() -> None:
    global _JURISDICTION_ALIAS_MAP
    _JURISDICTION_ALIAS_MAP = {
        alias.upper(): profile.jurisdiction
        for profile in LAW_PROFILES
        for alias in profile.jurisdiction_aliases
    }


def reload_profiles() -> None:
    """Re-read config/law_profiles.json and rebuild LAW_PROFILES in-place."""
    import sys
    user = _load_user_profiles()
    LAW_PROFILES.clear()
    LAW_PROFILES.extend(_BUILTIN_PROFILES)
    LAW_PROFILES.extend(user)
    _rebuild_jurisdiction_alias_map()
    oc = sys.modules.get("services.common.ontology_config")
    if oc is not None and hasattr(oc, "_build_jurisdiction_keywords"):
        oc.JURISDICTION_KEYWORDS = oc._build_jurisdiction_keywords()


# Load user profiles at import time so the module is immediately consistent.
reload_profiles()


_TOPIC_FUNCTION_KEYWORDS: list[tuple[re.Pattern[str], tuple[str, str]]] = [
    (re.compile(r"\bbreach|notification|notify|supervisory authority\b", re.IGNORECASE), ("DataBreach", "breach_notification")),
    (re.compile(r"\bconsent|authorization|lawful basis\b", re.IGNORECASE), ("Consent", "lawful_basis_or_authorization")),
    (re.compile(r"\bsecurity|safeguard|technical|administrative|physical\b", re.IGNORECASE), ("SecuritySafeguards", "security_safeguards")),
    (re.compile(r"\bdisclos|minimum necessary|protected health information|phi\b", re.IGNORECASE), ("HealthPrivacy", "privacy_disclosure")),
    (re.compile(r"\bcross-border|transfer outside|international transfer\b", re.IGNORECASE), ("CrossBorderTransfer", "transfer_outside_jurisdiction")),
]


def normalize_jurisdiction(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip().upper()
    return _JURISDICTION_ALIAS_MAP.get(text) or (text or None)


def _profile_from_hints(text: str, law_hint: Optional[str], jurisdiction_hint: Optional[str]) -> Optional[LawProfile]:
    haystack = " ".join(part for part in (law_hint or "", jurisdiction_hint or "", text[:2000]) if part).lower()
    normalized_jur = normalize_jurisdiction(jurisdiction_hint)
    normalized_law_hint = re.sub(r"[^a-z0-9]+", " ", (law_hint or "").lower())

    # Law-id hints come from ingestion and are more reliable than words inside
    # the provision body. HITECH provisions repeatedly mention HIPAA, so this
    # direct pass prevents public-law sections from being cited as fake CFR.
    for profile in LAW_PROFILES:
        family = profile.law_family.lower()
        if family and re.search(rf"\b{re.escape(family)}\b", normalized_law_hint):
            return profile

    def _word_match(word: str) -> bool:
        normalized_word = re.sub(r"[^a-z0-9]+", " ", word.lower()).strip()
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(normalized_word)}(?![a-z0-9])", haystack))

    # First pass: query_label_aliases — exact word match, highest specificity
    for profile in LAW_PROFILES:
        if any(_word_match(a.lower()) for a in profile.query_label_aliases):
            return profile
    # Second pass: jurisdiction_aliases — broader match
    for profile in LAW_PROFILES:
        if any(_word_match(a.lower()) for a in profile.jurisdiction_aliases):
            return profile
    if normalized_jur:
        for profile in LAW_PROFILES:
            if profile.jurisdiction == normalized_jur:
                return profile
    return None


def _base_section_number(number: str) -> str:
    return re.sub(r"\([^)]+\)$", "", (number or "").strip())


def _is_reliable_article_number_hint(profile: LawProfile, number: str | None) -> bool:
    candidate = (number or "").strip()
    if not candidate:
        return False
    if re.fullmatch(r"[a-z]", candidate, re.IGNORECASE):
        return False

    family = profile.law_family.upper()
    if family == "HIPAA":
        return bool(
            re.fullmatch(r"164\.\d{3}(?:\([a-z0-9]+\))*", candidate, re.IGNORECASE)
            or re.fullmatch(r"\d{1,5}(?:\([a-z0-9]+\))*", candidate, re.IGNORECASE)
        )
    if family == "HITECH":
        return bool(re.fullmatch(r"134(?:0[0-9]|1[0-1]|2[1-4])(?:\([a-z0-9]+\))*", candidate, re.IGNORECASE))
    return bool(re.fullmatch(r"\d{1,3}(?:\([a-z0-9]+\))*", candidate, re.IGNORECASE))


def _canonical_citation(profile: LawProfile, number: str) -> str:
    citation_number = _base_section_number(number) if profile.law_family == "HITECH" else number
    if profile.law_family == "HIPAA":
        if not re.match(r"^164\.\d{3}(?:\([a-z0-9]+\))?$", citation_number, re.IGNORECASE):
            return f"HIPAA Public Law Section {citation_number}"
        return f"45 CFR {citation_number}"
    if profile.law_family == "HITECH":
        return f"HITECH Section {citation_number}"
    return f"{profile.law_family} Article {citation_number}" if profile.law_family != "GDPR" else f"GDPR Article {citation_number}"


def _rule_for(profile: LawProfile, number: str) -> Optional[ProvisionRule]:
    if number in profile.provision_map:
        return profile.provision_map[number]
    base_number = _base_section_number(number)
    if base_number in profile.provision_map:
        return profile.provision_map[base_number]
    for pattern, rule in profile.section_prefix_rules:
        if pattern.match(number):
            return rule
    return None


def _topic_function_from_text(text: str) -> tuple[Optional[str], Optional[str]]:
    for pattern, values in _TOPIC_FUNCTION_KEYWORDS:
        if pattern.search(text or ""):
            return values
    return None, None


def classify_legal_metadata(
    *,
    title: str = "",
    text: str = "",
    source_uri: str | None = None,
    law_hint: str | None = None,
    jurisdiction_hint: str | None = None,
    article_number_hint: str | None = None,
    topic_hint: str | None = None,
    status_hint: str | None = None,
    llm_fallback: Callable[[dict[str, str | None]], LegalMetadata | dict[str, Any] | None] | None = None,
) -> LegalMetadata:
    content = "\n".join(part for part in (title, text, source_uri or "") if part)
    profile = _profile_from_hints(content, law_hint, jurisdiction_hint)
    number = (article_number_hint or "").strip() or None
    trusted_number_hint = (
        number if profile is not None and _is_reliable_article_number_hint(profile, number) else None
    )
    source = "fallback"
    confidence = 0.35

    if profile and trusted_number_hint:
        number = trusted_number_hint
        source = "profile_rule"
        confidence = 0.90

    if profile and not trusted_number_hint:
        for pattern in profile.citation_patterns:
            match = pattern.search(content)
            if match:
                number = match.group(1).strip()
                source = "profile_rule"
                confidence = 0.95
                break

    if profile is None:
        for candidate in LAW_PROFILES:
            for pattern in candidate.citation_patterns:
                match = pattern.search(content)
                if match:
                    profile = candidate
                    number = match.group(1).strip()
                    source = "regex"
                    confidence = 0.85
                    break
            if profile:
                break

    topic = topic_hint
    legal_function = None
    legal_instrument = None
    law_family = None
    jurisdiction = normalize_jurisdiction(jurisdiction_hint)

    if profile:
        law_family = profile.law_family
        jurisdiction = jurisdiction or profile.jurisdiction
        legal_instrument = profile.legal_instrument
        if number:
            rule = _rule_for(profile, number)
            if rule:
                topic = topic or rule.legal_topic
                legal_function = rule.legal_function
                legal_instrument = rule.legal_instrument or legal_instrument
                if confidence < 0.8:
                    confidence = 0.8
                    source = "profile_rule"

    inferred_topic, inferred_function = _topic_function_from_text(content)
    topic = topic or inferred_topic
    legal_function = legal_function or inferred_function

    canonical = _canonical_citation(profile, number) if profile and number else None
    metadata = LegalMetadata(
        canonical_citation=canonical,
        jurisdiction=jurisdiction,
        law_family=law_family,
        legal_instrument=legal_instrument,
        article_or_section_number=number,
        legal_topic=topic,
        legal_function=legal_function,
        lifecycle_status=status_hint,
        metadata_confidence=confidence if (profile or topic or legal_function) else 0.0,
        metadata_source=source if (profile or topic or legal_function) else None,
    )
    if llm_fallback is not None and metadata.metadata_confidence < 0.70:
        fallback_metadata = _call_llm_fallback(
            llm_fallback,
            {
                "title": title,
                "text": text[:4000],
                "source_uri": source_uri,
                "law_hint": law_hint,
                "jurisdiction_hint": jurisdiction_hint,
                "article_number_hint": article_number_hint,
                "topic_hint": topic_hint,
                "status_hint": status_hint,
            },
        )
        if fallback_metadata is not None:
            metadata = _merge_low_confidence_llm_metadata(metadata, fallback_metadata)
    return metadata


def _call_llm_fallback(
    fallback: Callable[[dict[str, str | None]], LegalMetadata | dict[str, Any] | None],
    payload: dict[str, str | None],
) -> Optional[LegalMetadata]:
    try:
        raw = fallback(payload)
    except Exception:
        return None
    if raw is None:
        return None
    try:
        if isinstance(raw, LegalMetadata):
            return raw
        if isinstance(raw, dict):
            return LegalMetadata.model_validate(raw)
    except Exception:
        return None
    return None


def _merge_low_confidence_llm_metadata(base: LegalMetadata, fallback: LegalMetadata) -> LegalMetadata:
    payload = base.model_dump(mode="json")
    fallback_payload = fallback.model_dump(mode="json")
    for field_name, value in fallback_payload.items():
        if value in (None, "", 0.0):
            continue
        if not payload.get(field_name):
            payload[field_name] = value
    payload["metadata_confidence"] = min(
        max(float(base.metadata_confidence or 0.0), float(fallback.metadata_confidence or 0.0)),
        0.65,
    )
    payload["metadata_source"] = "llm_fallback"
    return LegalMetadata.model_validate(payload)


def metadata_from_payload(payload: dict) -> LegalMetadata:
    return LegalMetadata(
        canonical_citation=payload.get("canonical_citation"),
        jurisdiction=normalize_jurisdiction(payload.get("metadata_jurisdiction") or payload.get("jurisdiction")),
        law_family=payload.get("law_family"),
        legal_instrument=payload.get("legal_instrument"),
        article_or_section_number=payload.get("article_or_section_number") or payload.get("article_number"),
        legal_topic=payload.get("legal_topic") or payload.get("topic"),
        legal_function=payload.get("legal_function"),
        lifecycle_status=payload.get("lifecycle_status") or payload.get("status"),
        metadata_confidence=float(payload.get("metadata_confidence") or 0.0),
        metadata_source=payload.get("metadata_source"),
    )


def citation_jurisdiction(metadata: LegalMetadata, fallback_iri: str = "") -> Optional[str]:
    if metadata.jurisdiction:
        return normalize_jurisdiction(metadata.jurisdiction)
    profile = _profile_from_hints(fallback_iri, fallback_iri, None)
    return normalize_jurisdiction(profile.jurisdiction) if profile else None


__all__ = [
    "LAW_PROFILES",
    "LawProfile",
    "ProvisionRule",
    "citation_jurisdiction",
    "classify_legal_metadata",
    "metadata_from_payload",
    "normalize_jurisdiction",
    "reload_profiles",
]
