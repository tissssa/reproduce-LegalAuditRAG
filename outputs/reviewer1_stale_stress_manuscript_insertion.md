# Retrieval-Only Stale-Law Stress Test

The stale-law stress test uses a controlled retrieval fixture designed to test lifecycle filtering under adversarial retrieval conditions. It is not reported as an additional legal-answering benchmark.

We added this retrieval-only stress test because the publication logs showed zero stale-law retrieval, which did not test behavior when active and inactive provisions are both present in the retrieval candidate space. The test uses 12 stress queries and a separate controlled fixture/index named `laws_stale_stress_test`. It does not call the LLM service, generate final answers, or run output validation over generated answers.

The fixture contains paired active and stale/historical chunks with similar wording. Each synthetic chunk is explicitly marked as stress-test data and is not presented as official legal text.

| System | Total stress queries | Queries with stale chunks retrieved | Stale chunks retrieved | Stale chunks cited | Stale exposure rate |
| --- | --- | --- | --- | --- | --- |
| Baseline RAG | 12 | 12 | 27 | N/A (retrieval-only) | 1.000 |
| Ontology-Gated RAG | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |
| Full System | 12 | 0 | 0 | N/A (retrieval-only) | 0.000 |

Baseline retrieval was exposed to stale provisions when inactive and active provisions were both present in the retrieval space. Ontology-Gated RAG and Full System retrieval-only excluded inactive provisions before vector ranking. Since no answer was generated, stale chunks cited is not applicable.

Limitation: This is a targeted retrieval stress test, not a full legal QA benchmark.
