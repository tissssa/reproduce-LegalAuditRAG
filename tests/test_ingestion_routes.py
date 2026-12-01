from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from services import ingestion_service


@pytest.fixture(autouse=True)
def _isolate_docs_directory(monkeypatch, tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    monkeypatch.setattr(ingestion_service, "DOCS_DIR", docs_dir)
    docs_index_path = tmp_path / "docs_index" / "index.json"
    docs_index_path.parent.mkdir()
    monkeypatch.setattr(ingestion_service, "DOCS_INDEX_PATH", docs_index_path)


def test_upload_route_accepts_pdf_payload(monkeypatch) -> None:
    client = TestClient(ingestion_service.app)

    files = {"file": ("sample.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    data = {"jurisdiction_hint": "KSA", "language": "en"}
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Sample legal text for ingestion.",
    )

    resp = client.post(
        "/upload",
        files=files,
        data=data,
    )
    assert resp.status_code == 200

    data = resp.json()
    assert data["text"] == "Sample legal text for ingestion."
    assert data["jurisdiction_hint"] == "KSA"
    assert data["session_id"]


def test_commit_route_triggers_reasoner_and_sync(monkeypatch) -> None:
    client = TestClient(ingestion_service.app)

    files = {"file": ("sample.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")}
    payload = {"jurisdiction_hint": "KSA", "language": "en"}
    monkeypatch.setattr(
        ingestion_service,
        "_extract_pdf_text",
        lambda raw_bytes, filename: "Some text.",
    )

    resp_upload = client.post("/upload", files=files, data=payload)
    session_id = resp_upload.json()["session_id"]

    calls: dict[str, str] = {}

    def fake_get(url, params=None, timeout=None):  # type: ignore[override]
        calls["get_url"] = url
        calls["get_params"] = str(params)

        class Resp:
            status_code = 200

        return Resp()

    def fake_post(url, timeout=None):  # type: ignore[override]
        calls["post_url"] = url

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
    assert "statuses" in calls["get_url"]
    assert "statuses/sync" in calls["post_url"]


def test_upload_route_rejects_non_pdf_when_required(monkeypatch) -> None:
    client = TestClient(ingestion_service.app)

    monkeypatch.setattr(ingestion_service, "REQUIRE_PDF_UPLOAD", True)
    files = {"file": ("sample.txt", b"plain text", "text/plain")}
    resp = client.post(
        "/upload",
        files=files,
        data={"jurisdiction_hint": "KSA", "language": "en"},
    )
    assert resp.status_code == 400
    assert "Only PDF uploads are supported" in resp.text
