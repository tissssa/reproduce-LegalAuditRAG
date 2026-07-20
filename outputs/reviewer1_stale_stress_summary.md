# Reviewer 1 Retrieval-Only Stale-Law Stress Test Summary

The stale-law stress test uses a controlled retrieval fixture designed to test lifecycle filtering under adversarial retrieval conditions. It is not reported as an additional legal-answering benchmark.

| System | Total stress queries | Queries with stale chunks retrieved | Stale chunks retrieved | Stale chunks cited | Stale exposure rate |
| --- | --- | --- | --- | --- | --- |
| Baseline RAG | 12 | 12 | 27 | N/A (retrieval-only) | 1.000 |
| Ontology-Gated RAG | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |
| Full System | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |
