# Reviewer 1 Stale Stress Inventory

## Relevant Code Paths

- `services/common/models.py`: `RAGRetrievalRequest.disable_ontology_filters`, `law_statuses`, and lifecycle metadata fields.
- `services/rag_service.py`: applies `status: Active` vector filters when ontology filters are enabled; baseline can disable ontology filters.
- `services/vector_service.py`: `SearchFilters.status` and payload `status` / `lifecycle_status` filtering.
- `services/common/legal_metadata.py`: maps vector payload lifecycle metadata into retrieval provenance.

## Relevant Data Files

- `data/eval/reviewer1_stale_stress/stale_stress_queries.jsonl`
- `data/eval/reviewer1_stale_stress/fixture_stale_laws.jsonl`
- `data/eval/hipaa_gdpr_publication_eval/results/results_*.jsonl`
- `LegalRuleOntology.ttl` (inspected; not modified)

## Existing Index / Collection Names

- Production collection: `laws`
- Retrieval-only stress logical index: `laws_stale_stress_test`

## Existing Stale Chunks

Prior publication retrieval logs contain 0 retrieved stale chunks. This is why a targeted stress fixture was needed.

## Temporary Fixture / Index Needed

Yes. The stress test uses a controlled local fixture and does not write to Qdrant or overwrite the production `laws` collection.
Stress queries: 12
Fixture chunks: 24
Active fixture chunks: 12
Stale fixture chunks: 12

## Exact Rerun Command Used

`python scripts/reviewer1_stale_law_stress_test.py --top-k 5`
