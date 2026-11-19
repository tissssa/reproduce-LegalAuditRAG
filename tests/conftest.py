from __future__ import annotations

import os
import subprocess
import time
from typing import Optional

import httpx
import pytest


def _qdrant_ready(url: str) -> bool:
    try:
        resp = httpx.get(f"{url.rstrip('/')}/collections", timeout=2.0)
        return resp.status_code == 200
    except Exception:
        return False


def _start_qdrant_with_compose() -> Optional[str]:
    try:
        result = subprocess.run(
            ["docker", "compose", "up", "-d", "qdrant"],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout.strip()
    except Exception as exc:
        return str(exc)


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "qdrant: marks tests that require Qdrant to be running",
    )


@pytest.fixture(scope="session")
def qdrant_running() -> None:
    url = os.getenv("QDRANT_URL", "http://localhost:6333")
    if _qdrant_ready(url):
        return

    err = _start_qdrant_with_compose()
    if err:
        pytest.skip(f"Failed to start Qdrant via docker compose: {err}")

    for _ in range(30):
        if _qdrant_ready(url):
            return
        time.sleep(1)

    pytest.skip(
        f"Qdrant did not become ready at {url}. Start it with: docker compose up -d qdrant"
    )
