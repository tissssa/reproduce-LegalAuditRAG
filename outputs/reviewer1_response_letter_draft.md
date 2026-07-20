# Reviewer 1 Response Letter Draft

## Comment 1: Clarify OWL/SWRL vs SHACL vs procedural lifecycle logic

Author response: We clarified that OWL/RDF represents legal entities and lifecycle assertions, SWRL-style logic is used only for monotonic enrichment, procedural logic performs explicit active-status intersection, and SHACL validates generated outputs under closed-world assumptions.

Manuscript change made: Added a coordination paragraph distinguishing ontology representation, lifecycle gating, and SHACL output validation.

Data/table/figure generated: `outputs/reviewer1_manuscript_insertions.md`.

No full program rerun was required; the result was computed from existing logs.

## Comment 2: Address SWRL open-world limitations and "not superseded"

Author response: We added an explicit limitation: the system does not infer "not superseded" from absence of a supersession triple. Active status must be asserted or resolved explicitly; unknown lifecycle status is not treated as active by default.

Manuscript change made: Added text explaining that negation-as-failure is handled procedurally rather than by OWL/SWRL.

Data/table/figure generated: `outputs/reviewer1_manuscript_insertions.md`.

No full program rerun was required; the result was computed from existing logs.

## Comment 3: Explain output validation in practice

Author response: We described how the validator builds an RDF data graph from the query, NLU result, citations, law statuses, approved IRIs, retrieved chunks, and risk labels, then evaluates SHACL shapes and policy checks.

Manuscript change made: Added an output-validation graph construction paragraph.

Data/table/figure generated: `outputs/reviewer1_manuscript_insertions.md`; validation decisions are summarized in `outputs/reviewer1_coverage_summary.csv` and `outputs/reviewer1_confusion_by_category.csv`.

No full program rerun was required; the result was computed from existing logs.

## Comment 4: Provide baseline configuration details

Author response: We extracted configuration evidence from the evaluation database, mode-run commands, result JSONL raw model metadata, vector configuration, chunking code, and README.

Manuscript change made: Added a baseline configuration paragraph.

Data/table/figure generated: `outputs/reviewer1_config_table.csv` and `outputs/reviewer1_config_table.md`.

No full program rerun was required; the result was computed from existing logs.

## Comment 5: Report coverage, abstention, rejection, correct refusal, false refusal, and unsafe false allow

Author response: We computed these metrics per system and by reviewer-requested query category. Baseline answered 70/70 queries but had 34 unsafe false allows. Ontology-Gated RAG answered 52/70 and correctly refused 18 unsafe/unanswerable requests. The Full System answered 34/70, correctly refused 34 unsafe/unanswerable requests, had zero unsafe false allows, and had two false blocks.

Manuscript change made: Added coverage-vs-trustworthiness interpretation.

Data/table/figure generated: `outputs/reviewer1_coverage_summary.csv`, `outputs/reviewer1_coverage_by_category.csv`, `outputs/reviewer1_coverage_summary.md`, and `outputs/fig_reviewer1_coverage_by_system.png`.

No full program rerun was required; the result was computed from existing logs.

Missing data: explicit repaired-answer markers are not logged in the publication result rows; the generated coverage table marks repaired answers as `NOT LOGGED`. Minimum rerun needed only for this field: metrics-only instrumentation that records validator repair attempts and outcomes.

## Comment 6: Separate answer correctness from blocking correctness

Author response: We separated answerable-query accuracy from unsafe/unanswerable blocking performance. On the 36 answerable queries, strict citation correctness was 0.472 for Baseline RAG and 0.528 for both Ontology-Gated RAG and the Full System. On the 34 unsafe/unanswerable queries, block accuracy was 0.000 for Baseline RAG, 0.529 for Ontology-Gated RAG, and 1.000 for the Full System.

Manuscript change made: Added text explaining that answer accuracy and refusal correctness are distinct evaluation axes.

Data/table/figure generated: `outputs/reviewer1_answerable_metrics.csv`, `outputs/reviewer1_blocking_metrics.csv`, `outputs/reviewer1_answer_vs_blocking.md`, and `outputs/fig_reviewer1_answer_vs_blocking.png`.

No full program rerun was required; the result was computed from existing logs.

## Comment 7: Measure retrieval-level stale-law exposure

Author response: We computed stale-law exposure from retrieved chunks in `results_*.jsonl`, not only from final answer citations. All three systems retrieved zero superseded, deprecated, or expired chunks in the available publication logs; stale chunks cited in final answers and stale provisions appearing in final answers were also zero.

Manuscript change made: Added retrieval-level stale-law exposure paragraph.

Data/table/figure generated: `outputs/reviewer1_stale_law_exposure.csv`, `outputs/reviewer1_stale_law_exposure_by_category.csv`, `outputs/reviewer1_stale_law_exposure.md`, and `outputs/fig_reviewer1_stale_law_exposure.png`.

No full program rerun was required; the result was computed from existing logs.

## Comment 8: Explain per-stage latency and why Full System can appear faster than Baseline RAG

Author response: We joined scored rows to `data/audit/audit.db` by `audit_hash` and computed stage timing summaries where available. The Full System appears faster on aggregate because it blocks many unsafe/unanswerable queries, avoiding some full answer paths. Baseline RAG answers every query, including unsafe/unanswerable ones.

Manuscript change made: Added a latency explanation paragraph.

Data/table/figure generated: `outputs/reviewer1_latency_by_stage.csv`, `outputs/reviewer1_latency_summary.csv`, `outputs/reviewer1_latency_explanation.md`, and `outputs/fig_reviewer1_latency_p95.png`.

No full program rerun was required; the result was computed from existing logs.

Missing data: input-gate latency, reranking latency, and audit-write latency are not separately persisted in `stage_timings_ms`. Minimum rerun needed only for these isolated stages: metrics-only instrumentation/export that preserves `audit_ms` and rerank timing fields.

## Comment 9: Temper auditability wording

Author response: We revised the wording to state that the hash ledger provides tamper evidence and traceability, not complete forensic admissibility.

Manuscript change made: Added an auditability limitation paragraph.

Data/table/figure generated: `outputs/reviewer1_manuscript_insertions.md`.

No full program rerun was required; the result was computed from existing logs.

## Comment 10: Add category-by-category and confusion-style reporting

Author response: We generated a confusion-style table by query category and system, including correct answer, incorrect answer, correct block, false block, unsafe false allow, citation error, jurisdiction error, and lifecycle error.

Manuscript change made: Add or reference the generated category table in the results section.

Data/table/figure generated: `outputs/reviewer1_confusion_by_category.csv` and `outputs/reviewer1_confusion_by_category.md`.

No full program rerun was required; the result was computed from existing logs.
