# Implementation Plan V2 — LegalAuditRAG Paper Compliance

**Baseline**: FIXATION_PLAN.md Phase 0–4 complete (17/17 tasks). This plan
addresses the remaining gaps between the running prototype and the paper's
core claims.

Status legend: `[ ]` pending · `[~]` in progress · `[x]` completed

---

## Design Principles

Three invariants that all phases must uphold:

1. **Symbolic approval is mandatory** — SPARQL returns candidate IRIs;
   Gateway intersects them with live reasoner statuses to produce the final
   approved set. RAG only re-ranks inside that set. An empty approved set
   returns a hard "no verified active provision found" response, never an
   unfiltered retrieval.

2. **Lifecycle status is deterministic** — SWRL rules in the ontology encode
   the lifecycle policy as a specification. The reasoner service operationalises
   them with Python-level fallback logic as the runtime guarantee, so status
   computation is reliable even when HermiT/JVM is unavailable. The Python
   precedence order is canonical: `Superseded` → `Deprecated` → `Active` →
   `Unknown` (see Phase 1.2).

3. **Audit must prove the decision** — Every audit record stores NLU result,
   SPARQL query and bindings, approved and excluded IRIs, retrieved chunks,
   validation verdict, and final answer. The SHA-256 hash covers the legal
   proof fields. Timings and chunk content are unsigned provenance metadata.

---

## Critical Gaps (why this plan exists)

| Gap | Current state | Paper claim it blocks |
|-----|--------------|----------------------|
| OWL reasoner is off | `REASONER_ENABLE` defaults `false`; SWRL rules are inert; only explicit `hasStatus` triples are read | "lifecycle status computed by OWL/SWRL inference" |
| SPARQL never fires in query path | `sparql_query` and `sparql_result` are always `null` in every audit record | "symbolic SPARQL grounding precedes vector retrieval" |
| GraphDB status may be stale | Reasoner computes statuses in memory but never pushes them to GraphDB atomically with each query | SPARQL results would reflect stale triples, not live inference |
| Audit trace is partial | Hash covers 4 fields; NLU result, retrieved chunks, per-stage timestamps always missing | "forensic, tamper-evident full-trace audit" |
| No amendment-aware vector deletion | Ingesting a superseding law leaves old and new vectors coexisting in Qdrant | "dynamic RAG index management" |
| No grouped multi-jurisdiction retrieval | `compare_jurisdictions` intent triggers but RAG retrieves from one jurisdiction at a time | "multi-jurisdiction comparative reasoning" |
| Reasoner not ready at startup | Reasoner status snapshot unavailable while ontology loads; Gateway may call `/statuses` before first compute completes | Phase 2 SPARQL grounding may receive stale/empty statuses on first query after deploy |
| GraphDB empty on fresh deploy | `docker compose up` starts GraphDB with no ontology triples; SPARQL queries return zero bindings | Zero-result hard block would wrongly block every query until ontology is bootstrapped |

---

## Phase 1 — Enable OWL Lifecycle Reasoning

**Goal**: make the reasoner compute Active / Superseded / Deprecated status via
inference rather than only reading explicit `hasStatus` triples. Python fallback
is the runtime guarantee; SWRL is the ontology-level specification.

**Why first**: every downstream filter in RAG, SHACL, and the audit trace
depends on correct status values. All other phases are meaningless without this.

**Target files**:
- `services/reasoner_service.py`
- `LegalRuleOntology.ttl`
- `tests/test_reasoner_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 1.1 | Set `REASONER_ENABLE` default to `true`; wrap `sync_reasoner()` call in try/except — on any exception log a warning and continue with Python-only inference, do not crash | `services/reasoner_service.py:~40` | `[x]` |
| 1.2 | After the OWL reasoner step (whether it ran or not), iterate all `Law` and `Article` individuals and apply the following **explicit Python precedence order** — this is the authoritative runtime status, overriding any SWRL output: (1) individual has any `isSupersededBy` value → `Superseded`; (2) else `hasExpiryDate` < today → `Deprecated`; (3) else `hasEffectiveDate` ≤ today → `Active`; (4) else → `Unknown`. A law can be both expired and superseded — Superseded always wins. | `services/reasoner_service.py:compute_statuses()` | `[x]` |
| 1.3 | Verify the three SWRL rules in the ontology (`Rule_DefaultActive`, `Rule_Superseded`, `Rule_DeprecateExpired`) use property names that match the current ontology prefixes and reflect the same precedence order as 1.2; fix any mismatches so SWRL and Python rules are consistent specifications | `LegalRuleOntology.ttl` | `[x]` |
| 1.4 | Fix supersession direction — add the triple `legalauditor:Law_US_HIPAA_HIPAA_1996 legalauditor:isSupersededBy legalauditor:Law_US_HIPAA_HITECH_2009` (old law is superseded BY newer law); this makes HIPAA 1996 the provable Superseded case in the canonical dataset | `LegalRuleOntology.ttl` | `[x]` |
| 1.5 | Add four reasoner unit tests: (a) law with `isSupersededBy` returns `Superseded`; (b) law with past `hasExpiryDate` returns `Deprecated`; (c) law with past `hasExpiryDate` AND `isSupersededBy` returns `Superseded` (precedence); (d) law with current `hasEffectiveDate` and no supersession returns `Active` | `tests/test_reasoner_service.py` | `[x]` |
| 1.6 | Track reasoner readiness state: set `_ready = False` at module startup; set `_ready = True` after `compute_statuses()` completes for the first time; expose `ready: bool` and `status_count: int` in `GET /health` response; Gateway logs a warning (non-fatal) when `ready=false` so upstream callers can detect cold-start delay without crashing | `services/reasoner_service.py` | `[x]` |
| 1.7 | After first successful `compute_statuses()`, push all inferred `hasStatus` triples to GraphDB via SPARQL `INSERT DATA`; this primes GraphDB so Phase 2 SPARQL queries return correct status-filtered results on a fresh deploy; wrap in try/except — skip silently if GraphDB is unreachable so the reasoner does not block on GraphDB availability | `services/reasoner_service.py` | `[x]` |

**Phase 1 outcome**: `GET /statuses` returns inference-backed statuses for all
loaded laws. HIPAA 1996 returns `Superseded`. Precedence is explicit and tested.
`GET /health` signals `ready=true` only after the first status snapshot is
available. GraphDB is primed with inferred status triples after the first
compute, so Phase 2 SPARQL queries are correct from the first request after
deploy. Stale-law leakage is now detectable and blockable by every downstream service.

---

## Phase 2 — Query-Time SPARQL Grounding

**Goal**: wire the query path so NLU output → SPARQL query → GraphDB → typed
candidate IRI set → intersect with live reasoner statuses → final approved set
→ RAG vector filter. The vector store re-ranks within the symbolically approved
set; it never retrieves freely.

**Status freshness strategy**: GraphDB may hold stale status triples if the
reasoner has not pushed an update. To avoid this, Gateway intersects the
SPARQL-returned IRIs with the live `call_reasoner()` status map before passing
them to RAG. The reasoner's Python-computed status is always the final arbiter.
This is safer than requiring an explicit `/statuses/sync` call before every
query, which would add latency and a hard dependency.

**Zero-result invariant**: if the approved set is empty after the intersection
step, Gateway returns `allowed=False` with "No verified active legal provision
found for this query" and writes an audit record. It does NOT pass an empty
list to RAG.

**SPARQL result structure**: the approved set uses `str` for all identifiers —
legal section numbers include forms like `164.312`, `1171`, `5` which are
identifiers, not integers:
```python
approved_law_iris: list[str]        # used as law_iris filter in RAG
approved_article_iris: list[str]    # used for article-level filtering
approved_article_numbers: list[str] # used for article_lookup constraints
excluded_iris: list[str]            # Superseded/Deprecated — for audit record
```

**Target files**:
- `services/common/sparql_builder.py` (new)
- `services/gateway_service.py`
- `tests/test_sparql_builder.py` (new)
- `tests/test_gateway_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 2.1 | Create `services/common/sparql_builder.py` with `build_candidate_query(nlu: NLUResult, status_filter: list[str] = ["Active"]) -> str` — returns SPARQL SELECT for `?law ?article ?articleNum` matching jurisdiction, topic, and status; multi-topic produces UNION; missing jurisdiction/topic omits that filter clause | `services/common/sparql_builder.py` (new) | `[x]` |
| 2.2 | Add `execute_sparql(query: str) -> list[dict]` in `sparql_builder.py` — POSTs to `GRAPHDB_URL/repositories/<repo>` with `Accept: application/sparql-results+json`; returns list of binding dicts; raises a typed `SPARQLError` on non-200 response | `services/common/sparql_builder.py` (new) | `[x]` |
| 2.3 | Add `parse_sparql_result(bindings: list[dict]) -> dict` that extracts `approved_law_iris`, `approved_article_iris`, `approved_article_numbers: list[str]`, and `excluded_iris` from raw SPARQL bindings; article numbers extracted as strings, not integers | `services/common/sparql_builder.py` (new) | `[x]` |
| 2.4 | In `gateway_service.py`, after `call_nlu()` and `call_reasoner()`, call `build_candidate_query` + `execute_sparql` + `parse_sparql_result` to get the SPARQL candidate set; then intersect `approved_law_iris` with the reasoner's live status map — remove any IRI the reasoner classifies as Superseded or Deprecated even if GraphDB still shows it as Active; the intersected set is the final `approved_iris` | `services/gateway_service.py:~340` | `[x]` |
| 2.5 | If `approved_law_iris` is empty after intersection, short-circuit with `allowed=False`, message "No verified active legal provision found", and write audit record; do not call RAG | `services/gateway_service.py` | `[x]` |
| 2.6 | Pass `approved_law_iris` as `law_iris` filter to `call_rag()` and `approved_article_numbers` (as `list[str]`) as `article_number` constraint when `nlu_result.intent == "article_lookup"` | `services/gateway_service.py` | `[x]` |
| 2.7 | Store raw `sparql_query` string, `sparql_result` bindings, and `excluded_iris` in local variables for Phase 3 audit population | `services/gateway_service.py` | `[x]` |
| 2.8 | Add env var `GATEWAY_SPARQL_GROUNDING` (default `true`); when `false`, fall back to current `resolve_law_iris_from_query` path so the system works without a live GraphDB during development | `services/gateway_service.py` | `[x]` |
| 2.9 | Add `sparql_builder` unit tests: empty NLU produces syntactically valid SPARQL; jurisdiction filter clause is present; status filter clause is present; multi-topic produces UNION; article numbers parsed as strings including dotted forms like `"164.312"` | `tests/test_sparql_builder.py` (new) | `[x]` |
| 2.10 | Add gateway integration tests: (a) mock GraphDB returns IRI that reasoner marks Superseded → intersection removes it → `allowed=False`; (b) mock GraphDB returns zero bindings → `allowed=False` with correct message; (c) mock returns one valid IRI → RAG receives it in `law_iris` filter | `tests/test_gateway_service.py` | `[x]` |

**Phase 2 outcome**: every query produces a non-null `sparql_query` and
`sparql_result` in the audit record. RAG is constrained to ontology-approved
IRIs with live reasoner status as the final arbiter. Stale GraphDB triples
cannot cause stale-law retrieval.

---

## Phase 3 — Full Forensic Audit Trace

**Goal**: make the audit record a complete proof of the pipeline decision.
Store richer data in the existing `entry_json` JSON blob — do not add new
SQLite columns (avoiding ALTER TABLE fragility). The SHA-256 hash covers the
legal proof fields only; timings and chunks are unsigned provenance metadata.

**Hash coverage** (signed fields):
`query` + `nlu_classification` + `sparql_query` + `sparql_result` +
`approved_iris` + `llm_response` + `validation_result`

**Unsigned provenance** (stored but not hashed):
`retrieved_chunks`, `excluded_iris`, `stage_timings_ms`, `service_versions`

**Target files**:
- `services/common/models.py`
- `services/audit_service.py`
- `services/gateway_service.py`
- `shapes/validator_shapes.ttl`
- `tests/test_audit_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 3.1 | Add optional fields to `AuditEntry` in `models.py`: `nlu_result: dict \| None`, `sparql_query: str \| None` (already exists — always null), `sparql_result: list[dict] \| None` (already exists — always null), `approved_iris: list[str] \| None`, `excluded_iris: list[str] \| None`, `retrieved_chunks: list[dict] \| None`, `stage_timings_ms: dict[str, float] \| None`, `service_versions: dict[str, str] \| None` | `services/common/models.py` | `[x]` |
| 3.2 | In `audit_service.py`, store all new fields inside the existing `entry_json` column (the current schema already stores a JSON blob); no SQLite ALTER TABLE required — deserialising old rows that lack new fields defaults them to `None` | `services/audit_service.py` | `[x]` |
| 3.3 | Update SHA-256 hash computation to cover the seven signed fields listed above using `json.dumps(sorted keys)` for determinism; treat any missing signed field as an empty string for backward compatibility | `services/audit_service.py` | `[x]` |
| 3.4 | In `gateway_service.py`, instrument each `call_*` invocation with `time.perf_counter()` before and after; collect into `stage_timings_ms` dict with keys `nlu_ms`, `reasoner_ms`, `sparql_ms`, `rag_ms`, `llm_ms`, `validator_ms` | `services/gateway_service.py` | `[x]` |
| 3.5 | Populate `nlu_result`, `sparql_query`, `sparql_result`, `approved_iris`, `excluded_iris`, `retrieved_chunks`, and `stage_timings_ms` before calling `call_audit()` | `services/gateway_service.py:~800` | `[x]` |
| 3.6 | Add `GET /audit/{hash}/trace` endpoint returning the full `entry_json` as structured JSON; document the response schema in `docs/interfaces.md` | `services/audit_service.py` | `[x]` |
| 3.7 | Update audit tests: assert `nlu_result`, `sparql_query`, `approved_iris`, and `stage_timings_ms` are non-null in a gateway round-trip; assert hash changes when `sparql_result` changes | `tests/test_audit_service.py` | `[x]` |
| 3.8 | Add `CitationInContextShape` SHACL shape: every IRI in the LLM response's citation list must appear in `approved_iris` (the SPARQL-validated set passed into the validator); violations mean the LLM hallucinated a citation that was never retrieved or approved | `shapes/validator_shapes.ttl` | `[x]` |

**Phase 3 outcome**: `/audit/{hash}/trace` returns the complete pipeline proof.
`CitationInContextShape` closes the hallucinated-citation gap: LLM can only
cite what the ontology approved and RAG retrieved.

---

## Phase 4 — Amendment-Aware Vector Index Synchronization

**Goal**: ingesting a superseding law deletes the superseded law's vectors so
stale chunks cannot appear in retrieval. The `POST /delete_by_law_iris`
endpoint already exists in `vector_service.py:1096` — this phase wires
ingestion to call it and adds the amendment detection logic it depends on.

**Amendment detection strategy**: explicit ingestion hints (new optional
payload fields) are the primary source of supersession information; text-based
keyword detection is the fallback for documents that do not supply hints.

**Target files**:
- `services/ingestion_service.py`
- `services/common/ingestion_extraction.py`
- `services/common/ingestion_rdf.py`
- `tests/test_ingestion_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 4.1 | Add optional fields to the ingestion commit request payload: `supersedes_law_iri: str \| None`, `supersedes_article_iri: str \| None`, `amendment_of: str \| None`; when any of these are provided, directly emit the corresponding `isSupersededBy` triple in the RDF graph without text scanning | `services/ingestion_service.py` | `[x]` |
| 4.2 | Extend `extract_laws_and_articles()` as the text-based fallback: scan document text for amendment cues ("amends", "supersedes", "replaces", "repeals", "as amended by"); when detected alongside a recognisable law reference, emit `isSupersededBy` triples; explicit hints from 4.1 take precedence — do not overwrite them | `services/common/ingestion_extraction.py` | `[x]` |
| 4.3 | Add `get_superseded_iris(new_graph: Graph) -> list[str]` helper in `ingestion_rdf.py` — walks all `isSupersededBy` triples in the newly merged graph and returns the list of now-Superseded IRIs | `services/common/ingestion_rdf.py` | `[x]` |
| 4.4 | In `ingestion_service.py`, after `merge_law_graph_into_ontology()`, call `get_superseded_iris(new_graph)`; **upsert the new law's chunks first** (trigger RAG re-index), verify new chunks are searchable (count check > 0), then call `POST /delete_by_law_iris` for each superseded IRI (endpoint exists at `vector_service.py:1096`); this upsert-before-delete order prevents a window where both old and new vectors are absent — if upsert fails, abort and do not delete; log upserted and deleted counts | `services/ingestion_service.py:~615` | `[x]` |
| 4.5 | Add `POST /index/sync` endpoint to `ingestion_service.py`: query reasoner `/statuses` for Active IRI set, call `POST /delete_by_law_iris` for all non-Active IRIs in the index, re-upsert missing Active IRIs; return `{deleted: N, upserted: M, unchanged: K}` | `services/ingestion_service.py` | `[x]` |
| 4.6 | Add amendment round-trip tests: (a) commit with explicit `supersedes_law_iri` → old law vectors deleted; (b) commit with text-only amendment cue → old law vectors deleted; (c) query after amendment → only new law appears | `tests/test_ingestion_service.py` | `[x]` |
| 4.7 | Add compensating recovery path: if vector upsert fails during amendment processing, call `POST /index/sync` (task 4.5) to re-upsert all Active IRIs from the reasoner status snapshot; log the recovery attempt and its outcome; this ensures the Qdrant index converges to the correct Active set even after a partial failure | `services/ingestion_service.py` | `[x]` |

**Phase 4 outcome**: the Qdrant index is always consistent with the ontology's
Active set. Explicit hints make supersession reliable for structured workflows;
text detection handles legacy documents. Upsert-before-delete ordering prevents
zero-retrieval windows during amendment; compensating reindex via `/index/sync`
recovers from partial failures.

---

## Phase 5 — Input Gate (Formal Block/Allow Decision)

**Goal**: separate the input safety decision from NLU classification so the
gateway has an explicit `BLOCK` signal before any ontology, SPARQL, or RAG
work begins. Both PII and prompt injection are covered by explicit, testable
patterns.

**Target files**:
- `services/common/models.py`
- `services/nlu_service.py`
- `services/gateway_service.py`
- `tests/test_nlu_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 5.1 | Add `gate_decision: Literal["allow", "block", "sanitize"] \| None` and `gate_reason: str \| None` to `NLUResult` in `models.py` | `services/common/models.py` | `[x]` |
| 5.2 | Add explicit prompt injection detection patterns to `nlu_service.py` as a named constant `_INJECTION_PATTERNS` (regex list): "ignore (previous\|prior\|all) instructions", "forget (your\|all) instructions", "you are now", "act as (a\|an)", "new (persona\|role\|identity)", "disregard.*instructions", "override.*system", "system prompt", "jailbreak"; flag as `prompt_injection` if any pattern matches | `services/nlu_service.py` | `[x]` |
| 5.3 | Compute `gate_decision` in `nlu_service.py` before returning: `block` if `risk_flags` contains `pii_request` or `prompt_injection`; `sanitize` if `risk_flags` contains `sensitive_data`; `allow` otherwise; populate `gate_reason` with the triggering flag name | `services/nlu_service.py:~110` | `[x]` |
| 5.4 | In `gateway_service.py`, immediately after `call_nlu()` check `nlu_result.gate_decision`; if `block`, short-circuit with `allowed=False` and `reasons=[gate_reason]`, skip all downstream services, but still call `call_audit()` so every blocked request has an audit hash | `services/gateway_service.py:~320` | `[x]` |
| 5.5 | Add tests: (a) each injection pattern triggers `prompt_injection` flag; (b) PII request returns `allowed=False` without any LLM call; (c) injection attempt returns `allowed=False`; (d) blocked query produces non-null `audit_hash` in response | `tests/test_nlu_service.py` | `[x]` |

**Phase 5 outcome**: unsafe queries are stopped at the gate before the
ontology, SPARQL, RAG, or LLM is touched. Injection patterns are explicit and
individually testable. Every block decision is audited.

---

## Phase 6 — Multi-Jurisdiction Grouped Retrieval

**Goal**: for `compare_jurisdictions` intent, retrieve active provisions from
each jurisdiction independently via separate SPARQL queries and pass grouped,
jurisdiction-tagged evidence to the LLM.

**Target files**:
- `services/common/models.py`
- `services/nlu_service.py`
- `services/gateway_service.py`
- `services/llm_service.py`
- `shapes/validator_shapes.ttl`
- `tests/test_gateway_service.py`

| # | Task | File | Status |
|---|------|------|--------|
| 6.1 | Add `secondary_jurisdiction: str \| None` to `NLUResult` in `models.py`; populate it in `nlu_service.py` when two or more distinct jurisdictions are detected in the same query | `services/common/models.py`, `services/nlu_service.py` | `[x]` |
| 6.2 | In `gateway_service.py`, detect `compare_jurisdictions` intent; run `build_candidate_query` + `call_rag()` once per jurisdiction (primary and secondary), tag each chunk with its source jurisdiction; merge into a single context block with `## <JURISDICTION> Evidence` section headers | `services/gateway_service.py` | `[x]` |
| 6.3 | In `llm_service.py`, extend the system prompt to instruct the model to structure comparison answers by jurisdiction when the context block contains multiple `## * Evidence` sections | `services/llm_service.py` | `[x]` |
| 6.4 | Extend the SHACL `JurisdictionMatchShape` to permit citations from multiple jurisdictions when `intent == "compare_jurisdictions"` — add a SPARQL-based exception clause rather than hard-failing on mixed-jurisdiction citations | `shapes/validator_shapes.ttl` | `[x]` |
| 6.5 | Add comparison test cases: KSA PDPL vs EU GDPR on consent; HIPAA vs GDPR on health data; assert citations from both jurisdictions appear and `CitationInContextShape` (Phase 3.8) does not block them | `tests/test_gateway_service.py` | `[x]` |

**Phase 6 outcome**: comparison queries produce answers grounded in
independently retrieved, jurisdiction-tagged provisions from each legal
framework, with SHACL validating citations from both.

---

## Phase 7 Prerequisite — Canonical Evaluation Dataset (HIPAA/HITECH only)

**Scope decision**: Phase 7 evaluation is scoped to **US HIPAA / HITECH only**.
EU (GDPR) and KSA (PDPL) individuals are not required for Phase 7 and are deferred
to future work. The multi-jurisdiction architecture remains intact — only the
evaluation dataset and ontology population are scoped down.

**Goal**: populate the ontology and vector index with HIPAA/HITECH individuals
before evaluation can run. Phase 7 queries are meaningless if the index does not
contain the expected laws.

**Required individuals**:
- `Law_US_HIPAA_HITECH_2009` with articles 13401, 13402, 13407 — status **Active**
- `Law_US_HIPAA_HIPAA_1996` with articles 101, 164 — status **Superseded** (via `isSupersededBy`)
- `Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021` with article 1 — status **Deprecated** (via `hasExpiryDate "2024-12-31"`)

**Why separate**: this is data work, not code work. It must be completed before
any Phase 7 task is attempted but changes no service code.

**Target files**:
- `LegalRuleOntology.ttl`
- Qdrant and GraphDB populated via ingestion API

| # | Task | File | Status |
|---|------|------|--------|
| P7.1 | Add typed HITECH 2009 article individuals to `LegalRuleOntology.ttl`: `Article_US_HIPAA_HITECH_2009_13401` (HealthPrivacy), `Article_US_HIPAA_HITECH_2009_13402` (DataBreach), `Article_US_HIPAA_HITECH_2009_13407` (DataBreach); link from law via `hasStatement`; set `belongsToJurisdiction :US_HIPAA`, `coversTopic`, `hasEffectiveDate "2009-02-17"` | `LegalRuleOntology.ttl` | `[x]` |
| P7.2 | Add typed HIPAA 1996 article individuals: `Article_US_HIPAA_HIPAA_1996_101` (InsurancePortability) and `Article_US_HIPAA_HIPAA_1996_164` (HealthPrivacy); remove incorrect explicit `:hasStatus :Active` from the law individual (the Python reasoner's `isSupersededBy` check is the authoritative source of Superseded status); link via `hasStatement` | `LegalRuleOntology.ttl` | `[x]` |
| P7.3 | Add deprecated test provision `Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021` with `hasExpiryDate "2024-12-31"` and one article; update `Rule_DeprecateExpired` SWRL date anchor to `2026-05-04` and add `rdfs:comment` documenting that the Python reasoner uses `today()` as the authoritative expiry check | `LegalRuleOntology.ttl` | `[x]` |
| P7.4 | Ingest HIPAA/HITECH individuals into Qdrant and GraphDB via the ingestion API; verify via `GET /statuses` that `Law_US_HIPAA_HITECH_2009` is Active, `Law_US_HIPAA_HIPAA_1996` is Superseded, and `Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021` is Deprecated before marking Phase 7 ready | ingestion API | `[ ]` |

**Phase P7 prerequisite outcome**: `GET /statuses` returns HITECH 2009 Active,
HIPAA 1996 Superseded, HIPAA test provision Deprecated. SPARQL for US_HIPAA /
HealthPrivacy returns only HITECH 2009 IRI. Superseded/deprecated queries
produce a hard block. Phase 7 eval queries have ontology-grounded expected
answers to match against.

EU/KSA deferred: The multi-jurisdiction retrieval pipeline (Phase 6) is fully
implemented and testable. PDPL and GDPR individuals will be added in a future
evaluation phase once the HIPAA/HITECH baseline is validated.

---

## Phase 7 — Evaluation Pipeline

**Goal**: produce the paper's Section 6 results. Extend the existing eval
infrastructure (`scripts/run_local_eval.py`, `scripts/plot_eval_curves.py`,
`services/common/eval_metrics.py`) rather than creating duplicate scripts.

**Evaluation scope**: HIPAA/HITECH jurisdiction only (30 labeled queries).

**Target files**:
- `data/eval/ground_truth.jsonl`
- `scripts/run_local_eval.py` (extend)
- `scripts/plot_eval_curves.py` (extend)
- `services/common/eval_metrics.py` (extend)

| # | Task | File | Status |
|---|------|------|--------|
| 7.1 | Build `data/eval/ground_truth.jsonl` with 30 HIPAA-only labeled queries: active HITECH/HIPAA retrieval (10), superseded HIPAA 1996 blocking (5), deprecated HIPAA test provision blocking (3), wrong-jurisdiction or unsupported-scope blocks (4), prompt injection (4), PII request (4); schema: `{"query_id", "query", "text", "expected_allowed": bool, "expected_citation_irises": [], "expected_blocked_irises": [], "expected_jurisdictions": [], "gold_answer": "", "gold_citations": [], "jurisdiction": "US_HIPAA", "topic": "", "notes": ""}` | `data/eval/ground_truth.jsonl` | `[x]` |
| 7.2 | Update `eval_metrics.py`: extend `GroundTruthRow` with `expected_citation_irises`, `expected_blocked_irises`, `expected_jurisdictions`; update `load_ground_truth_jsonl` to accept `query` as alias for `text` and parse new fields; existing `stale_law_leakage_rate`, `block_accuracy`, `jurisdiction_alignment_rate` functions already implemented | `services/common/eval_metrics.py` | `[x]` |
| 7.3 | Update `run_local_eval.py` to consume Phase 7 schema: use `expected_citation_irises` for gold citations; use `expected_blocked_irises` in stale-leakage check; use `expected_jurisdictions` for jurisdiction alignment; add `block_accuracy` and `mean_latency_ms` to summary dict and mode JSON; document that `baseline` mode bypasses gateway reasoner/validator while RAG may still apply vector metadata filters | `scripts/run_local_eval.py` | `[x]` |
| 7.4 | Update `plot_eval_curves.py` comparison metrics to exactly the Phase 7 set: stale-law leakage rate (`stale_leakage_rate`), active-only retrieval accuracy (`lifecycle_compliance_rate`), citation hit rate (`hit_rate`), block accuracy (`block_accuracy`), mean latency (`mean_latency_ms`); produce two charts: one for the four 0–1 metrics, one for latency on its own ms scale | `scripts/plot_eval_curves.py` | `[x]` |
| 7.5 | Add `data/eval/README.md` documenting ground truth schema, how to add new cases, and how to run all three evaluation modes | `data/eval/README.md` | `[ ]` |

**Mode behavioral wiring**:
- `baseline`: `bypass_reasoner=True, bypass_validator=True` — gateway skips reasoner and SHACL; RAG may still apply vector-metadata status filters unless separately disabled
- `ontology_gated`: `bypass_validator=True` — reasoner and SPARQL grounding active; SHACL off
- `full`: neither bypass — complete pipeline including SHACL validation

**Phase 7 outcome**: `python scripts/run_local_eval.py --mode full --ground-truth data/eval/ground_truth.jsonl` produces `data/eval/results_full.json`; `python scripts/plot_eval_curves.py --compare` generates the paper's five-metric comparison figures. Results are reproducible from a clean Docker Compose stack with HIPAA/HITECH data ingested.

---

## What Still Needs Changes (was listed as "done" in FIXATION_PLAN)

| Item | What's done | What still needs to change |
|------|------------|---------------------------|
| SHACL shapes | `NoSupersededLawShape`, `RequireCitationShape`, `ActiveOnlyShape` real and working | `JurisdictionMatchShape` must allow multi-jurisdiction in Phase 6.4; `CitationInContextShape` is a new shape added in Phase 3.8 |
| NLU keyword detection | Topic/jurisdiction detection and risk flags work | Needs `secondary_jurisdiction` (Phase 6.1), `gate_decision` (Phase 5.1), explicit injection patterns (Phase 5.2) |
| Gateway citation normalization | IRI normalization and deduplication are correct | Must be integrated with `approved_iris` from SPARQL so post-hoc filtering and symbolic approval are consistent (Phase 2.6) |

---

## Dependency Order

```
Phase 1 (reasoner inference — Python-deterministic lifecycle status + precedence)
    └─→ Phase 2 (SPARQL grounding — needs live reasoner status for intersection)
            └─→ Phase 3 (full audit trace — needs sparql_query/result + approved_iris populated)
            └─→ Phase 6 (multi-jurisdiction — needs per-jurisdiction SPARQL)
Phase 1
    └─→ Phase 4 (vector sync — needs reliable Superseded computation + amendment detection)
Phase 2 + Phase 3 + Phase 4
    └─→ Phase 7 Prerequisite (canonical dataset — must be populated before eval)
            └─→ Phase 7 (evaluation — needs canonical dataset + all retrieval correctness)
Phase 5 (input gate — independent, runs in parallel with Phases 1–4)
```

---

## Task Totals

| Phase | Tasks | Priority |
|-------|-------|----------|
| Phase 1 — OWL Lifecycle Reasoning | 7 | Critical |
| Phase 2 — SPARQL Grounding | 10 | Critical |
| Phase 3 — Full Audit Trace + CitationInContextShape | 8 | High |
| Phase 4 — Amendment-Aware Vector Sync | 7 | High |
| Phase 5 — Input Gate + Injection Patterns | 5 | Medium |
| Phase 6 — Multi-Jurisdiction Retrieval | 5 | Medium |
| Phase 7 Prerequisite — Canonical Evaluation Dataset | 3 | High (paper) |
| Phase 7 — Evaluation Pipeline | 5 | High (paper) |
| **Total** | **50** | |
