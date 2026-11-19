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


def test_extract_handles_unknown_law_section_headings() -> None:
    text = (
        "Cybersecurity Compliance Act\n"
        "SECTION 12. Incident reporting.\n"
        "A regulated entity shall report material incidents within 72 hours.\n"
        "Sec. 13. Records.\n"
        "A regulated entity shall maintain compliance records.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint=None, law_id="CYBER_ACT")

    assert len(laws) == 1
    assert laws[0].country_code == "UNK"
    assert laws[0].law_id == "CYBER_ACT"
    assert [a.article_number for a in laws[0].articles] == ["12", "13"]
    assert laws[0].articles[0].title.startswith("SECTION 12")
    assert "72 hours" in laws[0].articles[0].text


def test_extract_skips_table_of_contents_section_entries() -> None:
    text = (
        "PUBLIC LAW 104-191\n"
        "TABLE OF CONTENTS\n"
        "Sec. 101. Through the Employee Retirement Income Security Act.\n"
        "Sec. 102. Limitations on preexisting condition exclusions.\n"
        "Sec. 103. Guaranteed renewability in multiemployer plans.\n"
        "TITLE I - HEALTH CARE ACCESS\n"
        "SEC. 101. Portability of health coverage.\n"
        "(a) IN GENERAL.--The Act is amended to improve portability of health coverage.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="US_HIPAA", law_id="HIPAA_1996")

    assert len(laws) == 1
    assert [article.article_number for article in laws[0].articles] == ["101"]
    article = laws[0].articles[0]
    assert article.title.startswith("TITLE I")
    assert "IN GENERAL" in article.text
    assert "Sec. 102" not in article.text


def test_extract_skips_wrapped_article_cross_references() -> None:
    text = (
        "REGULATION (EU) 2016/679\n"
        "Article 32 Security of processing\n"
        "The controller shall implement appropriate measures.\n"
        "The Board may issue guidance pursuant to Article 33\n"
        "(1) and (2) and for the particular circumstances in which a controller "
        "is required to notify a personal data breach.\n"
        "Article 33 Notification of a personal data breach to the supervisory authority\n"
        "1. In the case of a personal data breach, the controller shall notify "
        "the supervisory authority without undue delay.\n"
        "Article 34, as well as Article 5 in so far as its provisions correspond to rights.\n"
        "Article 34 Communication of a personal data breach to the data subject\n"
        "1. When the personal data breach is likely to result in a high risk, "
        "the controller shall communicate the breach to the data subject.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="EU", law_id="GDPR")
    articles = {article.article_number: article for article in laws[0].articles}

    assert set(articles) == {"32", "33", "34"}
    assert articles["33"].title.startswith("Article 33 - Notification")
    assert "supervisory authority without undue delay" in articles["33"].text
    assert articles["34"].title.startswith("Article 34 - Communication")


def test_extract_skips_lowercase_roman_word_fragments() -> None:
    text = (
        "REGULATION (EU) 2016/679\n"
        "Article 40 Codes of conduct\n"
        "Controllers may use approved codes of conduct.\n"
        "Article m ay also be adhered to by controllers outside the Union.\n"
        "Article 41 Monitoring of approved codes of conduct\n"
        "The monitoring body shall have appropriate expertise.\n"
    )

    laws = extract_laws_and_articles(text, jurisdiction_hint="EU", law_id="GDPR")

    assert [article.article_number for article in laws[0].articles] == ["40", "41"]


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
