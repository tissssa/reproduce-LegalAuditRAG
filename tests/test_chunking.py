from __future__ import annotations

from services.common.chunking import (
    CHUNK_MAX_TOKENS,
    CHUNK_MIN_TOKENS,
    build_hierarchical_article_chunks,
)


def test_hierarchical_chunking_includes_article_and_subchunks() -> None:
    text = (
        "This law requires controllers to implement strong organizational and technical safeguards. "
        * 120
    )
    chunks = build_hierarchical_article_chunks(
        law_iri="http://example.org/legalauditor#Law_KSA_PDPL_2026",
        article_number="19",
        article_title="Article 19 - Security Measures",
        article_text=text,
        topic="DataPrivacy",
        jurisdiction="KSA",
        status="Active",
    )

    assert len(chunks) >= 2
    assert chunks[0]["id"].endswith("#art-19")
    assert chunks[0]["paragraph_idx"] == 0

    subchunks = chunks[1:]
    assert all(int(c["paragraph_idx"]) >= 1 for c in subchunks)
    assert all(str(c["text"]).startswith("Article 19 - Security Measures") for c in subchunks)


def test_hierarchical_subchunks_target_token_window() -> None:
    text = (
        "The controller shall preserve confidentiality, integrity and availability of personal data "
        "and shall maintain records of processing activities in a secure format. "
        * 140
    )
    chunks = build_hierarchical_article_chunks(
        law_iri="http://example.org/legalauditor#Law_KSA_PDPL_2026",
        article_number="20",
        article_title="Article 20 - Security Controls",
        article_text=text,
        topic="DataPrivacy",
        jurisdiction="KSA",
        status="Active",
    )
    subchunks = chunks[1:]
    assert subchunks

    token_counts = [len(str(c["text"]).split()) for c in subchunks]
    # Heading adds a small fixed overhead; keep within an expected band.
    assert all(count <= CHUNK_MAX_TOKENS + 10 for count in token_counts)
    assert any(count >= CHUNK_MIN_TOKENS for count in token_counts)
