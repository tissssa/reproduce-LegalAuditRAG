from __future__ import annotations

from services.common.eval_metrics import (
    citation_family,
    citation_family_correct,
    comparison_coverage_correct,
    infer_legal_function_from_text,
    legal_function_correct,
)


def test_citation_family_correct_accepts_family_level_match() -> None:
    predicted = ["http://example.org/legalauditor#Law_EU_GDPR#art-33"]
    expected = ["http://example.org/legalauditor#Law_EU_GDPR"]

    assert citation_family(predicted[0]) == "GDPR"
    assert citation_family_correct(predicted, expected)


def test_comparison_coverage_requires_all_expected_jurisdictions() -> None:
    predicted = [
        "http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009#art-13402",
        "http://example.org/legalauditor#Law_EU_GDPR#art-33",
    ]

    assert comparison_coverage_correct(predicted, ["US_HIPAA", "EU"])
    assert not comparison_coverage_correct(predicted[:1], ["US_HIPAA", "EU"])


def test_legal_function_inference_and_scoring() -> None:
    expected = infer_legal_function_from_text("What breach notification is required?", "DataBreach")

    assert expected == "breach_notification"
    assert legal_function_correct("The rule requires breach notice to the authority.", expected)
    assert not legal_function_correct("The rule concerns unrelated retention periods.", expected)
