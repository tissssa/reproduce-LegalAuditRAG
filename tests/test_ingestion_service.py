from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException

from services import ingestion_service
from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw


@pytest.fixture(autouse=True)
def _isolate_ontology_file(monkeypatch, tmp_path: Path) -> None:
    ontology_copy = tmp_path / "LegalRuleOntology.ttl"
    shutil.copy2(Path("LegalRuleOntology.ttl"), ontology_copy)
    monkeypatch.setenv("ONTOLOGY_FILE", str(ontology_copy))
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    monkeypatch.setattr(ingestion_service, "DOCS_DIR", docs_dir)
    docs_index_path = tmp_path / "docs_index" / "index.json"
    docs_index_path.parent.mkdir()
    monkeypatch.setattr(ingestion_service, "DOCS_INDEX_PATH", docs_index_path)


def test_health_endpoint_reports_ingestion_flow() -> None:
    client = TestClient(ingestion_service.app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "ontology_file" in data
    assert data["ontology_is_source_of_truth"] is True


def test_upload_and_preview_roundtrip(monkeypatch) -> None:
    client = TestClient(ingestion_service.app)

    files = {"file": ("sample.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    data = {"jurisdiction_hint": "KSA", "language": "en"}
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Sample legal text for ingestion.",
    )

    resp_upload = client.post("/upload", files=files, data=data)
    assert resp_upload.status_code == 200
    upload_data = resp_upload.json()

    session_id = upload_data["session_id"]
    assert upload_data["text"] == "Sample legal text for ingestion."
    assert upload_data["jurisdiction_hint"] == "KSA"

    resp_preview = client.get(f"/preview/{session_id}")
    assert resp_preview.status_code == 200
    preview_data = resp_preview.json()
    assert preview_data["session_id"] == session_id
    assert preview_data["text"] == "Sample legal text for ingestion."


def test_pdf_extraction_falls_back_to_pypdf(monkeypatch) -> None:
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_docling",
        lambda raw_bytes, filename: (_ for _ in ()).throw(RuntimeError("hub unavailable")),
    )
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_pypdf",
        lambda raw_bytes: "HIPAA extracted text",
    )

    assert ingestion_service._extract_pdf_text(b"%PDF-1.4", "hipaa.pdf") == "HIPAA extracted text"


def test_pdf_extraction_rejects_cid_glyph_output(monkeypatch) -> None:
    cid_text = "(cid:80)(cid:85)(cid:66)(cid:76)(cid:73)(cid:67)" * 40

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_pdfplumber",
        lambda raw_bytes: cid_text,
    )
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_pypdf",
        lambda raw_bytes: cid_text,
    )
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_docling",
        lambda raw_bytes, filename: cid_text,
    )

    try:
        ingestion_service._extract_pdf_text(b"%PDF-1.4", "encoded.pdf")
    except RuntimeError as exc:
        assert "CID glyph codes" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("CID glyph extraction should fail")


def test_pdf_extraction_falls_back_after_cid_glyph_output(monkeypatch) -> None:
    cid_text = "(cid:80)(cid:85)(cid:66)(cid:76)(cid:73)(cid:67)" * 40

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_pdfplumber",
        lambda raw_bytes: cid_text,
    )
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text_with_pypdf",
        lambda raw_bytes: "PUBLIC LAW 104-191\nSECTION 1. Short title.",
    )

    assert "SECTION 1" in ingestion_service._extract_pdf_text(b"%PDF-1.4", "hipaa.pdf")


def test_derive_law_id_prefers_hitech_before_generic_hipaa() -> None:
    req = ingestion_service.UploadRequest(
        text=(
            "The HITECH Act applies HIPAA privacy and security law. "
            "Sec. 13402 requires breach notification."
        ),
        jurisdiction_hint="US_HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hitech_2009.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HITECH_2009"


def test_derive_law_id_uses_explicit_law_family_hint_for_hitech() -> None:
    req = ingestion_service.UploadRequest(
        text="This document amends HIPAA privacy and security provisions.",
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HITECH",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa2009.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HITECH_2009"


def test_derive_law_id_keeps_hitech_hint_despite_cfr_cross_references() -> None:
    req = ingestion_service.UploadRequest(
        text=(
            "H.R.1—145 (4) DISCLOSE.—The terms disclose and disclosure have the "
            "meaning given the term disclosure in section 160.103 of title 45, "
            "Code of Federal Regulations. (5) ELECTRONIC HEALTH RECORD.—The term "
            "electronic health record means an electronic record of health-related "
            "information on an individual. References include section 164.502(b)."
        ),
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HITECH",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa2009_20260516T211543Z.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HITECH_2009"


def test_derive_law_id_routes_custom_profile_without_code_change() -> None:
    profile = ingestion_service._profile_from_dict(
        {
            "law_family": "TESTLAW",
            "jurisdiction": "TEST_JURIS",
            "legal_instrument": "Test Data Protection Act",
            "citation_patterns": [r"\bTDPA\s+Section\s+(\d+)\b"],
            "query_label_aliases": ["TDPA", "Test Data Protection Act"],
            "jurisdiction_aliases": ["TEST_JURIS"],
            "document_law_id": "TESTLAW_2026",
            "document_strong_patterns": [r"Test Data Protection Act"],
            "document_allowed_article_patterns": [r"^\d+$"],
            "default_lifecycle_status": "Active",
        }
    )
    ingestion_service.LAW_PROFILES.append(profile)
    try:
        req = ingestion_service.UploadRequest(
            text="Test Data Protection Act. TDPA Section 12 requires safeguards.",
            jurisdiction_hint="TEST_JURIS",
            language="en",
            file_path="/app/data/docs/test_data_protection_act.txt",
        )

        assert ingestion_service._derive_law_id_for_session("s1", req) == "TESTLAW_2026"

        law = ExtractedLaw(
            country_code="TEST_JURIS",
            law_id="TESTLAW_2026",
            title="Test Data Protection Act",
            articles=[
                ExtractedArticle("TEST_JURIS", "TESTLAW_2026", "12", "TDPA Section 12", "Valid.", []),
                ExtractedArticle("TEST_JURIS", "TESTLAW_2026", "x", "TDPA Section x", "Invalid.", []),
            ],
        )
        filtered = ingestion_service._filter_articles_for_ingestion_scope([law])
        assert [article.article_number for article in filtered[0].articles] == ["12"]
    finally:
        ingestion_service.LAW_PROFILES.remove(profile)


def test_derive_law_id_uses_hipaa_cfr_id_for_active_part_164_source() -> None:
    req = ingestion_service.UploadRequest(
        text="45 CFR 164.312 Technical safeguards are part of the HIPAA Security Rule.",
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa_security_rule_164.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_CFR_164"


def test_derive_law_id_uses_hipaa_cfr_id_for_cfr_164_content() -> None:
    req = ingestion_service.UploadRequest(
        text="HIPAA Administrative Simplification Regulation Text. 45 CFR 164.312 Technical safeguards.",
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa_cfr_164_2013.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_CFR_164"


def test_derive_law_id_uses_content_over_misleading_hipaa_cfr_filename() -> None:
    req = ingestion_service.UploadRequest(
        text=(
            "PUBLIC LAW 104-191-AUG. 21, 1996\n"
            "Health Insurance Portability and Accountability Act of 1996\n"
            "104th Congress\n"
            "SEC. 101. Improved portability through limitation on preexisting condition exclusions."
        ),
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa_cfr_164_2013.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_1996"


def test_derive_law_id_uses_content_over_misleading_hipaa_1996_filename() -> None:
    req = ingestion_service.UploadRequest(
        text=(
            "45 CFR PART 164 SECURITY AND PRIVACY\n"
            "Subpart C-Security Standards for the Protection of Electronic Protected Health Information\n"
            "§ 164.308 Administrative safeguards. § 164.312 Technical safeguards."
        ),
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_Hipaa_1996.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_CFR_164"


def test_derive_law_id_uses_hipaa_cfr_id_for_part_164_headings() -> None:
    req = ingestion_service.UploadRequest(
        text=(
            "PART 164-SECURITY AND PRIVACY\n"
            "Subpart C-Security Standards for the Protection of Electronic Protected Health Information\n"
            "§ 164.308 Administrative safeguards."
        ),
        jurisdiction_hint="US_HIPAA",
        law_family_hint="HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa_cfr_2013.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_CFR_164"


def test_derive_law_id_keeps_hipaa_1996_for_original_hipaa() -> None:
    req = ingestion_service.UploadRequest(
        text="Health Insurance Portability and Accountability Act of 1996.",
        jurisdiction_hint="US_HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_hipaa_1996.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_1996"


def test_filter_drops_public_law_sections_from_hipaa_cfr_profile() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_CFR_164",
        title="HIPAA CFR",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_CFR_164",
                article_number="101",
                title="SEC. 101. Public law section",
                text="Public law portability text.",
                topics=[],
            ),
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_CFR_164",
                article_number="164.308",
                title="§ 164.308 Administrative safeguards",
                text="Administrative safeguards text.",
                topics=[],
            ),
        ],
    )

    filtered = ingestion_service._filter_articles_for_ingestion_scope([law])

    assert len(filtered) == 1
    assert [article.article_number for article in filtered[0].articles] == ["164.308"]


def test_derive_law_id_normalizes_hippa_filename_when_text_is_unreadable() -> None:
    req = ingestion_service.UploadRequest(
        text="(cid:80)(cid:85)(cid:66)(cid:76)(cid:73)(cid:67)" * 20,
        jurisdiction_hint="US_HIPAA",
        language="en",
        file_path="/app/data/docs/US_HIPAA_Hippa_1996_20260507T102841Z.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "HIPAA_1996"


def test_derive_generic_law_id_strips_storage_prefix_and_timestamp() -> None:
    req = ingestion_service.UploadRequest(
        text="Section 1 This law establishes general compliance duties.",
        jurisdiction_hint="KSA",
        language="en",
        file_path="/app/data/docs/KSA_Cybersecurity_Law_2026_20260507T102841Z.txt",
    )

    assert ingestion_service._derive_law_id_for_session("s1", req) == "CYBERSECURITY_LAW_2026"


def test_ingestion_verification_rejects_invalid_article_number() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HITECH_2009",
        title="HITECH Act",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="shall",
                title="section shall apply",
                text="Bad split.",
                topics=[],
            )
        ],
    )

    try:
        ingestion_service._verify_extracted_laws_for_ingestion([law], "source")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "deterministic validation" in exc.detail["message"]
    else:  # pragma: no cover
        raise AssertionError("Invalid article number should fail verification")


def test_prepare_extracted_laws_drops_heading_only_articles() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="1",
                title="Section 1",
                text="",
                topics=[],
            ),
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="101",
                title="Section 101",
                text="This section has real body text.",
                topics=["HealthPrivacy"],
            ),
        ],
    )

    cleaned = ingestion_service._prepare_extracted_laws_for_ingestion([law], "source")

    assert len(cleaned) == 1
    assert [article.article_number for article in cleaned[0].articles] == ["101"]


def test_prepare_extracted_laws_deduplicates_same_article_number() -> None:
    toc_article = ExtractedArticle(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        article_number="101",
        title="Sec. 101 - Through the Employee Retirement Income Security Act",
        text="Sec. 701. Increased portability through limitation on exclusions.",
        topics=[],
    )
    real_article = ExtractedArticle(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        article_number="101",
        title="SEC. 101 - Portability of health coverage",
        text=(
            "(a) IN GENERAL.--The Act is amended to improve portability of "
            "health coverage for protected health information."
        ),
        topics=[],
    )
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[toc_article, real_article],
    )

    cleaned = ingestion_service._prepare_extracted_laws_for_ingestion([law], real_article.text)

    assert len(cleaned) == 1
    assert len(cleaned[0].articles) == 1
    assert cleaned[0].articles[0].title == real_article.title
    assert cleaned[0].articles[0].text == real_article.text


def test_verification_rejects_duplicate_article_numbers() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="101",
                title="SEC. 101",
                text="First body.",
                topics=[],
            ),
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="101",
                title="SEC. 101 duplicate",
                text="Second body.",
                topics=[],
            ),
        ],
    )

    try:
        ingestion_service._verify_extracted_laws_for_ingestion([law], "source")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "duplicates article_number" in exc.detail["issues"][0]
    else:  # pragma: no cover
        raise AssertionError("Duplicate article numbers should fail verification")


def test_prepare_extracted_laws_skips_llm_split_for_quoted_nested_sections(monkeypatch) -> None:
    text = (
        "(a) IN GENERAL.--The Act is amended by inserting the following:\n"
        "``SEC. 701. Increased portability through limitation on exclusions.\n"
        "A group health plan shall comply with this section.''\n"
    )
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="101",
                title="SEC. 101 - Portability of health coverage",
                text=text,
                topics=[],
            )
        ],
    )
    monkeypatch.setenv("INGESTION_LLM_SPLIT_ENABLED", "true")
    monkeypatch.setenv("INGESTION_LLM_SPLIT_THRESHOLD", "20")

    def fail_split(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("quoted nested sections should not invoke LLM split")

    monkeypatch.setattr(ingestion_service, "_split_merged_article_with_llm", fail_split)

    cleaned = ingestion_service._prepare_extracted_laws_for_ingestion([law], text)

    assert len(cleaned) == 1
    assert cleaned[0].articles[0].article_number == "101"


def test_prepare_extracted_laws_repairs_empty_article_with_llm(monkeypatch) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="201",
                title="Section 201",
                text="",
                topics=[],
            )
        ],
    )
    source = "Table of contents Section 201\n\nSEC. 201. This section has real body text."
    monkeypatch.setenv("INGESTION_LLM_VERIFY_ENABLED", "true")

    def fake_post(url, json=None, timeout=None):  # type: ignore[override]
        class Resp:
            status_code = 200

            def json(self):
                if url.endswith("/ingestion/repair"):
                    return {
                        "action": "repairable",
                        "reason": "body found",
                        "article_number": "201",
                        "title": "SEC. 201.",
                        "text": "This section has real body text.",
                    }
                return {"verdict": "pass", "items": [{"index": 0, "valid": True, "reason": ""}]}

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    cleaned = ingestion_service._prepare_extracted_laws_for_ingestion([law], source)

    assert len(cleaned) == 1
    assert cleaned[0].articles[0].text == "This section has real body text."


def test_prepare_extracted_laws_drops_repair_not_in_source(monkeypatch) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="201",
                title="Section 201",
                text="",
                topics=[],
            )
        ],
    )
    monkeypatch.setenv("INGESTION_LLM_VERIFY_ENABLED", "true")

    def fake_post(url, json=None, timeout=None):  # type: ignore[override]
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "action": "repairable",
                    "reason": "invented",
                    "article_number": "201",
                    "title": "Section 201",
                    "text": "Invented body text not present in source.",
                }

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    try:
        ingestion_service._prepare_extracted_laws_for_ingestion([law], "SEC. 201. Real source.")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "No extractable article text" in exc.detail["message"]
    else:  # pragma: no cover
        raise AssertionError("All-empty extraction should fail after dropping bad repair")


def test_prepare_extracted_laws_drops_changed_article_number(monkeypatch) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="1",
                title="Section 1",
                text="",
                topics=[],
            )
        ],
    )
    source = "Section 1 This section has body text."
    monkeypatch.setenv("INGESTION_LLM_VERIFY_ENABLED", "true")

    def fake_post(url, json=None, timeout=None):  # type: ignore[override]
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "action": "repairable",
                    "reason": "wrong article",
                    "article_number": "13402",
                    "title": "Section 13402",
                    "text": "This section has body text.",
                }

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    try:
        ingestion_service._prepare_extracted_laws_for_ingestion([law], source)
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "No extractable article text" in exc.detail["message"]
    else:  # pragma: no cover
        raise AssertionError("All-empty extraction should fail after dropping wrong-number repair")


def test_prepare_extracted_laws_fails_when_all_articles_are_empty() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="1",
                title="Section 1",
                text="",
                topics=[],
            )
        ],
    )

    try:
        ingestion_service._prepare_extracted_laws_for_ingestion([law], "source")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert "No extractable article text" in exc.detail["message"]
    else:  # pragma: no cover
        raise AssertionError("All-empty extraction should fail")


def test_ingestion_llm_verification_blocks_rejected_article(monkeypatch) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HITECH_2009",
        title="HITECH Act",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="13402",
                title="Section 13402 - Notification in the case of breach",
                text="A covered entity shall notify each individual.",
                topics=["DataPrivacy"],
            )
        ],
    )

    monkeypatch.setenv("INGESTION_LLM_VERIFY_ALL_ENABLED", "true")

    def fake_post(url, json=None, timeout=None):  # type: ignore[override]
        assert url.endswith("/ingestion/verify")

        class Resp:
            status_code = 200

            def json(self):
                return {
                    "verdict": "fail",
                    "items": [
                        {
                            "index": 0,
                            "valid": False,
                            "reason": "section boundary appears wrong",
                        }
                    ],
                }

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    try:
        ingestion_service._verify_extracted_laws_for_ingestion([law], "source")
    except HTTPException as exc:
        assert exc.status_code == 422
        assert exc.detail["invalid_items"][0]["reason"] == "section boundary appears wrong"
    else:  # pragma: no cover
        raise AssertionError("LLM rejection should block ingestion")


def test_ingestion_does_not_verify_all_articles_by_default(monkeypatch) -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HITECH_2009",
        title="HITECH Act",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HITECH_2009",
                article_number="13402",
                title="Section 13402 - Notification in the case of breach",
                text="A covered entity shall notify each individual.",
                topics=["DataPrivacy"],
            )
        ],
    )

    monkeypatch.setenv("INGESTION_LLM_VERIFY_ENABLED", "true")
    monkeypatch.delenv("INGESTION_LLM_VERIFY_ALL_ENABLED", raising=False)

    def fail_post(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("full-article LLM verification should be disabled by default")

    monkeypatch.setattr(ingestion_service.httpx, "post", fail_post)

    ingestion_service._verify_extracted_laws_for_ingestion([law], "source")


def test_commit_triggers_reasoner_refresh(monkeypatch) -> None:
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Some text.",
    )
    files = {"file": ("sample.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    data = {"jurisdiction_hint": "KSA", "language": "en"}
    resp_upload = client.post("/upload", files=files, data=data)
    session_id = resp_upload.json()["session_id"]

    called: dict[str, str] = {}

    def fake_get(url, params=None, timeout=None):  # type: ignore[override]
        called["get_url"] = url
        called["get_params"] = str(params)

        class Resp:
            status_code = 200

        return Resp()

    def fake_post(url, timeout=None):  # type: ignore[override]
        called["post_url"] = url

        class Resp:
            status_code = 200

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    resp_commit = client.post(f"/commit/{session_id}")
    assert resp_commit.status_code == 200
    data = resp_commit.json()
    assert data["session_id"] == session_id
    assert data["reasoner_refreshed"] is True
    assert data["statuses_synced"] is True
    assert "statuses" in called["get_url"]
    assert "statuses/sync" in called["post_url"]


def test_commit_pipeline_calls_extraction_and_graphdb(monkeypatch, tmp_path) -> None:
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Article 1 Sample text.",
    )
    files = {"file": ("sample.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    payload = {"jurisdiction_hint": "KSA", "language": "en"}
    resp_upload = client.post("/upload", files=files, data=payload)
    session_id = resp_upload.json()["session_id"]

    calls: dict[str, int] = {}

    def fake_extract(text, jurisdiction_hint=None, law_id=None):  # type: ignore[override]
        calls["extract"] = calls.get("extract", 0) + 1

        from services.common.ingestion_extraction import ExtractedArticle, ExtractedLaw

        article = ExtractedArticle(
            country_code="KSA",
            law_id="TEST",
            article_number="1",
            title="Article 1",
            text="Sample text.",
            topics=[],
        )
        return [ExtractedLaw(country_code="KSA", law_id="TEST", title="Test Law", articles=[article])]

    def fake_build(laws):  # type: ignore[override]
        calls["build"] = calls.get("build", 0) + 1
        from rdflib import Graph  # type: ignore[import-untyped]

        return Graph()

    def fake_merge(path, graph):  # type: ignore[override]
        calls["merge"] = calls.get("merge", 0) + 1

    def fake_push(graph, graphdb_url, repository_id, graph_iri=None, timeout_seconds=10.0):  # type: ignore[override]
        calls["push"] = calls.get("push", 0) + 1
        return {"ok": True, "status_code": 204, "url": graphdb_url}

    def fake_post(url, json=None, timeout=None):  # type: ignore[override]
        # RAG index call (or reasoner sync) will hit this.
        calls["post_url"] = url

        class Resp:
            status_code = 200

        return Resp()

    # Avoid real network calls to the reasoner.
    def fake_get(url, params=None, timeout=None):  # type: ignore[override]
        class Resp:
            status_code = 200

        return Resp()

    monkeypatch.setattr(ingestion_service, "extract_laws_and_articles", fake_extract)
    monkeypatch.setattr(ingestion_service, "build_law_graph", fake_build)
    monkeypatch.setattr(ingestion_service, "merge_law_graph_into_ontology", fake_merge)
    monkeypatch.setattr(ingestion_service, "push_law_graph_to_graphdb", fake_push)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    resp_commit = client.post(f"/commit/{session_id}")
    assert resp_commit.status_code == 200

    assert calls.get("extract", 0) == 1
    assert calls.get("build", 0) == 1
    assert calls.get("merge", 0) == 1
    assert calls.get("push", 0) == 1


def test_commit_with_explicit_supersedes_deletes_old_vectors(monkeypatch) -> None:
    """Explicit CommitHints.supersedes_law_iri causes delete_by_law_iris for the superseded IRI."""
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Article 1 New compliance requirements.",
    )
    files = {"file": ("new_law.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    resp_upload = client.post("/upload", files=files, data={"jurisdiction_hint": "KSA"})
    session_id = resp_upload.json()["session_id"]

    deleted_iris: list[str] = []
    call_order: list[str] = []

    def fake_post(url, json=None, timeout=None):
        call_order.append(url)
        if "delete_by_law_iris" in url and json and "law_iris" in json:
            deleted_iris.extend(json["law_iris"])

        class Resp:
            status_code = 200

        return Resp()

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service, "_verify_new_chunks_searchable", lambda chunks: True)

    superseded_iri = "http://example.org/legalauditor#Law_KSA_PDPL_2023"
    resp = client.post(
        f"/commit/{session_id}",
        json={"supersedes_law_iri": superseded_iri},
    )
    assert resp.status_code == 200
    assert superseded_iri in deleted_iris


def test_commit_without_hints_does_not_delete_any_vectors(monkeypatch) -> None:
    """Amendment cue words in text must NOT trigger superseded-vector deletion.

    isSupersededBy is an authoritative SWRL-reasoner input and must only be
    asserted through explicit CommitHints, never through keyword scanning.
    """
    client = TestClient(ingestion_service.app)

    amendment_text = "Article 1 This regulation supersedes PDPL and sets new requirements."
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: amendment_text,
    )
    files = {"file": ("update.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    resp_upload = client.post("/upload", files=files, data={"jurisdiction_hint": "KSA"})
    session_id = resp_upload.json()["session_id"]

    deleted_iris: list[str] = []

    def fake_post(url, json=None, timeout=None):
        if "delete_by_law_iris" in url and json and "law_iris" in json:
            deleted_iris.extend(json["law_iris"])

        class Resp:
            status_code = 200

        return Resp()

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service, "_verify_new_chunks_searchable", lambda chunks: True)

    resp = client.post(f"/commit/{session_id}")
    assert resp.status_code == 200
    # Re-indexing may delete stale vectors for the newly ingested law itself,
    # but amendment cue words must not delete an older law unless explicit
    # CommitHints name it.
    assert "http://example.org/legalauditor#Law_KSA_PDPL_2023" not in deleted_iris


def test_superseded_vectors_deleted_after_upsert(monkeypatch) -> None:
    """Upsert call precedes delete of superseded vectors (no zero-retrieval window)."""
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Article 1 Replacement law text.",
    )
    files = {"file": ("replacement.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    resp_upload = client.post("/upload", files=files, data={"jurisdiction_hint": "KSA"})
    session_id = resp_upload.json()["session_id"]

    call_order: list[str] = []
    superseded_iri = "http://example.org/legalauditor#Law_KSA_PDPL_2023"

    def fake_post(url, json=None, timeout=None):
        if "upsert" in url:
            call_order.append("upsert")
        elif "delete_by_law_iris" in url and json and superseded_iri in (json.get("law_iris") or []):
            call_order.append("delete_superseded")

        class Resp:
            status_code = 200

        return Resp()

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200

        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service, "_verify_new_chunks_searchable", lambda chunks: True)

    resp = client.post(
        f"/commit/{session_id}",
        json={"supersedes_law_iri": superseded_iri},
    )
    assert resp.status_code == 200

    # At least one upsert must appear in call_order before delete_superseded
    assert "upsert" in call_order
    assert "delete_superseded" in call_order
    upsert_idx = call_order.index("upsert")
    delete_idx = call_order.index("delete_superseded")
    assert upsert_idx < delete_idx, "Upsert must precede delete of superseded vectors"


def test_commit_searchability_failure_prevents_delete_and_triggers_recovery(monkeypatch) -> None:
    """Successful upsert is not enough: new chunks must be retrievable before old vectors are deleted."""
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Article 1 Replacement law text.",
    )
    files = {"file": ("replacement.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    resp_upload = client.post("/upload", files=files, data={"jurisdiction_hint": "KSA"})
    session_id = resp_upload.json()["session_id"]

    superseded_iri = "http://example.org/legalauditor#Law_KSA_PDPL_2023"
    superseded_deleted = False
    recovery_called = False

    def fake_post(url, json=None, timeout=None):
        nonlocal superseded_deleted
        if "delete_by_law_iris" in url and json and superseded_iri in (json.get("law_iris") or []):
            superseded_deleted = True

        class Resp:
            status_code = 200

        return Resp()

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200

        return Resp()

    def fake_sync():
        nonlocal recovery_called
        recovery_called = True
        return ingestion_service.SyncResult(deleted=0, upserted=0, unchanged=0)

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service, "_verify_new_chunks_searchable", lambda chunks: False)
    monkeypatch.setattr(ingestion_service, "_do_index_sync", fake_sync)

    resp = client.post(
        f"/commit/{session_id}",
        json={"supersedes_law_iri": superseded_iri},
    )

    assert resp.status_code == 200
    assert not superseded_deleted
    assert recovery_called


def test_commit_upsert_failure_prevents_delete(monkeypatch) -> None:
    """When vector upsert returns non-200, delete_by_law_iris for the superseded IRI is NOT called."""
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Article 1 New compliance requirements.",
    )
    files = {"file": ("new_law.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    resp_upload = client.post("/upload", files=files, data={"jurisdiction_hint": "KSA"})
    session_id = resp_upload.json()["session_id"]

    superseded_iri = "http://example.org/legalauditor#Law_KSA_PDPL_2023"
    superseded_deleted = False

    # Stub recovery sync so the test does not need a full reasoner/ontology mock.
    monkeypatch.setattr(
        ingestion_service,
        "_do_index_sync",
        lambda: ingestion_service.SyncResult(deleted=0, upserted=0, unchanged=0),
    )

    def fake_post(url, json=None, timeout=None):
        nonlocal superseded_deleted
        # Simulate upsert failure for all vector upsert calls.
        if "upsert" in url:
            class Resp:
                status_code = 500
            return Resp()
        # Track whether the superseded IRI was requested for deletion.
        if "delete_by_law_iris" in url and json and superseded_iri in (json.get("law_iris") or []):
            superseded_deleted = True

        class Resp:
            status_code = 200
        return Resp()

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200
        return Resp()

    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)

    resp = client.post(
        f"/commit/{session_id}",
        json={"supersedes_law_iri": superseded_iri},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["vector_upserts"] == 0, "Upsert failure should leave vector_upserts at 0"
    assert not superseded_deleted, (
        "delete_by_law_iris for the superseded IRI must not be called when vector upsert fails"
    )


def test_index_sync_recovery_re_upserts_active_laws(monkeypatch) -> None:
    """POST /index/sync queries the reasoner for Active laws and re-upserts their articles."""
    client = TestClient(ingestion_service.app)

    active_iri = "http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009"
    inactive_iri = "http://example.org/legalauditor#Law_US_HIPAA_HIPAA_1996"

    synced_chunks: list = []
    deleted_iris: list[str] = []

    def fake_get(url, params=None, timeout=None):
        class Resp:
            status_code = 200

            def json(self):
                return {
                    "statuses": [
                        {"law_iri": active_iri, "status": "Active"},
                        {"law_iri": inactive_iri, "status": "Superseded"},
                    ]
                }

        return Resp()

    def fake_post(url, json=None, timeout=None):
        if "delete_by_law_iris" in url and json:
            deleted_iris.extend(json.get("law_iris", []))

        class Resp:
            status_code = 200

        return Resp()

    # Fake chunk: only needs a law_iri attribute to pass the active_iris filter.
    class _FakeChunk:
        law_iri = active_iri

    monkeypatch.setattr(
        ingestion_service,
        "extract_article_chunks_from_ontology",
        lambda path: [_FakeChunk()],
    )
    monkeypatch.setattr(
        ingestion_service,
        "_sync_articles_into_indexes",
        lambda chunks: synced_chunks.extend(chunks),
    )
    monkeypatch.setattr(ingestion_service.httpx, "get", fake_get)
    monkeypatch.setattr(ingestion_service.httpx, "post", fake_post)

    resp = client.post("/index/sync")
    assert resp.status_code == 200
    data = resp.json()

    assert inactive_iri in deleted_iris, "Superseded law IRI must be deleted from vector indexes"
    assert synced_chunks, "Active law articles must be sent to _sync_articles_into_indexes"
    assert data["deleted"] >= 1, "SyncResult.deleted must reflect removed non-Active laws"
    assert data["upserted"] >= 1, "SyncResult.upserted must reflect re-indexed Active articles"


def test_is_chunk_complete_enforces_required_fields() -> None:
    chunk = {
        "id": "c1",
        "law_iri": "law:ksa:test",
        "article_number": "1",
        "topic": None,
        "jurisdiction": "KSA",
        "status": "Active",
        "text": "Some text",
    }
    assert ingestion_service._is_chunk_complete(chunk) is False

    chunk["topic"] = "DataPrivacy"
    assert ingestion_service._is_chunk_complete(chunk) is True


def test_build_chunks_from_laws_attaches_legal_metadata() -> None:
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

    chunks = ingestion_service._build_chunks_from_laws([law])

    assert chunks
    metadata = chunks[0]["legal_metadata"]
    assert metadata["canonical_citation"] == "GDPR Article 33"
    assert metadata["jurisdiction"] == "EU"
    assert metadata["law_family"] == "GDPR"
    assert metadata["legal_function"] == "breach_notification_authority"


def test_build_chunks_from_laws_marks_hipaa_1996_superseded() -> None:
    law = ExtractedLaw(
        country_code="US_HIPAA",
        law_id="HIPAA_1996",
        title="HIPAA 1996",
        articles=[
            ExtractedArticle(
                country_code="US_HIPAA",
                law_id="HIPAA_1996",
                article_number="101",
                title="SEC. 101. Original portability rule",
                text="Original public-law portability requirements.",
                topics=["HealthPrivacy"],
            )
        ],
    )

    chunks = ingestion_service._build_chunks_from_laws([law])

    assert chunks
    assert chunks[0]["status"] == "Superseded"
    assert chunks[0]["legal_metadata"]["lifecycle_status"] == "Superseded"
    assert chunks[0]["legal_metadata"]["canonical_citation"] == "HIPAA Public Law Section 101"


def test_law_profile_response_exposes_builtin_aliases() -> None:
    response = ingestion_service._serialise_profile(
        ingestion_service.LAW_PROFILES[0],
        builtin=True,
    )

    assert response.builtin is True
    assert response.is_builtin is True
