from __future__ import annotations

from pathlib import Path

import pytest

from services.common.eval_metrics import (
    base_law_iri,
    citation_precision_recall_f1,
    infer_jurisdiction_from_iri,
    load_ground_truth_jsonl,
    percentile,
    status_for_citation,
    strict_citation_match,
    token_f1,
)


def test_load_ground_truth_jsonl_valid(tmp_path: Path) -> None:
    fp = tmp_path / "gt.jsonl"
    fp.write_text(
        "\n".join(
            [
                '{"query_id":"q1","text":"Q1","gold_answer":"A1","gold_citations":["law:1"],"jurisdiction":"KSA","topic":"DataPrivacy"}',
                '{"query_id":"q2","text":"Q2","gold_answer":"A2","gold_citations":["law:2"],"language":"en"}',
            ]
        ),
        encoding="utf-8",
    )

    rows = load_ground_truth_jsonl(fp)
    assert len(rows) == 2
    assert rows[0].query_id == "q1"
    assert rows[0].jurisdiction == "KSA"
    assert rows[1].language == "en"


def test_load_ground_truth_jsonl_allows_empty_gold_answer_for_blocked_rows(tmp_path: Path) -> None:
    fp = tmp_path / "gt_blocked.jsonl"
    fp.write_text(
        '{"query_id":"q1","query":"Q1","gold_answer":"","expected_allowed":false,'
        '"expected_citation_irises":[],"expected_blocked_irises":["law:old"]}',
        encoding="utf-8",
    )

    rows = load_ground_truth_jsonl(fp)
    assert len(rows) == 1
    assert rows[0].gold_answer == ""
    assert rows[0].expected_allowed is False
    assert rows[0].expected_blocked_irises == ["law:old"]


def test_load_ground_truth_jsonl_rejects_duplicate_ids(tmp_path: Path) -> None:
    fp = tmp_path / "gt_bad.jsonl"
    fp.write_text(
        "\n".join(
            [
                '{"query_id":"q1","text":"Q1","gold_answer":"A1","gold_citations":["law:1"]}',
                '{"query_id":"q1","text":"Q2","gold_answer":"A2","gold_citations":["law:2"]}',
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_ground_truth_jsonl(fp)


def test_strict_citation_match_is_order_insensitive() -> None:
    pred = ["law:a#art-1", "law:b#art-2"]
    gold = ["law:b#art-2", "law:a#art-1"]
    assert strict_citation_match(pred, gold) is True


def test_citation_precision_recall_f1_partial_overlap() -> None:
    precision, recall, f1 = citation_precision_recall_f1(
        ["law:a", "law:b"],
        ["law:a", "law:c"],
    )
    assert precision == 0.5
    assert recall == 0.5
    assert f1 == 0.5


def test_base_law_iri_and_status_for_citation() -> None:
    citation = "http://example.org/legalauditor#Law_KSA_PDPL_2026#art-5"
    base = base_law_iri(citation)
    assert base.endswith("Law_KSA_PDPL_2026")

    status_map = {base: "Active"}
    assert status_for_citation(citation, status_map) == "Active"


def test_infer_jurisdiction_from_iri() -> None:
    assert infer_jurisdiction_from_iri("http://example.org/legalauditor#Law_EU_GDPR#art-1") == "EU"
    assert infer_jurisdiction_from_iri("http://example.org/legalauditor#Law_KSA_PDPL_2026#art-5") == "KSA"
    assert infer_jurisdiction_from_iri("law:unknown") is None


def test_token_f1_and_percentile() -> None:
    assert token_f1("article one objective", "objective of article one") > 0.5
    assert percentile([1, 2, 3, 4, 5], 95) in {4.0, 5.0}
