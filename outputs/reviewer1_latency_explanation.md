# Reviewer 1 Latency Explanation

The per-query scored CSV files persist total latency (`latency_ms`). The local audit ledger (`data/audit/audit.db`) contains matching publication audit hashes with `stage_timings_ms` for NLU, reasoner, SPARQL grounding, RAG retrieval, LLM generation, and validator stages. Input-gate latency, reranking latency, and audit-write latency are not separately persisted in those stage timing payloads.

The Full System can appear faster than Baseline RAG because many unsafe, superseded, or wrong-jurisdiction queries are blocked by ontology or validator stages and therefore avoid expensive answer generation. Baseline RAG answers all 70 queries, including unsafe/unanswerable requests, so its latency distribution includes more full LLM-generation paths.

No full program rerun was required for the reported stage metrics. Minimum additional rerun only if audit-write latency or separately isolated reranking latency is required: metrics-only instrumentation export preserving `audit_ms` and rerank timing fields.

| System | Query subset | count | total latency p50 ms | total latency mean ms | total latency p95 ms | total latency std ms |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline RAG | all queries | 70 | 5781.276 | 6588.396 | 14158.498 | 4095.956 |
| Baseline RAG | answered queries | 70 | 5781.276 | 6588.396 | 14158.498 | 4095.956 |
| Baseline RAG | blocked queries | 0 | NOT LOGGED | NOT LOGGED | NOT LOGGED | NOT LOGGED |
| Baseline RAG | repaired queries | 0 | NOT LOGGED | NOT LOGGED | NOT LOGGED | NOT LOGGED |
| Ontology-Gated RAG | all queries | 70 | 4565.147 | 5070.599 | 14062.398 | 4984.109 |
| Ontology-Gated RAG | answered queries | 52 | 5315.134 | 6814.424 | 14777.817 | 4649.13 |
| Ontology-Gated RAG | blocked queries | 18 | 25.721 | 32.884 | 54.6 | 11.292 |
| Ontology-Gated RAG | repaired queries | 0 | NOT LOGGED | NOT LOGGED | NOT LOGGED | NOT LOGGED |
| Full System | all queries | 70 | 4694.682 | 5092.338 | 14118.516 | 4985.084 |
| Full System | answered queries | 34 | 6292.281 | 7716.923 | 14092.728 | 4642.912 |
| Full System | blocked queries | 36 | 114.609 | 2613.562 | 8978.411 | 3913.105 |
| Full System | repaired queries | 0 | NOT LOGGED | NOT LOGGED | NOT LOGGED | NOT LOGGED |