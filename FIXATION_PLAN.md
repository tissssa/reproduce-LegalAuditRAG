# Fixation Plan — LegalAuditRAG

Tracks implementation progress across all fix phases.
Status legend: `[ ]` pending · `[~]` in progress · `[x]` completed

---

## Phase 0 — Ontology Reset
**Goal**: Strip all polluted test law data from the ontology and supporting stores, leaving a clean schema ready for HIPAA ingestion.

| # | Task | File | Status |
|---|------|------|--------|
| 0.1 | Remove all `Law_*` and `Article_*` individuals from TTL; preserve schema skeleton (prefixes, ontology declaration, SHACL shapes, Status/Topic individuals) | `LegalRuleOntology.ttl` | `[x]` |
| 0.2 | Wipe Qdrant `laws` collection via REST API to remove stale chunks from sample laws | Qdrant `:6333` | `[x]` |
| 0.3 | Delete `data/audit/audit.db` so the audit trail is clean for HIPAA testing | `data/audit/audit.db` | `[x]` |

**Phase 0 outcome**: Clean ontology file with no law instances. Vector and audit stores reset.

---

## Phase 1 — HIPAA Ingestion Pipeline Fixes
**Goal**: Ensure HIPAA text uploaded through the UI is correctly parsed, assigned stable IRIs, and indexed with complete metadata.

| # | Task | File | Status |
|---|------|------|--------|
| 1.1 | Add explicit HIPAA detection branch to `_derive_law_id_for_session` — detect "health insurance portability", "hipaa", "42 usc" keywords and return stable ID `HIPAA_1996` | `services/ingestion_service.py:246` | `[x]` |
| 1.2 | Strip trailing periods from extracted HIPAA section numbers (`Sec. 101.` → num `101`) to prevent broken IRIs like `Article_US_HIPAA_HIPAA_1996_101.` | `services/common/ingestion_extraction.py:108` | `[x]` |
| 1.3 | Fix ASCII apostrophe prefix in HIPAA section headers — `''Sec. 701.` not matched because `[''\"«]*` covers Unicode quotes but not two consecutive ASCII `'` chars | `services/common/ingestion_extraction.py:109` | `[x]` |
| 1.4 | Add HIPAA detection branch to `resolve_law_iris_from_query` — keywords "hipaa", "health insurance portability", "hitech" → `law_iri("US_HIPAA", "HIPAA_1996")` | `services/common/law_resolution.py:15` | `[x]` |
| 1.5 | Add missing HIPAA topic keywords to `TOPIC_KEYWORDS`: `administrative simplification`, `medical record`, `minimum necessary`, `notice of privacy`, `security rule`, `privacy rule`, `hipaa`, `authorization`, `preexisting condition`, `health care fraud` | `services/common/ontology_config.py:47` | `[x]` |
| 1.6 | Add static HITECH 2009 individual and `isSupersededBy` triple to the reset ontology TTL so the Reasoner can compute `Superseded` status for original HIPAA provisions during testing | `LegalRuleOntology.ttl` | `[x]` |

**Phase 1 outcome**: HIPAA text uploaded via UI produces clean `Law_US_HIPAA_HIPAA_1996` IRI, all sections parsed correctly, all chunks indexed with topic metadata, law resolution works for HIPAA queries.

---

## Phase 2 — Multi-Topic Indexing Fix
**Goal**: Index articles under all their topics, not just the first, so HIPAA articles covering multiple domains (e.g. HealthPrivacy + FraudPrevention) are reachable from any matching query.

| # | Task | File | Status |
|---|------|------|--------|
| 2.1 | Remove `break` after first `NS.coversTopic` match; collect all topics; store primary topic in scalar `topic` field and full list in `topics` array in Qdrant payload | `services/common/ontology_indexer.py:83` | `[x]` |
| 2.2 | Apply same fix to `_build_chunks_from_laws` ingestion path — collect all detected topics per article, store primary + list | `services/ingestion_service.py:319` | `[x]` |

**Phase 2 outcome**: HIPAA articles with multiple topics appear in retrieval for any of their topic categories.

---

## Phase 3 — RAG Retrieval Accuracy Fixes
**Goal**: Ensure the LLM receives enough context chunks to produce complete, non-fragmented answers.

| # | Task | File | Status |
|---|------|------|--------|
| 3.1 | Raise `rerank_keep` minimum from 1 to 3 — only reduce to 1 for strict `_ARTICLE_ABOUT_RE` queries ("what is article X about") | `services/gateway_service.py:861` | `[x]` |
| 3.2 | Remove extractive summary bypass — delete the `if summary_mode` branch that calls `_extractive_summary`; route all queries through `call_llm` (prompt already has summary instructions) | `services/gateway_service.py:882` | `[x]` |
| 3.3 | Tighten `_OBLIGATION_QUERY_RE` — remove `\brequired\b` standalone trigger; keep only `(?:how\|what\|when)\s+must` and `\bshall\b` | `services/gateway_service.py:141` | `[x]` |
| 3.4 | Increase RAG candidate pool — for `legal_query` intent (with or without article constraint) request at least 5 chunks before reranking trims to 3; keep strict cap of 3 only for `article_lookup` intent | `services/gateway_service.py:335` | `[x]` |

**Phase 3 outcome**: LLM consistently receives 3 relevant chunks; summaries are LLM-synthesized not sentence-extracted; obligation mode no longer over-triggers the 1-chunk cap.

---

## Phase 4 — NLU Accuracy Fixes for HIPAA
**Goal**: Ensure HIPAA section references in queries are correctly detected and routed to targeted retrieval.

| # | Task | File | Status |
|---|------|------|--------|
| 4.1 | Extend `_detect_article_number` to match HIPAA section formats — `Section 164`, `Sec. 501`, `§ 1171` in addition to existing `Article X` pattern | `services/nlu_service.py:36` | `[x]` |
| 4.2 | Add `"hitech"` to law cues in `detect_intent` so HITECH section references also trigger `article_lookup` intent | `services/nlu_service.py:85` | `[x]` |

**Phase 4 outcome**: Queries referencing HIPAA/HITECH sections by number route to targeted article retrieval instead of broad topic search.

---

## Progress Summary

| Phase | Total Tasks | Completed | Status |
|-------|-------------|-----------|--------|
| Phase 0 — Ontology Reset | 3 | 3 | `[x]` Complete |
| Phase 1 — HIPAA Ingestion | 6 | 6 | `[x]` Complete |
| Phase 2 — Multi-Topic Indexing | 2 | 2 | `[x]` Complete |
| Phase 3 — RAG Accuracy | 4 | 4 | `[x]` Complete |
| Phase 4 — NLU HIPAA Fixes | 2 | 2 | `[x]` Complete |
| **Total** | **17** | **17** | |

---

## Completion Log
_Updated after each phase is finished._

| Date | Phase | Notes |
|------|-------|-------|
| 2026-05-02 | Phase 0 | Reset TTL to schema-only (17 classes/properties/individuals preserved, all Law_*/Article_* removed, DataPrivacy/CrossBorderTransfer/jurisdiction individuals added explicitly). Qdrant `laws` collection deleted (API confirmed ok). `audit.db` deleted. |
| 2026-05-02 | Phase 1 | HIPAA ingestion pipeline fixed: stable `HIPAA_1996` law ID; trailing-period strip on section numbers; ASCII apostrophe regex fix; HIPAA+HITECH law resolution; 11 HIPAA topic keywords added; HITECH_2009 static individual + `isSupersededBy` triple added to TTL. |
| 2026-05-02 | Phase 2 | Multi-topic indexing fixed: `ArticleChunk.topics` field added; all ontology topics collected (no break); `topics` list injected into ingestion chunk dicts; `VectorPayload.topics` + `IndexChunk.topics` fields added; Qdrant filter changed to `should[topic==X OR topics contains X]` for backward-compat; FAISS filter updated to check `chunk.topics` list. |
| 2026-05-02 | Phase 3 | RAG accuracy fixed: `rerank_keep` always 3 (only 1 for strict "what is article X about" queries); extractive summary bypass removed (all queries go through `call_llm`); `_OBLIGATION_QUERY_RE` tightened (removed `\brequired\b`); RAG pool floored at 5 for non-`article_lookup` intents. |
| 2026-05-02 | Phase 4 | NLU HIPAA fixes: `_detect_article_number` extended to match `Section N`, `Sec. N`, `§ N` formats; `"hitech"` added to law cues so HITECH section references trigger `article_lookup` intent. All 17 tasks complete. |
