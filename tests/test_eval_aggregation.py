from __future__ import annotations

import io

import pytest

from scripts import run_hipaa_gdpr_eval_modes
from scripts.run_hipaa_gdpr_eval_modes import (
    _citation_rate,
    _collect_environment,
    _conditional_rate,
    _violation_rate,
)
from scripts.run_local_eval import (
    _citation_correctness_rate,
    _conditional_rate as _local_conditional_rate,
)


def test_false_allow_and_block_rates_use_their_expected_class() -> None:
    values = [0, 1, 1, 0]
    expected_allowed = [0, 0, 1, 1]

    assert _local_conditional_rate(values, expected_allowed, 0) == 0.5
    assert _local_conditional_rate(values, expected_allowed, 1) == 0.5
    assert _conditional_rate(
        [
            {"false_allow": "0", "expected_allowed": "0"},
            {"false_allow": "1", "expected_allowed": "0"},
            {"false_allow": "1", "expected_allowed": "1"},
            {"false_allow": "0", "expected_allowed": "1"},
        ],
        "false_allow",
        0,
    ) == 0.5
    assert _conditional_rate(
        [{"false_allow": "0", "expected_allowed": "1"}],
        "false_allow",
        0,
    ) is None


def test_citation_rate_excludes_blocked_and_no_citation_queries() -> None:
    scores = [1, 1, 0]
    expected_allowed = [0, 1, 1]
    gold_citations = ["[]", '["law:1"]', "[]"]
    rows = [
        {
            "citation_strict_correct": "1",
            "expected_allowed": "0",
            "gold_citations_json": "[]",
        },
        {
            "citation_strict_correct": "1",
            "expected_allowed": "1",
            "gold_citations_json": '["law:1"]',
        },
        {
            "citation_strict_correct": "0",
            "expected_allowed": "1",
            "gold_citations_json": "[]",
        },
    ]

    assert (
        _citation_correctness_rate(scores, expected_allowed, gold_citations)
        == 1.0
    )
    assert _citation_rate(rows, "citation_strict_correct") == 1.0
    assert _citation_rate([rows[0]], "citation_strict_correct") is None


def test_ontology_violation_rate_is_binary_per_query() -> None:
    rows = [
        {"ontology_constraint_violations": "0"},
        {"ontology_constraint_violations": "2"},
        {"ontology_constraint_violations": "1"},
    ]

    assert _violation_rate(rows, "ontology_constraint_violations") == pytest.approx(
        2 / 3
    )


def test_environment_manifest_records_llm_identity_without_service_url(
    monkeypatch,
) -> None:
    response = io.BytesIO(
        b'{"provider":"ollama","model":"test-model","base_url":"http://secret-host"}'
    )

    def fake_urlopen(url: str, *, timeout: float) -> io.BytesIO:
        assert url == "http://localhost:8004/health"
        assert timeout == 3.0
        return response

    monkeypatch.setattr(
        run_hipaa_gdpr_eval_modes.urllib.request,
        "urlopen",
        fake_urlopen,
    )

    environment = _collect_environment("http://localhost:8004/health")

    assert environment["llm"] == {
        "status": "ok",
        "provider": "ollama",
        "model": "test-model",
    }
