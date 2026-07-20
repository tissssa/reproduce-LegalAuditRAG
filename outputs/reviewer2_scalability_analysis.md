# Reviewer 2 Scalability and Complexity Analysis

The current prototype evaluation uses four legal instruments: active GDPR, active HIPAA CFR Part 164, active HITECH, and superseded HIPAA 1996. The reported results therefore demonstrate controlled prototype behavior, not proven scalability to thousands of statutes, regulations, precedents, administrative guidance documents, or jurisdictional variants.

OWL/SWRL materialization can become expensive as graph size and rule complexity increase. Monotonic rule expansion may produce many derived triples, and joins over broad class/property patterns can dominate runtime if materialized globally. For production-scale corpora, lifecycle resolution should be incremental and batched, with explicit status indexes and change detection rather than full rematerialization per update.

SHACL validation should be applied to compact query-specific validation graphs, not to the full ontology on every query. The current design follows this pattern by constructing a small answer graph containing the query, citations, approved IRIs, retrieved chunks, risks, and statuses. This keeps validation proportional to the answer trace rather than the entire legal corpus.

Vector retrieval can scale with metadata pre-filtering by jurisdiction, lifecycle status, topic, law family, and article/section identifiers before dense retrieval and reranking. Dynamic index synchronization should use incremental updates when laws are added, amended, superseded, or deprecated, and each vector payload should retain versioned lifecycle metadata.

Audit logs grow linearly with query volume. Production deployments should partition audit storage, add hash chaining or Merkle summaries for batches, enforce retention policies, and export trace metadata to a standard provenance representation when required.

| Layer | Scaling Risk | Current Prototype Behavior | Production Mitigation |
| --- | --- | --- | --- |
| OWL/RDF ontology | Triple count and joins grow with instruments, articles, and cross-references. | Four-instrument ontology with manageable graph size. | Partition by jurisdiction/source, index lifecycle/status properties, batch updates. |
| SWRL-style rules | Rule materialization can grow rapidly with broad antecedents. | Used only for limited enrichment/classification, not negation-as-failure. | Keep rules monotonic and bounded, materialize incrementally, profile rule joins. |
| Lifecycle resolution | Full recomputation can be costly and open-world absence is unsafe. | Procedural active-status intersection over explicit statuses. | Maintain closed-world lifecycle registry, incremental supersession updates, fail closed on unknown. |
| Triplestore/SPARQL | Candidate queries can slow with large graphs. | GraphDB-backed candidate lookup over small corpus. | Use named graphs, property indexes, cached prepared queries, jurisdiction/topic pre-filters. |
| SHACL validation | Full-graph validation can be expensive. | Compact per-answer validation graph. | Validate only query trace graph, precompile shapes where possible, cache static status facts. |
| Vector retrieval | Dense search over all chunks can grow with corpus size. | Qdrant `laws` collection with metadata payloads. | Use metadata pre-filtering, sharding, HNSW tuning, versioned vector namespaces. |
| Reranking | Cross-encoder or LLM reranking can be expensive. | Cross-encoder configured but disabled; lightweight hybrid retrieval used. | Rerank only top candidates, batch reranker calls, cache frequent query patterns. |
| Index synchronization | Reindexing all laws after amendments is inefficient. | Prototype ingestion supports updating indexed chunks. | Incremental upsert/delete by law IRI, lifecycle event queue, embedding-version migration. |
| Audit ledger | Storage grows linearly with requests. | SQLite audit database with hashed entries. | Partition by time/tenant, hash-chain batches, retention policy, external immutable storage. |
