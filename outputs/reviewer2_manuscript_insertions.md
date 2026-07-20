# Reviewer 2 Manuscript Insertions

## Prototype-scale statistical limitation

The evaluation is a controlled prototype-scale benchmark over 70 HIPAA/HITECH/GDPR queries and four legal instruments. The results demonstrate behavior under this benchmark design but should not be interpreted as evidence of broad generalization to arbitrary jurisdictions, unseen legal domains, or production-scale legal corpora. We therefore report uncertainty intervals and paired tests as descriptive rigor for the benchmark rather than as proof of external validity.

## Bootstrap and confidence interval reporting

For each system and primary metric, we computed Wilson 95% binomial confidence intervals and bootstrap percentile intervals over query-level outcomes using 10,000 resamples. For example, Full System legal decision accuracy was 0.971 with Wilson 95% CI [0.902, 0.992], while Baseline RAG was 0.514 with Wilson 95% CI [0.400, 0.628]. These intervals quantify sampling uncertainty over the benchmark queries and make the small-sample limitation explicit.

## Annotation rubric and single-annotator limitation

The initial gold labels were created by one annotator, which limits claims about label reliability. To improve reproducibility, we provide a structured annotation rubric covering legal decision correctness, headline accuracy, citation correctness, jurisdiction alignment, lifecycle compliance, refusals, false blocks, unsafe false allows, comparison completeness, prompt-injection blocking, and PII/PHI blocking. We also provide a second-annotator CSV package without system outputs so that independent labels can be collected and Cohen's Kappa can be reported in a future revision.

## Hierarchical Recall@k definition

Strict Recall@k counts a hit only when a retrieved citation exactly matches the gold citation. Because the retrieval unit may be a finer-grained article, section, paragraph, or subchunk while the gold label may identify a broader legal source, we also report hierarchical Recall@k. Hierarchical Recall@k counts a hit when the retrieved evidence exactly matches the gold citation, is a child or descendant of the gold legal instrument or provision, or belongs to the same canonical parent legal source with matching jurisdiction/topic metadata. Under this definition, Full System Recall@k increases from 0.386 strict Recall@k to 0.514 hierarchical Recall@k.

## False-block explanation

The Full System's 2.86% false-block rate corresponds to two answerable comparative multi-jurisdiction queries (`compare-009` and `compare-010`). In both cases, the generated answer text contained substantive comparative reasoning, but the validator blocked release because citation extraction did not identify active evidence for every requested jurisdiction. This is a conservative failure mode: the system withholds under-supported multi-jurisdiction comparisons rather than releasing an answer with incomplete jurisdiction-specific citation support.

## Reproducibility and model configuration

The publication logs record the runtime LLM backend as `ollama / llama3.1:8b` with `num_predict=768` and `num_ctx=8192`. The local Ollama manifest for that model tag records GGUF quantization `Q4_K_M` (config digest `sha256:455f34728c9b5dd3376378bfb809ee166c145b0b4c1f1a6feca069055066ef9a`; model-layer digest `sha256:667b0c1932bc6ffc593ed1d03f895bf2dc8dc6df21db3042284a6f4416b06a29`). The vector layer uses BAAI/bge-m3 embeddings, Qdrant v1.12.3 over the `laws` collection, GraphDB 10.8.0 as the triplestore, and pySHACL for closed-world validation. The evaluation used top-k 10 retrieval and hierarchical article chunking with 120-220 token paragraph subchunks and 30-token overlap. Hardware was not present in the logs and should be added manually to the final manuscript if available.

## Scalability and complexity

The current prototype does not prove scalability beyond the four-instrument evaluation corpus. OWL/SWRL materialization can become expensive with graph size and rule complexity, so production deployments should use bounded monotonic rules, incremental materialization, and indexed lifecycle properties. Lifecycle resolution should be closed-world, incremental, and batched. SHACL validation should operate on compact query-specific validation graphs rather than the full ontology. Vector retrieval should scale through metadata pre-filtering by jurisdiction, lifecycle status, topic, and law family, while index synchronization should use incremental upserts/deletes. Audit logs grow linearly with query volume and require partitioning, hash chaining, and retention policy.

## PROV-O mapping

The current audit ledger is mappable to W3C PROV-O, but it does not yet export PROV-O RDF. The user query, retrieved evidence, generated answer, and validation decision can be represented as `prov:Entity` instances; retrieval, ontology reasoning, LLM generation, and output validation can be represented as `prov:Activity` instances; and the retriever, LLM backend, validator, and audit service can be represented as `prov:Agent` instances. The timestamp maps to `prov:generatedAtTime`, while the hash should be represented as custom integrity metadata rather than a full forensic admissibility claim.
