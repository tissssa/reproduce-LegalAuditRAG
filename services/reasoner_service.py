from __future__ import annotations

import io
import logging
import os
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Query
from owlready2 import Thing, get_ontology, sync_reasoner  # type: ignore[import-untyped]
from rdflib import Graph  # type: ignore[import-untyped]
from rdflib.namespace import OWL  # type: ignore[import-untyped]

from services.common import ReasonerStatus, ReasonerStatusSnapshot

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ONTOLOGY_PATH = PROJECT_ROOT / "LegalRuleOntology.ttl"


def _bool_from_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class ReasonerEngine:
    """
    Lightweight wrapper around OWLReady2 for computing law statuses.

    This engine loads the ontology once and can refresh a cached snapshot of
    `ReasonerStatus` items. Reasoning (HermiT via `sync_reasoner`) is optional
    and can be enabled via the `REASONER_ENABLE` environment variable.
    """

    def __init__(
        self,
        ontology_path: Path = DEFAULT_ONTOLOGY_PATH,
        enable_reasoning: bool = False,
        reload_on_refresh: bool = False,
    ) -> None:
        self.ontology_path = ontology_path
        self.enable_reasoning = enable_reasoning
        self.reload_on_refresh = reload_on_refresh
        self._snapshot: Optional[ReasonerStatusSnapshot] = None
        self._ready: bool = False

        if not self.ontology_path.exists():
            raise FileNotFoundError(f"Ontology file not found: {self.ontology_path}")

        self._load_ontology()

    def _load_ontology(self) -> None:
        logger.info("Loading ontology from %s", self.ontology_path)
        # The ontology is authored in Turtle syntax. Owlready2 does not support
        # Turtle directly, so we parse it with RDFLib and serialize to RDF/XML
        # in-memory before loading it into Owlready2.
        graph = Graph()
        graph.parse(self.ontology_path.as_posix(), format="turtle")
        # Strip external imports so Owlready does not fetch LKIF / ELI from the
        # network during tests or offline runs.
        graph.remove((None, OWL.imports, None))

        buffer = io.BytesIO()
        graph.serialize(destination=buffer, format="xml")
        buffer.seek(0)

        ontology_iri = "http://example.org/legalauditor"
        onto = get_ontology(ontology_iri)
        # Avoid downloading imported ontologies (LKIF, ELI) during tests/offline runs.
        # `only_local=True` keeps the loader from hitting the network and merely warns
        # when an imported ontology is not available locally.
        self.onto = onto.load(fileobj=buffer, reload=True, only_local=True)

        self.base_iri = getattr(self.onto, "base_iri", "")
        if not self.base_iri:
            logger.warning("Ontology base_iri is not set; SPARQL export may be limited.")

    def _iter_law_individuals(self) -> List[Thing]:
        """Return all individuals of the :Law class (including subclasses)."""

        law_cls = getattr(self.onto, "Law", None)
        if law_cls is None:
            logger.warning("No :Law class found in ontology.")
            return []

        try:
            instances = list(law_cls.instances())
        except Exception as exc:  # pragma: no cover - defensive
            logger.error("Failed to enumerate law instances: %s", exc)
            return []

        return instances

    def _first_date(self, values: list) -> Optional[date]:
        """
        Extract the first date-like value from an OWLReady2 list.

        Values can arrive as datetime.date or datetime.datetime; we only care
        about the date component.
        """

        if not values:
            return None
        val = values[0]
        if isinstance(val, datetime):
            return val.date()
        if isinstance(val, date):
            return val
        return None

    def _apply_temporal_status(
        self,
        base_status: str,
        effective: Optional[date],
        expiry: Optional[date],
        today: date,
    ) -> str:
        """
        Adjust the base status using temporal constraints:
        - If before effective date, treat as Unknown (not yet in force).
        - If after expiry date, mark as Deprecated.
        """

        if effective and today < effective:
            return "Unknown"
        if expiry and today > expiry:
            return "Deprecated"
        return base_status

    def _explicit_status_label(self, values: list) -> Optional[str]:
        """Extract a known status label from explicit/inferred hasStatus values."""

        known_statuses = {"Active", "Superseded", "Deprecated", "Unknown"}
        for value in values or []:
            raw_value = (
                getattr(value, "name", None)
                or getattr(value, "iri", None)
                or str(value)
            )
            label = str(raw_value).rsplit("#", 1)[-1].rsplit(".", 1)[-1]
            if label in known_statuses:
                return label
        return None

    def _status_for_law(self, law: Thing, today: date) -> ReasonerStatus:
        """
        Compute status using the authoritative Python precedence order.

        Precedence: Superseded > Deprecated > Active > Unknown.
        A law that is both expired and superseded returns Superseded.
        This overrides any explicit hasStatus triple or SWRL-inferred value.
        """

        law_iri = getattr(law, "iri", law.name)
        effective_date = self._first_date(getattr(law, "hasEffectiveDate", []))
        expiry_date = self._first_date(getattr(law, "hasExpiryDate", []))
        superseded_by = getattr(law, "isSupersededBy", [])
        explicit_status = self._explicit_status_label(getattr(law, "hasStatus", []))

        if superseded_by or explicit_status == "Superseded":
            status_label = "Superseded"
        elif explicit_status == "Deprecated" or (expiry_date and today > expiry_date):
            status_label = "Deprecated"
        elif effective_date:
            status_label = "Active" if today >= effective_date else "Unknown"
        elif explicit_status == "Active":
            status_label = "Active"
        else:
            status_label = "Unknown"

        return ReasonerStatus(
            law_iri=str(law_iri),
            status=status_label,  # type: ignore[arg-type]
            valid_from=effective_date,
            valid_to=expiry_date,
        )

    def refresh_statuses(self) -> ReasonerStatusSnapshot:
        """
        Recompute law statuses and update the cached snapshot.

        If reasoning is enabled, this will invoke `sync_reasoner()` before
        reading inferred property assertions.
        """

        today = datetime.utcnow().date()
        if self.reload_on_refresh:
            self._load_ontology()

        if self.enable_reasoning:
            logger.info("Running OWL reasoner (sync_reasoner)")
            try:
                with self.onto:
                    sync_reasoner()
            except Exception as exc:
                logger.warning(
                    "OWL reasoner unavailable, falling back to Python-only inference: %s", exc
                )

        laws = self._iter_law_individuals()
        statuses = [self._status_for_law(law, today) for law in laws]
        snapshot = ReasonerStatusSnapshot(
            generated_at=datetime.utcnow(),
            statuses=statuses,
        )
        self._snapshot = snapshot
        logger.info("Updated reasoner snapshot with %d statuses", len(statuses))

        if not self._ready:
            self._ready = True
            # Prime GraphDB with inferred status triples so Phase 2 SPARQL
            # queries work correctly from the first request after deploy.
            try:
                push_statuses_to_graphdb(snapshot)
                logger.info(
                    "Primed GraphDB with %d initial status triples", len(statuses)
                )
            except Exception as exc:
                logger.warning("GraphDB prime skipped (unreachable): %s", exc)

        return snapshot

    def get_snapshot(self) -> ReasonerStatusSnapshot:
        """Return the last cached snapshot, refreshing if necessary."""

        if self._snapshot is None:
            return self.refresh_statuses()
        return self._snapshot


def build_status_insert_query(
    snapshot: ReasonerStatusSnapshot,
    base_iri: str,
    graph_iri: str,
) -> str:
    """
    Construct a SPARQL Update that replaces all law statuses in the status graph.

    Uses DELETE+INSERT to prevent stale status triples from accumulating across
    refreshes (e.g. a law transitioning from Active to Superseded would otherwise
    retain both triples). The status named graph is exclusively owned by the
    reasoner so clearing it entirely before inserting is safe.
    """

    lines = [
        f"PREFIX : <{base_iri}>",
        "DELETE {",
        f"  GRAPH <{graph_iri}> {{ ?s :hasStatus ?o . }}",
        "}",
        "WHERE {",
        f"  GRAPH <{graph_iri}> {{ ?s :hasStatus ?o . }}",
        "} ;",
        "INSERT DATA {",
        f"  GRAPH <{graph_iri}> {{",
    ]

    for status in snapshot.statuses:
        if status.status == "Unknown":
            continue
        law_iri = status.law_iri
        status_individual = f":{status.status}"
        triple = f"    <{law_iri}> :hasStatus {status_individual} ."
        lines.append(triple)

    lines.append("  }")
    lines.append("}")
    return "\n".join(lines)


ENABLE_REASONING = _bool_from_env("REASONER_ENABLE", default=True)
RELOAD_ON_REFRESH = _bool_from_env("REASONER_RELOAD_ON_REFRESH", default=True)
STATUS_GRAPH_IRI = os.getenv(
    "REASONER_STATUS_GRAPH_IRI",
    "http://example.org/legalauditor/statusGraph",
)

GRAPHDB_URL = os.getenv("GRAPHDB_URL", "http://localhost:7200")
GRAPHDB_REPOSITORY_ID = os.getenv("GRAPHDB_REPOSITORY_ID", "legal-auditor")
GRAPHDB_TIMEOUT_SECONDS = float(os.getenv("GRAPHDB_TIMEOUT_SECONDS", "10.0"))

engine = ReasonerEngine(
    ontology_path=DEFAULT_ONTOLOGY_PATH,
    enable_reasoning=ENABLE_REASONING,
    reload_on_refresh=RELOAD_ON_REFRESH,
)

app = FastAPI(
    title="Legal Auditor Reasoner Service",
    version="0.1.0",
    description=(
        "Service responsible for running OWL reasoning on the legal ontology "
        "and exposing law status classifications, with optional export to GraphDB."
    ),
)


@app.get("/health")
def health() -> dict:
    """Lightweight health check. `ready` is false until first status snapshot."""

    return {
        "status": "ok",
        "ontology_loaded": bool(engine.base_iri),
        "ready": engine._ready,
        "status_count": len(engine._snapshot.statuses) if engine._snapshot else 0,
    }


@app.get("/statuses", response_model=ReasonerStatusSnapshot)
def get_statuses(force_refresh: bool = Query(False)) -> ReasonerStatusSnapshot:
    """
    Retrieve law status snapshot.

    - If `force_refresh` is true, recompute statuses before returning.
    - Otherwise, return the last cached snapshot (refresh on first call).
    """

    if force_refresh:
        return engine.refresh_statuses()
    return engine.get_snapshot()


@app.post("/statuses/export")
def export_statuses() -> dict:
    """
    Build a SPARQL INSERT DATA query representing the current statuses.

    This endpoint does not contact GraphDB directly; it returns the query so
    that an orchestrator or script can POST it to GraphDB's `/statements`
    or `/repositories/{id}/statements` endpoint.
    """

    snapshot = engine.get_snapshot()
    query = build_status_insert_query(
        snapshot=snapshot,
        base_iri=engine.base_iri or "http://example.org/legalauditor#",
        graph_iri=STATUS_GRAPH_IRI,
    )
    return {"graph_iri": STATUS_GRAPH_IRI, "sparql": query}


def push_statuses_to_graphdb(
    snapshot: ReasonerStatusSnapshot,
) -> dict:
    """
    Push the given snapshot of statuses into GraphDB using SPARQL Update.

    This function is synchronous and intended to be called from the API layer
    or batch jobs. It returns a small result payload describing the outcome.
    """

    query = build_status_insert_query(
        snapshot=snapshot,
        base_iri=engine.base_iri or "http://example.org/legalauditor#",
        graph_iri=STATUS_GRAPH_IRI,
    )

    url = f"{GRAPHDB_URL.rstrip('/')}/repositories/{GRAPHDB_REPOSITORY_ID}/statements"

    try:
        response = httpx.post(
            url,
            data=query.encode("utf-8"),
            headers={"Content-Type": "application/sparql-update"},
            timeout=GRAPHDB_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - network/environment specific
        logger.error("Failed to contact GraphDB at %s: %s", url, exc)
        raise

    if response.status_code not in (200, 204):
        logger.error(
            "GraphDB update failed (status=%s): %s",
            response.status_code,
            response.text,
        )

    return {
        "url": url,
        "status_code": response.status_code,
        "ok": response.status_code in (200, 204),
    }


@app.post("/statuses/sync")
def sync_statuses(force_refresh: bool = Query(False)) -> dict:
    """
    Compute (optionally refresh) and push law statuses into GraphDB.

    - If `force_refresh` is true, recompute statuses before pushing.
    - Returns a brief summary of the GraphDB update result.
    """

    snapshot = engine.refresh_statuses() if force_refresh else engine.get_snapshot()

    try:
        result = push_statuses_to_graphdb(snapshot)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to push statuses to GraphDB: {exc}",
        ) from exc

    if not result["ok"]:
        raise HTTPException(
            status_code=502,
            detail=(
                f"GraphDB returned unexpected status code {result['status_code']} "
                f"for URL {result['url']}"
            ),
        )

    return {
        "synced": True,
        "graph_iri": STATUS_GRAPH_IRI,
        **result,
    }


__all__ = [
    "app",
    "engine",
    "ReasonerEngine",
    "build_status_insert_query",
    "push_statuses_to_graphdb",
]
