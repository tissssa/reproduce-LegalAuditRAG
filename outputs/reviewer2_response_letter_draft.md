# Reviewer 2 Response Letter Draft

## Comment 1: The 70-query dataset is small; add confidence intervals and bootstrap testing

Author response: We added Wilson 95% binomial confidence intervals and bootstrap percentile intervals using 10,000 resamples over query-level outcomes. We explicitly state that these intervals apply to a controlled prototype-scale benchmark and do not prove generalization.

Manuscript change made: Added prototype-scale statistical limitation and confidence interval reporting text.

Data/table/figure generated: `outputs/reviewer2_confidence_intervals.csv`, `outputs/reviewer2_bootstrap_intervals.csv`, `outputs/reviewer2_statistics_summary.md`, and `outputs/fig_reviewer2_confidence_intervals.png`.

Full rerun avoided: Yes. No full program rerun was required; all statistics were computed from existing query-level results.

## Comment 2: Gold labels were created by one annotator

Author response: We added a reproducible annotation rubric and prepared a second-annotator CSV package that excludes system outputs to reduce bias. We also added instructions for computing Cohen's Kappa after second annotation.

Manuscript change made: Added single-annotator limitation and rubric description.

Data/table/figure generated: `outputs/reviewer2_annotation_rubric.md`, `outputs/reviewer2_second_annotator_package.csv`, and `outputs/reviewer2_inter_annotator_instructions.md`.

Full rerun avoided: Yes. No generation rerun is needed. Missing data: second annotator labels are not yet available; minimum next step is manual annotation of the generated CSV.

## Comment 3: Full System Recall@k is low at 38.57%

Author response: We added hierarchical Recall@k to account for retrieved article/section/subchunk descendants of broader gold legal sources. Full System strict Recall@k is 0.386 and hierarchical Recall@k is 0.514.

Manuscript change made: Added hierarchical Recall@k definition and result text.

Data/table/figure generated: `outputs/reviewer2_recall_strict_vs_hierarchical.csv`, `outputs/reviewer2_hierarchical_recall_by_category.csv`, `outputs/reviewer2_hierarchical_recall_summary.md`, and `outputs/fig_reviewer2_strict_vs_hierarchical_recall.png`.

Full rerun avoided: Yes. Retrieval logs were available in existing `results_*.jsonl` files.

## Comment 4: Scalability beyond four legal instruments is unclear

Author response: We added a technical discussion of scaling risks and mitigations for OWL/SWRL, lifecycle resolution, triplestore/SPARQL, SHACL validation, vector retrieval, index synchronization, reranking, and audit storage.

Manuscript change made: Added scalability and complexity discussion.

Data/table/figure generated: `outputs/reviewer2_scalability_analysis.md`.

Full rerun avoided: Yes. This is a manuscript clarification based on architecture and existing code.

## Comment 5: LLM/model details must be in the main manuscript

Author response: We extracted runtime model and system configuration from result logs and configuration files. The logs record `ollama / llama3.1:8b`, `num_predict=768`, `num_ctx=8192`, BAAI/bge-m3 embeddings, Qdrant, GraphDB, and pySHACL.

Manuscript change made: Added reproducibility/model configuration paragraph.

Data/table/figure generated: `outputs/reviewer2_reproducibility_table.csv` and `outputs/reviewer2_reproducibility_table.md`.

Full rerun avoided: Yes. We recovered the quantization scheme from the local Ollama manifest for the logged `llama3.1:8b` tag: GGUF `Q4_K_M` (config digest `sha256:455f34728c9b5dd3376378bfb809ee166c145b0b4c1f1a6feca069055066ef9a`; model-layer digest `sha256:667b0c1932bc6ffc593ed1d03f895bf2dc8dc6df21db3042284a6f4416b06a29`). Hardware remains unavailable from the run logs.

## Comment 6: Explain the 2.86% false block rate

Author response: We identified the two false blocks (`compare-009` and `compare-010`). Both are comparative multi-jurisdiction queries blocked by `CitationExtractionIncomplete` because citation extraction did not recover active evidence for every requested jurisdiction.

Manuscript change made: Added false-block explanation emphasizing conservative blocking due to incomplete jurisdiction-specific citation support.

Data/table/figure generated: `outputs/reviewer2_false_block_cases.csv`, `outputs/reviewer2_false_block_analysis.md`, and `outputs/fig_reviewer2_false_blocks_by_category.png`.

Full rerun avoided: Yes. Existing scored CSV and raw JSONL logs contained the needed evidence.

## Comment 7: Map the audit ledger to W3C PROV-O

Author response: We mapped current audit fields to PROV-O concepts and clarified that the current schema is mappable to PROV-O but does not yet export PROV-O RDF.

Manuscript change made: Added PROV-O mapping paragraph with future-work wording.

Data/table/figure generated: `outputs/reviewer2_prov_o_mapping.md`.

Full rerun avoided: Yes. This was derived from the current audit schema and audit ledger fields.
