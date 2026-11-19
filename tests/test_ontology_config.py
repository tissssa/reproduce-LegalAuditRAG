from __future__ import annotations

from services.common.ontology_config import (
    JURISDICTION_KEYWORDS,
    TOPIC_KEYWORDS,
    article_iri,
    law_iri,
)


def test_topic_keywords_contain_expected_mappings() -> None:
    assert TOPIC_KEYWORDS["data privacy"] == "DataPrivacy"
    assert TOPIC_KEYWORDS["cross-border"] == "CrossBorderTransfer"


def test_jurisdiction_keywords_contain_expected_mappings() -> None:
    assert JURISDICTION_KEYWORDS["ksa"] == "KSA"
    assert JURISDICTION_KEYWORDS["gdpr"] == "EU"
    assert JURISDICTION_KEYWORDS["hipaa"] == "US_HIPAA"


def test_law_and_article_iri_naming_conventions() -> None:
    law = law_iri("KSA", "2023_PDPL")
    article = article_iri("KSA", "2023_PDPL", "12")

    assert law.endswith("Law_KSA_2023_PDPL")
    assert article.endswith("Article_KSA_2023_PDPL_12")

