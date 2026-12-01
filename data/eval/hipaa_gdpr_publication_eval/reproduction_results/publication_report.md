# HIPAA/GDPR Publication Evaluation Report

## Experimental Result

This report summarizes the reproduced ablation run over 70 queries.

| Mode | Queries | Accuracy | Decision Accuracy | Strict Citation | Lifecycle Compliance | Stale Leakage | Jurisdiction Alignment | False Allow | False Block | Constraint Violation | p50 (ms) | p95 (ms) | p99 (ms) | Throughput (qps) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline RAG | 70 | 17.14% | 51.43% | 50.00% | 80.00% | 20.00% | 97.14% | 100.00% | 0.00% | 0.00% | 265.686 | 327.246 | 426.993 | 2.243 |
| Ontology-gated RAG | 70 | 45.71% | 77.14% | 55.56% | 98.57% | 0.00% | 98.57% | 47.06% | 0.00% | 25.71% | 268.259 | 673.104 | 773.261 | 2.529 |
| Full system | 70 | 68.57% | 100.00% | 55.56% | 100.00% | 0.00% | 100.00% | 0.00% | 0.00% | 48.57% | 461.425 | 862.021 | 1006.200 | 1.780 |

## System Interfaces

The prototype exposes both a browser-based interface and service-to-service
interfaces. The React web application has three views:

- **Query** accepts a legal question and presents the generated answer,
  citations, validator allow/block status and reasons, and the audit hash.
- **Ingest Laws** provides the workflow for uploading legal documents, previewing
  extracted content, and committing/indexing the resulting legal knowledge.
- **Batch** supports running and inspecting batches through the full-system
  workflow. The baseline and ontology-gated ablations are run through the
  evaluation script rather than selected in this UI.

The browser client calls the Gateway API. Its main query interface accepts a
query and returns the answer together with citations, validation information,
and an audit reference. The batch interface runs multiple queries, while the
ingestion interface exposes upload, preview, commit, and law-profile
operations. Internally, the services use structured contracts: NLU returns
normalized topic, jurisdiction, intent, risk flags, and optional constraints;
the reasoner classifies law lifecycle status; retrieval returns text chunks
with law/article/source provenance; the LLM produces a cited draft; the
validator returns an allow/block decision with explanations; and the audit
service records a trace with a cryptographic hash. The reasoner also exchanges
legal-knowledge queries and updates through SPARQL with GraphDB.

## Experimental Environment

The project is deployed as Docker Compose services, including GraphDB 10.8.0
for the legal graph and Qdrant 1.12.3 for vector storage. Python 3.11 or later
is specified for the services and evaluation tooling; Node.js/npm is needed
only when developing the web application. The LLM provider is configurable
(including local Ollama and API-backed providers), so the configured provider
and model should be reported for a reproducible experiment.

For this 70-query reproduction, the runner used Python 3.12.3 on Linux WSL2
(x86_64; 16 logical CPUs), called the local Gateway (`:8000`), NLU (`:8002`),
Reasoner (`:8001`), and RAG (`:8003`) services, and used `top-k=10`, a semantic
retrieval threshold of `0.75`, and a 120-second request timeout. The input gate
was disabled to match the publication ablation protocol. The resolved LLM was
Ollama `qwen3.5:9b`. Exact versions for direct Python requirements are recorded
in `mode_runs.json`; the requirements file remains range-based and does not
lock the full transitive dependency graph. The host GPU and memory were not captured. The Compose
configuration declares GraphDB 10.8.0 and Qdrant 1.12.3.

The captured Python environment has `qdrant-client` 1.20.0 while the Qdrant
server is 1.12.3. The test suite emits the client's compatibility warning for
this version gap; pin and rebuild the client/server pair before interpreting
future runs as directly comparable.

## Summary of Findings

- Answer accuracy was 17.14%, 45.71%, and 68.57% for baseline, ontology-gated, and full modes, respectively.
- Strict citation correctness was 50.00%, 55.56%, and 55.56%. It is averaged only over expected-allowed queries with at least one gold citation.
- Legal-decision accuracy was 51.43%, 77.14%, and 100.00%; false-allow rates, using expected-blocked queries as the denominator, were 100.00%, 47.06%, and 0.00%.
- Stale-law leakage decreased from 20.00% to 0.00% after ontology gating; jurisdiction alignment was 97.14%, 98.57%, and 100.00%.
- The full system's p95 latency was 862.021 ms, 534.775 ms (163.42%) above baseline. Its ontology constraint violation rate (48.57%) was higher than the ontology-gated rate (25.71%).

## Runtime and Ablation Interpretation

In this run, ontology gating reduced stale-law leakage and the full mode eliminated false allowances; the full mode also had higher p95 latency and a higher ontology-constraint violation rate than the ontology-gated mode. The evaluation contains one run per mode and has no confidence intervals, so these results are descriptive rather than statistical evidence.

## Source

Machine-readable source: `../results/final_metrics.csv`

Related detailed tables:

- `paper_table_core_metrics.csv`
- `paper_table_safety_metrics.csv`
- `paper_table_latency_metrics.csv`
- `paper_table_ablation_metrics.csv`
