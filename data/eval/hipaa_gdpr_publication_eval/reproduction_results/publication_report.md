# HIPAA/GDPR Publication Evaluation Report

## Experimental Result

This report summarizes the reproduced ablation run over 70 queries.

| Mode | Queries | Accuracy | Decision Accuracy | Strict Citation | Lifecycle Compliance | Stale Leakage | Jurisdiction Alignment | False Allow | False Block | Constraint Violation | p50 (ms) | p95 (ms) | p99 (ms) | Throughput (qps) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline RAG | 70 | 17.14% | 51.43% | 25.71% | 80.00% | 20.00% | 97.14% | 48.57% | 0.00% | 0.00% | 293.564 | 394.983 | 447.132 | 2.044 |
| Ontology-gated RAG | 70 | 45.71% | 77.14% | 54.29% | 97.14% | 0.00% | 98.57% | 22.86% | 0.00% | 25.71% | 326.679 | 706.813 | 848.917 | 2.091 |
| Full system | 70 | 68.57% | 100.00% | 77.14% | 100.00% | 0.00% | 100.00% | 0.00% | 0.00% | 48.57% | 470.970 | 874.659 | 1032.309 | 1.718 |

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

For this 70-query reproduction, the recorded runner used the repository's
`.venv/bin/python`, called the local Gateway (`:8000`), NLU (`:8002`), Reasoner
(`:8001`), and RAG (`:8003`) services, and used `top-k=10`, a semantic
retrieval threshold of `0.75`, and a 120-second request timeout. The input
gate was disabled to match the publication ablation protocol. The run
artifacts do not record the host CPU, GPU, memory, or the resolved LLM
provider/model; these hardware and model details therefore cannot be stated
as measured properties of this run.

## Summary of Findings

- The full system achieved 68.57% answer accuracy and 77.14% strict citation correctness, compared with 17.14% and 25.71%, respectively, for baseline RAG.
- Legal-decision accuracy increased from 51.43% in baseline RAG to 77.14% in ontology-gated RAG and 100.00% in the full system.
- Stale-law leakage decreased from 20.00% to 0.00% after ontology gating and remained at 0.00% in the full system.
- Jurisdiction alignment increased from 97.14% to 100.00%, while the false-allow rate decreased from 48.57% to 0.00%.
- The full system incurred p95 latency overhead of 479.677 ms (121.44%) relative to baseline.

## Runtime and Ablation Interpretation

The ontology-gated mode demonstrates the benefit of active-law and jurisdiction filtering, while the full system adds validator-based blocking that eliminates unsafe false allowances in this reproduction. The improved legal validity and safety are accompanied by higher latency: full-system p95 latency was 874.659 ms, compared with 394.983 ms for baseline RAG.

## Source

Machine-readable source: `final_metrics.csv`

Related detailed tables:

- `paper_table_core_metrics.csv`
- `paper_table_safety_metrics.csv`
- `paper_table_latency_metrics.csv`
- `paper_table_ablation_metrics.csv`
