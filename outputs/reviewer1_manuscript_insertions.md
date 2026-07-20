# Reviewer 1 Manuscript Insertions

## OWL/SWRL/SHACL/procedural coordination

The system separates legal knowledge representation, closed-world validation, and lifecycle control. OWL/RDF stores legal entities, jurisdictions, topics, citations, and lifecycle assertions, while SPARQL grounding retrieves candidate legal authorities from the graph. SWRL-style rule logic is used only for monotonic ontology enrichment and classification; it is not used to infer that a provision is active merely because no supersession fact is present. The lifecycle gate is therefore implemented procedurally as an explicit status intersection: only provisions whose status is asserted or resolved as `Active` are approved for retrieval or citation, and `Superseded`, `Deprecated`, `Expired`, or `Unknown` authorities are excluded or blocked according to policy. SHACL is reserved for closed-world output validation after generation, where the candidate answer, citations, NLU risks, approved IRIs, retrieved chunks, and lifecycle statuses are materialized as a validation graph.

## Output validation graph construction

For each generated answer, the gateway constructs a SHACL validation request containing the user query, NLU result, cited IRIs, reasoner lifecycle statuses, SPARQL-approved IRIs, and retrieved chunks. The validator converts this request into an RDF data graph with an `ex:Answer` node, `ex:citesLaw` links, jurisdiction literals, lifecycle status triples, approved-law triples, and risk indicators for PII/PHI and prompt injection. SHACL shapes and companion policy checks then test whether citations are active, within the approved evidence set, jurisdictionally aligned, and free of unsafe disclosure or injection patterns. A failed validation produces a block attributed to the validator rather than silently releasing the answer.

## Coverage vs trustworthiness tradeoff

The ablation shows that stronger governance intentionally reduces coverage while improving refusal correctness. Baseline RAG answered all 70 queries (coverage 1.000) but falsely allowed 34 unsafe or unanswerable requests. Ontology-Gated RAG answered 52 of 70 queries (coverage 0.743), correctly refused 18 requests, and still falsely allowed 16 unsafe requests. The Full System answered 34 of 70 queries (coverage 0.486), correctly refused all 34 unsafe or unanswerable requests, and produced zero unsafe false allows; two answerable comparison queries were false blocks. Thus, the Full System trades lower answer coverage for materially higher trustworthiness and safe refusal behavior.

## Baseline configuration

All three modes used the same HIPAA/HITECH/GDPR corpus, the same 70-query benchmark, top-k retrieval of 10, Qdrant vector retrieval over the `laws` collection, BAAI/bge-m3 embeddings, and the same LLM backend recorded in the result logs (`ollama / llama3.1:8b`, `num_predict=768`, `num_ctx=8192`). Baseline RAG disabled the ontology reasoner and output validator and also disabled ontology filters during retrieval. Ontology-Gated RAG enabled the reasoner/SPARQL grounding and lifecycle-aware retrieval filters but bypassed the output validator. The Full System enabled both ontology grounding and SHACL/policy output validation. The pre-retrieval input gate was disabled for the publication ablation so that blocking could be attributed to the ontology reasoner or validator.

## Retrieval-level stale-law exposure

Retrieval logs in the per-query result JSONL files include every retrieved chunk and its lifecycle metadata. Across all 70 queries, Baseline RAG retrieved 350 active chunks and no superseded, deprecated, expired, or unknown-lifecycle chunks. Ontology-Gated RAG and the Full System each retrieved 358 active chunks and no stale chunks. Consequently, the number of queries with stale provisions retrieved was zero for all modes, stale chunks cited in final answers was zero, and stale provisions appearing in final answers was zero. This separates retrieval-level stale-law exposure from final-answer stale-law leakage and shows that the evaluated runs did not expose inactive law even before final citation validation.

## Latency explanation

The scored evaluation files provide total per-query latency, and the local audit ledger provides matched stage timings for NLU, reasoner, SPARQL grounding, retrieval, LLM generation, and validation. Baseline RAG had p95 total latency of 14158.498 ms because it answered all queries and therefore invoked the full generation path even for unsafe or unanswerable requests. Ontology-Gated RAG had p95 total latency of 14062.398 ms overall, but blocked-query p95 latency was only 54.600 ms because ontology blocks avoided generation. The Full System had p95 total latency of 14118.516 ms overall; answered-query p95 latency was 14092.728 ms, while blocked-query p95 latency was 8978.411 ms because validator blocks may occur after generation. The apparent speed advantage over Baseline RAG is therefore an artifact of mixed answered and blocked workloads rather than faster generation.

## Auditability limitation

The audit log provides tamper-evident traceability by storing a cryptographic hash over the request, grounding evidence, validation result, final answer, and related metadata. This supports integrity checking and reproducibility of the system trace, but it should not be described as full forensic admissibility. Forensic admissibility would require additional controls outside the prototype, including trusted timestamping, key management, chain-of-custody procedures, access-control evidence, and environment-level logging. The manuscript should therefore describe the audit layer as hash-based tamper evidence and traceability, not as a complete forensic evidence system.
