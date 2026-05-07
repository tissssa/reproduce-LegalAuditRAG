"""
Minimal stack ingestion connectivity test.

Usage (from project root, with the stack running):

  python -m scripts.minimal_stack_ingestion_test

This script assumes the following services are up:
  - gateway-service (http://localhost:8000)
  - reasoner-service
  - ingestion-service
  - graphdb

It performs:
  1. Health checks for gateway and ingestion.
  2. Uploads a small sample law via the gateway `/ingest/upload`.
  3. Commits the session via `/ingest/commit/{session_id}`.
  4. Calls the Reasoner `/statuses` endpoint to confirm it is reachable
     after ingestion.

Note: The current ingestion implementation does not yet write new laws into
the ontology, so this script does not assert that new IRIs appear in the
Reasoner output. Once law/article creation is implemented, you can extend
this script to assert that new IRIs are present.
"""

from __future__ import annotations

import json
import sys

import httpx


GATEWAY_URL = "http://localhost:8000"
REASONER_URL = "http://localhost:8001"


def main() -> None:
    print("Checking gateway health...")
    resp = httpx.get(f"{GATEWAY_URL}/health", timeout=10.0)
    resp.raise_for_status()
    print("Gateway health:", resp.json())

    print("Checking ingestion health (via gateway proxy)...")
    # We assume ingestion /health is reachable directly; optionally, you can
    # add a proxied endpoint in the gateway in the future.
    ingest_health = httpx.get("http://localhost:8007/health", timeout=10.0)
    ingest_health.raise_for_status()
    print("Ingestion health:", ingest_health.json())

    print("Uploading sample text via gateway /ingest/upload...")
    sample_text = "Sample law text for minimal ingestion test."
    form = {"text": sample_text, "jurisdiction_hint": "KSA", "language": "en"}
    resp_upload = httpx.post(
        f"{GATEWAY_URL}/ingest/upload", data=form, timeout=30.0
    )
    resp_upload.raise_for_status()
    upload_data = resp_upload.json()
    session_id = upload_data["session_id"]
    print("Upload OK, session_id:", session_id)

    print("Committing ingestion session via gateway /ingest/commit...")
    resp_commit = httpx.post(
        f"{GATEWAY_URL}/ingest/commit/{session_id}", timeout=60.0
    )
    resp_commit.raise_for_status()
    commit_data = resp_commit.json()
    print("Commit result:", json.dumps(commit_data, indent=2))

    print("Checking Reasoner statuses after commit...")
    resp_statuses = httpx.get(
        f"{REASONER_URL}/statuses", params={"force_refresh": False}, timeout=30.0
    )
    resp_statuses.raise_for_status()
    print("Reasoner statuses reachable; sample:", list(resp_statuses.json().keys()))

    print("Minimal ingestion stack test completed successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Minimal stack ingestion test failed:", exc, file=sys.stderr)
        sys.exit(1)

