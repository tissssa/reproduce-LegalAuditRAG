from __future__ import annotations

from services import ingestion_service
from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw


def test_ingestion_chunk_enrichment_adds_legal_metadata() -> None:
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
                text="A covered entity shall notify individuals after a breach of unsecured PHI.",
                topics=["DataBreach"],
            )
        ],
    )

    chunks = ingestion_service._build_chunks_from_laws([law])

    assert chunks
    metadata = chunks[0]["legal_metadata"]
    assert metadata["canonical_citation"] == "HITECH Section 13402"
    assert metadata["jurisdiction"] == "US_HIPAA"
    assert metadata["law_family"] == "HITECH"
    assert metadata["legal_topic"] == "DataBreach"
    assert metadata["legal_function"] == "breach_notification"


def test_hitech_ingestion_scope_drops_unrelated_arra_sections() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HITECH_2009",
        title="HITECH Act",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="13401",
                title="SEC. 13401. Business associates",
                text="Sections 164.308, 164.310, 164.312, and 164.316 apply to business associates.",
                topics=["SecuritySafeguards"],
            ),
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="14001",
                title="SEC. 14001. Allocations",
                text="TITLE XIV State Fiscal Stabilization Fund.",
                topics=[],
            ),
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="m",
                title="Line-wrap artifact",
                text="not a section",
                topics=[],
            ),
        ],
    )

    cleaned = ingestion_service._prepare_extracted_laws_for_ingestion([law], "")

    assert len(cleaned) == 1
    assert [article.article_number for article in cleaned[0].articles] == ["13401"]
