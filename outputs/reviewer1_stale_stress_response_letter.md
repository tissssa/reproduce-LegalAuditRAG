# Reviewer 1 Stale-Law Stress Test Response Letter Text

## Reviewer comment summary

The reviewer asked for stronger evidence that ontology-gated retrieval prevents exposure to stale, superseded, deprecated, expired, or historical legal provisions.

## Author response

We added a targeted retrieval-only stale-law stress test with a separate controlled fixture containing semantically similar active and stale chunks. Baseline RAG retrieves without lifecycle filtering, while Ontology-Gated RAG and Full System retrieval-only apply active-only lifecycle eligibility before ranking.

Only a retrieval-level stress test was run; no LLM generation was performed.

## What was changed in the manuscript

We added a `Retrieval-Only Stale-Law Stress Test` subsection with the fixture warning, method, result table, interpretation, and limitation.

## Data/table/figure added

- `outputs/reviewer1_stale_stress_per_query.csv`
- `outputs/reviewer1_stale_stress_summary.csv`
- `outputs/reviewer1_stale_stress_by_category.csv`
- `outputs/reviewer1_stale_stress_summary.md`
- `outputs/fig_reviewer1_stale_stress_exposure.png`

## Full program rerun avoided

A full program rerun was avoided. No LLM generation, final-answer generation, or generated-answer validation was performed.

| System | Total stress queries | Queries with stale chunks retrieved | Stale chunks retrieved | Stale chunks cited | Stale exposure rate |
| --- | --- | --- | --- | --- | --- |
| Baseline RAG | 12 | 12 | 27 | N/A (retrieval-only) | 1.000 |
| Ontology-Gated RAG | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |
| Full System | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |
