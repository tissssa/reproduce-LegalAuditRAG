from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common import AuditEntry, LLMResponse, ValidationResult

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "audit" / "audit.db"
DB_PATH_ENV = "AUDIT_DB_PATH"


def get_db_path() -> Path:
    """Determine the SQLite database path, allowing override via env var."""

    override = os.getenv(DB_PATH_ENV)
    if override:
        return Path(override)
    return DEFAULT_DB_PATH


def ensure_db() -> None:
    """Initialise the SQLite database and table if they do not already exist."""

    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                entry_json TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def get_connection() -> Generator[sqlite3.Connection, None, None]:
    """Context manager providing a SQLite connection."""

    ensure_db()
    conn = sqlite3.connect(get_db_path())
    try:
        yield conn
    finally:
        conn.close()


def compute_hash(
    user_query: str,
    nlu_result: Optional[Dict[str, Any]],
    sparql_query: Optional[str],
    sparql_result: Optional[Dict[str, Any]],
    approved_iris: Optional[List[str]],
    llm_response: LLMResponse,
    validation_result: ValidationResult,
) -> str:
    """
    Compute a SHA-256 hash covering the seven signed proof fields.

    Unsigned fields (retrieved_chunks, excluded_iris, stage_timings_ms,
    service_versions) are NOT included so they can be enriched post-hoc.
    Missing signed fields default to empty structures for backward compat.
    """

    parts = [
        user_query or "",
        json.dumps(nlu_result or {}, sort_keys=True),
        sparql_query or "",
        json.dumps(sparql_result or {}, sort_keys=True),
        json.dumps(sorted(approved_iris or [])),
        json.dumps(llm_response.model_dump(), sort_keys=True),
        json.dumps(validation_result.model_dump(), sort_keys=True),
    ]
    payload = "|".join(parts).encode("utf-8")
    return sha256(payload).hexdigest()


class AuditCreateRequest(BaseModel):
    """
    Request body for creating an audit entry.

    This omits the `hash` field on purpose; the service recomputes it to ensure
    integrity before persisting the entry.
    """

    user_query: str = Field(..., description="Original user query text.")
    sparql_query: Optional[str] = Field(
        None,
        description="SPARQL query used to retrieve laws, if applicable.",
    )
    sparql_result: Optional[Dict[str, Any]] = Field(
        None,
        description="SPARQL JSON result associated with this request.",
    )
    law_iris: List[str] = Field(
        default_factory=list,
        description="List of law IRIs involved in this request.",
    )
    llm_response: LLMResponse = Field(
        ...,
        description="Final LLM response returned (or attempted) for the user.",
    )
    validation_result: ValidationResult = Field(
        ...,
        description="Outcome of the SHACL validation step.",
    )
    meta: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata (client info, versioning, etc.).",
    )
    nlu_result: Optional[Dict[str, Any]] = Field(
        None,
        description="NLU classification result for this query (signed field).",
    )
    approved_iris: Optional[List[str]] = Field(
        None,
        description="SPARQL-validated approved law/article IRIs (signed field).",
    )
    excluded_iris: Optional[List[str]] = Field(
        None,
        description="IRIs excluded by reasoner intersection (unsigned).",
    )
    retrieved_chunks: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="RAG chunks retrieved for this query (unsigned).",
    )
    stage_timings_ms: Optional[Dict[str, float]] = Field(
        None,
        description="Per-stage pipeline latencies in milliseconds (unsigned).",
    )
    service_versions: Optional[Dict[str, str]] = Field(
        None,
        description="Version strings for each service at query time (unsigned).",
    )


app = FastAPI(
    title="Legal Auditor Audit Ledger Service",
    version="0.1.0",
    description=(
        "Persists immutable audit entries for end-to-end legal queries using "
        "a lightweight SQLite ledger."
    ),
)


@app.get("/health")
def health() -> Dict[str, Any]:
    """Basic health check and DB path report."""

    db_path = get_db_path()
    return {
        "status": "ok",
        "db_path": str(db_path),
        "db_exists": db_path.exists(),
    }


@app.post("/audit")
def create_audit_entry(request: AuditCreateRequest) -> Dict[str, Any]:
    """
    Append a new audit entry to the ledger.

    The hash is recomputed on the server based on the query, SPARQL results,
    LLM response and validation result, ensuring immutability.
    """

    entry_data = request
    entry_hash = compute_hash(
        user_query=entry_data.user_query,
        nlu_result=entry_data.nlu_result,
        sparql_query=entry_data.sparql_query,
        sparql_result=entry_data.sparql_result,
        approved_iris=entry_data.approved_iris,
        llm_response=entry_data.llm_response,
        validation_result=entry_data.validation_result,
    )

    # Build the canonical AuditEntry, letting Pydantic assign timestamp.
    stored_entry = AuditEntry(
        user_query=entry_data.user_query,
        sparql_query=entry_data.sparql_query,
        sparql_result=entry_data.sparql_result,
        law_iris=entry_data.law_iris,
        llm_response=entry_data.llm_response,
        validation_result=entry_data.validation_result,
        hash=entry_hash,
        meta=entry_data.meta,
        nlu_result=entry_data.nlu_result,
        approved_iris=entry_data.approved_iris,
        excluded_iris=entry_data.excluded_iris,
        retrieved_chunks=entry_data.retrieved_chunks,
        stage_timings_ms=entry_data.stage_timings_ms,
        service_versions=entry_data.service_versions,
    )

    # Use a JSON-compatible representation (datetime as ISO strings)
    entry_json = json.dumps(
        stored_entry.model_dump(mode="json"),
        sort_keys=True,
    )
    created_at = stored_entry.timestamp.isoformat()

    with get_connection() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO audit_entries(hash, created_at, entry_json) VALUES (?, ?, ?)",
                (entry_hash, created_at, entry_json),
            )
            conn.commit()
            row_id = cur.lastrowid
        except sqlite3.IntegrityError:
            # Duplicate hash: entry already exists. Treat this as a no-op and
            # return the existing row metadata instead of raising an error.
            cur = conn.execute(
                "SELECT id, created_at FROM audit_entries WHERE hash = ?",
                (entry_hash,),
            )
            row = cur.fetchone()
            if row is None:
                # Extremely unlikely race; fall back to a generic conflict.
                raise HTTPException(
                    status_code=409,
                    detail="An audit entry with the same hash already exists.",
                )
            row_id, created_at_db = row
            created_at = created_at_db

    return {
        "id": row_id,
        "hash": entry_hash,
        "created_at": created_at,
    }


def _row_to_entry(row: Tuple[Any, ...]) -> AuditEntry:
    _, _, _, entry_json = row
    data = json.loads(entry_json)
    return AuditEntry.model_validate(data)


@app.get("/audit/{hash}/trace")
def get_audit_trace(hash: str) -> Dict[str, Any]:
    """Return the full entry_json for a single audit record as structured JSON.

    Unlike GET /audit/{hash} which returns a typed AuditEntry, this endpoint
    returns the raw stored JSON so callers see every field including unsigned
    provenance metadata (retrieved_chunks, stage_timings_ms, etc.).
    """

    with get_connection() as conn:
        cur = conn.execute(
            "SELECT entry_json FROM audit_entries WHERE hash = ?",
            (hash,),
        )
        row = cur.fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Audit entry not found.")

    return json.loads(row[0])


@app.get("/audit/{hash}", response_model=AuditEntry)
def get_audit_entry(hash: str) -> AuditEntry:
    """Retrieve a single audit entry by its cryptographic hash."""

    with get_connection() as conn:
        cur = conn.execute(
            "SELECT id, hash, created_at, entry_json FROM audit_entries WHERE hash = ?",
            (hash,),
        )
        row = cur.fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Audit entry not found.")

    return _row_to_entry(row)


@app.get("/audit", response_model=List[AuditEntry])
def list_audit_entries(limit: int = 20) -> List[AuditEntry]:
    """Return the most recent audit entries, up to `limit`."""

    with get_connection() as conn:
        cur = conn.execute(
            "SELECT id, hash, created_at, entry_json "
            "FROM audit_entries ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cur.fetchall()

    return [_row_to_entry(row) for row in rows]


__all__ = [
    "app",
    "create_audit_entry",
    "get_audit_entry",
    "get_audit_trace",
    "list_audit_entries",
    "compute_hash",
]
