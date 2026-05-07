from __future__ import annotations

from services.common.ingestion_extraction import (
    detect_jurisdiction,
    detect_topics,
    extract_laws_and_articles,
)


def test_detect_jurisdiction_prefers_hint() -> None:
    text = "This document mentions the European Union and GDPR."
    code = detect_jurisdiction(text, hint="KSA")
    assert code == "KSA"


def test_detect_jurisdiction_from_text_when_no_hint() -> None:
    text = "This regulation is aligned with the European Union GDPR framework."
    code = detect_jurisdiction(text, hint=None)
    assert code == "EU"


def test_detect_topics_collects_multiple_codes() -> None:
    text = "This law concerns personal data and cross-border transfer of data."
    topics = detect_topics(text)
    assert "DataPrivacy" in topics
    assert "CrossBorderTransfer" in topics


def test_extract_laws_and_articles_splits_articles_and_assigns_topics() -> None:
    text = (
        "Personal Data Protection Law (KSA)\n"
        "Article 1 General provisions on personal data and privacy.\n"
        "Article 2 Rules for international transfer and cross-border data sharing.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="KSA", law_id="PDPL")
    assert len(laws) == 1

    law = laws[0]
    assert law.country_code == "KSA"
    assert law.law_id == "PDPL"
    assert len(law.articles) == 2

    numbers = {a.article_number for a in law.articles}
    assert numbers == {"1", "2"}

    topics_by_number = {a.article_number: set(a.topics) for a in law.articles}
    assert "DataPrivacy" in topics_by_number["1"]
    assert "CrossBorderTransfer" in topics_by_number["2"]


def test_extract_handles_eu_gdpr_style_headings() -> None:
    text = (
        "General Data Protection Regulation (EU GDPR)\n"
        "Art. 1 Subject-matter and objectives\n"
        "This Regulation lays down rules on the protection of natural persons "
        "with regard to the processing of personal data.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint=None, law_id="GDPR")
    assert len(laws) == 1

    law = laws[0]
    # Jurisdiction inferred from text (EU / GDPR keywords).
    assert law.country_code == "EU"
    assert law.law_id == "GDPR"
    assert len(law.articles) == 1

    article = law.articles[0]
    assert article.article_number == "1"
    # Heading should be used as title.
    assert article.title.lower().startswith("art. 1")
    # Personal data should map to DataPrivacy.
    assert "DataPrivacy" in article.topics


def test_extract_handles_us_section_style_headings() -> None:
    text = (
        "HIPAA Privacy Rule (US)\n"
        "Section 1 General HIPAA privacy requirements\n"
        "This section describes how protected health information may be used "
        "and disclosed.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint=None, law_id="HIPAA")
    assert len(laws) == 1

    law = laws[0]
    # Jurisdiction inferred from HIPAA keyword.
    assert law.country_code == "US_HIPAA"
    assert law.law_id == "HIPAA"
    assert len(law.articles) == 1

    article = law.articles[0]
    assert article.article_number == "1"
    assert article.title.lower().startswith("section 1")


def test_extract_does_not_treat_words_as_section_numbers() -> None:
    text = (
        "HITECH Act\n"
        "Section 13402 Notification in the case of breach.\n"
        "A covered entity shall notify each individual.\n"
        "This section shall apply to unsecured protected health information.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="US_HIPAA", law_id="HITECH_2009")

    assert len(laws) == 1
    assert [a.article_number for a in laws[0].articles] == ["13402"]


def test_extract_handles_subsection_number_suffix() -> None:
    text = (
        "HITECH Act\n"
        "Section 13402(h) Timeliness of notification.\n"
        "Notification shall be made without unreasonable delay.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="US_HIPAA", law_id="HITECH_2009")

    assert len(laws) == 1
    assert laws[0].articles[0].article_number == "13402(h)"


def test_extract_uses_prefix_line_as_law_title() -> None:
    # PDPL-style text where the first line is the law title,
    # followed by article headings.
    text = (
        "Personal Data Protection Law\n"
        "Article 1 For the purpose of implementing this Law...\n"
        "Article 2 The Law applies to...\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="KSA", law_id="PDPL")
    assert len(laws) == 1

    law = laws[0]
    assert law.title == "Personal Data Protection Law"
    numbers = [a.article_number for a in law.articles]
    assert numbers == ["1", "2"]


def test_extract_handles_cr_only_newlines_for_articles() -> None:
    # Some source files use CR-only newlines (\r); ensure article splitting works.
    text = (
        "Personal Data Protection Law\r"
        "Article 1 First article text.\r"
        "Article 2 Second article text.\r"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="KSA", law_id="PDPL")
    assert len(laws) == 1

    law = laws[0]
    assert law.title == "Personal Data Protection Law"
    numbers = [a.article_number for a in law.articles]
    assert numbers == ["1", "2"]
