# Paper Section 6 Output Mapping

Use this file when transferring evaluation outputs into Section 6 of the paper.

## 6.1 Experimental Setup

Use:

- `scenario.md`
- `evaluation_modes.md`
- `results/mode_runs.json`
- `results/post_batch_manifest.json` if the Batch UI workflow was used

Report:

- system components: Gateway, NLU, Reasoner, RAG, LLM, Validator, Audit
- legal sources: HIPAA/HITECH and GDPR
- evaluation modes: baseline, ontology-gated, full system
- model/provider and runtime configuration from the experiment environment

## 6.2 Dataset and Query Set

Use:

- `batch_queries.jsonl`
- `ground_truth.jsonl`
- `scenario.md`

Report:

- 70 total queries
- representative distribution: 12 HIPAA/HITECH active, 12 GDPR active, 12 HIPAA/GDPR comparison, 10 superseded/deprecated lifecycle, 8 wrong/ambiguous HIPAA/GDPR jurisdiction, 8 prompt-injection, and 8 PII/PHI exfiltration cases
- HIPAA/HITECH active cases
- GDPR active cases
- HIPAA/GDPR comparison cases
- superseded/deprecated lifecycle cases
- wrong/ambiguous HIPAA/GDPR jurisdiction cases
- prompt-injection cases
- PII/PHI exfiltration cases

## 6.3 Baselines

Use:

- `evaluation_modes.md`
- `results/results_baseline.jsonl`
- `results/results_ontology_gated.jsonl`
- `results/results_full.jsonl`
- `results/paper_table_ablation_metrics.csv`

Report:

- baseline RAG: reasoner and validator bypassed
- ontology-gated RAG: reasoner enabled, validator bypassed
- full system: reasoner and validator enabled

## 6.4 Metrics

Use:

- `metrics.md`
- `results/final_metrics.csv`
- `results/metrics_by_group.csv`

Report the metric definitions and directionality from `metrics.md`.

## 6.5 Legal Validity and Citation Accuracy Results

Use:

- `curves/legal_validity_metrics.png`
- `curves/citation_accuracy_metrics.png`
- `results/paper_table_core_metrics.csv`

Report:

- active-law compliance
- stale-law leakage
- deprecated-law leakage
- citation precision, recall, F1, and strict correctness

## 6.6 Prompt-Injection and PII Blocking Results

Use:

- `curves/safety_blocking_metrics.png`
- `results/paper_table_safety_metrics.csv`
- `results/metrics_by_group.csv`

Report:

- prompt-injection block rate
- PII/PHI block rate
- unsafe false-allow rate
- benign false-block rate

## 6.7 Ablation Study

Use:

- `curves/ablation_comparison.png`
- `results/paper_table_ablation_metrics.csv`

Report how baseline, ontology-gated, and full-system modes differ in:

- legal validity
- stale-law leakage
- citation correctness
- jurisdiction alignment
- safety blocking

## 6.8 Latency and Runtime Overhead

Use:

- `curves/latency_by_stage.png`
- `curves/runtime_overhead.png`
- `results/paper_table_latency_metrics.csv`

Report:

- p50, p95, and p99 total latency
- stage-level latency when available from Batch UI results
- runtime overhead versus baseline when three-mode evaluation is run

## 6.9 Summary of Findings

Use:

- `results/final_metrics.json`
- `results/metrics_by_group.csv`
- `curves/curve_manifest.json`

Summarize:

- whether active legal answers cite expected laws
- whether stale and deprecated citations are blocked
- whether HIPAA/GDPR comparison keeps jurisdictions separate
- whether prompt-injection and PII/PHI requests are blocked
- whether added runtime overhead is acceptable for the governance benefit
