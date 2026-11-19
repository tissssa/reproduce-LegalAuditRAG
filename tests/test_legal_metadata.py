from __future__ import annotations

from pathlib import Path

from rdflib import Namespace

from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw
from services.common.ingestion_rdf import build_law_graph
from services.common.models import LegalMetadata
from services.common.legal_metadata import classify_legal_metadata, metadata_from_payload
from services.common.ontology_indexer import (
    build_vector_upsert_payloads,
    extract_article_chunks_from_ontology,
)


EX = Namespace("http://example.org/legalauditor#")


def test_classifier_uses_gdpr_profile_rule() -> None:
    metadata = classify_legal_metadata(
        title="Article 33 - Notification of a personal data breach",
        text="The controller shall notify the supervisory authority of a personal data breach.",
        law_hint="GDPR",
        jurisdiction_hint="EU",
    )

    assert metadata.canonical_citation == "GDPR Article 33"
    assert metadata.jurisdiction == "EU"
    assert metadata.law_family == "GDPR"
    assert metadata.legal_topic == "DataBreach"
    assert metadata.legal_function == "breach_notification_authority"
    assert metadata.metadata_confidence >= 0.9
    assert metadata.metadata_source == "profile_rule"


def test_classifier_uses_hipaa_cfr_profile_rule() -> None:
    metadata = classify_legal_metadata(
        title="45 CFR 164.312 Technical safeguards",
        text="A covered entity must implement technical safeguards for electronic PHI.",
        law_hint="HIPAA",
        jurisdiction_hint="US",
    )

    assert metadata.canonical_citation == "45 CFR 164.312"
    assert metadata.jurisdiction == "US_HIPAA"
    assert metadata.legal_instrument == "HIPAA Security Rule"
    assert metadata.legal_topic == "SecuritySafeguards"
    assert metadata.legal_function == "technical_safeguards"


def test_classifier_keeps_hipaa_cfr_article_hint_over_body_references() -> None:
    metadata = classify_legal_metadata(
        title="Section 164.308 Administrative safeguards",
        text=(
            "A covered entity or business associate must implement policies and procedures. "
            "Related transition text later references 45 CFR 164.534."
        ),
        law_hint="HIPAA_CFR_164",
        jurisdiction_hint="US_HIPAA",
        article_number_hint="164.308",
    )

    assert metadata.article_or_section_number == "164.308"
    assert metadata.canonical_citation == "45 CFR 164.308"
    assert metadata.canonical_citation != "45 CFR 164.534"
    assert metadata.legal_function == "administrative_safeguards"


def test_classifier_does_not_emit_fake_cfr_for_hipaa_public_law_section() -> None:
    metadata = classify_legal_metadata(
        title="SECTION 101. Improved portability through limitation on preexisting condition exclusions.",
        text="Public Law 104-191 amended group health plan portability provisions.",
        law_hint="HIPAA_1996",
        jurisdiction_hint="US_HIPAA",
        article_number_hint="101",
    )

    assert metadata.law_family == "HIPAA"
    assert metadata.canonical_citation == "HIPAA Public Law Section 101"
    assert metadata.canonical_citation != "45 CFR 101"


def test_hitech_law_hint_prevents_fake_cfr_citation() -> None:
    metadata = classify_legal_metadata(
        title="SEC. 13404. Application of privacy provisions and penalties",
        text="Business associates shall comply with HITECH privacy provisions.",
        law_hint="HITECH_2009",
        jurisdiction_hint="US_HIPAA",
        article_number_hint="13404",
    )

    assert metadata.law_family == "HITECH"
    assert metadata.canonical_citation == "HITECH Section 13404"
    assert metadata.legal_function == "business_associate_privacy"


def test_metadata_from_payload_round_trips_vector_fields() -> None:
    metadata = metadata_from_payload(
        {
            "canonical_citation": "HITECH Section 13402",
            "metadata_jurisdiction": "US",
            "law_family": "HITECH",
            "legal_instrument": "HITECH Act",
            "article_or_section_number": "13402",
            "legal_topic": "DataBreach",
            "legal_function": "breach_notification",
            "lifecycle_status": "Active",
            "metadata_confidence": 0.95,
            "metadata_source": "profile_rule",
        }
    )

    assert metadata.jurisdiction == "US_HIPAA"
    assert metadata.canonical_citation == "HITECH Section 13402"
    assert metadata.legal_function == "breach_notification"
    assert metadata.metadata_confidence == 0.95


def test_classifier_optional_llm_fallback_is_capped_low_confidence() -> None:
    metadata = classify_legal_metadata(
        title="Unknown provision",
        text="A controller has an unusual specialized duty.",
        llm_fallback=lambda payload: LegalMetadata(
            legal_topic="SpecializedDuty",
            legal_function="specialized_compliance",
            metadata_confidence=0.99,
            metadata_source="llm",
        ),
    )

    assert metadata.legal_topic == "SpecializedDuty"
    assert metadata.legal_function == "specialized_compliance"
    assert metadata.metadata_source == "llm_fallback"
    assert metadata.metadata_confidence == 0.65


def test_ingestion_rdf_writes_metadata_triples() -> None:
    law = ExtractedLaw(
        country_code="EU",
        law_id="GDPR",
        title="General Data Protection Regulation",
        articles=[
            ExtractedArticle(
                country_code="EU",
                law_id="GDPR",
                article_number="33",
                title="Article 33 - Notification of a personal data breach",
                text="The controller shall notify the supervisory authority of a personal data breach.",
                topics=["DataBreach"],
            )
        ],
    )

    graph = build_law_graph([law])
    article = EX.Article_EU_GDPR_33

    assert str(graph.value(article, EX.hasCanonicalCitation)) == "GDPR Article 33"
    assert str(graph.value(article, EX.hasLawFamily)) == "GDPR"
    assert str(graph.value(article, EX.hasLegalFunction)) == "breach_notification_authority"
    assert str(graph.value(article, EX.hasJurisdiction)) == "EU"
    assert float(str(graph.value(article, EX.hasMetadataConfidence))) >= 0.9


def test_ontology_indexer_preserves_metadata_in_vector_payload(tmp_path: Path) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HITECH_2009",
        title="HITECH Act",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="13402",
                title="HITECH Section 13402 - Notification in the case of breach",
                text="A covered entity shall notify each individual after breach of unsecured PHI.",
                topics=["DataBreach"],
            )
        ],
    )
    graph = build_law_graph([law])
    ontology_path = tmp_path / "ontology.ttl"
    graph.serialize(destination=str(ontology_path), format="turtle")

    chunks = extract_article_chunks_from_ontology(ontology_path)
    payloads = build_vector_upsert_payloads(chunks)

    assert payloads
    payload = payloads[0]["payload"]
    assert payload["canonical_citation"] == "HITECH Section 13402"
    assert payload["metadata_jurisdiction"] == "US_HIPAA"
    assert payload["law_family"] == "HITECH"
    assert payload["legal_topic"] == "DataBreach"
    assert payload["legal_function"] == "breach_notification"
    assert payload["lifecycle_status"] == "Active"
