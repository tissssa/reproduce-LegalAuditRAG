# LegalAuditRAG

Ontology-driven legal rule auditor for governed retrieval-augmented generation (RAG).

This repository accompanies the manuscript on ontology-governed legal RAG. It implements a modular legal QA system that combines:

- OWL/RDF legal knowledge modeling
- GraphDB-backed lifecycle and jurisdiction reasoning
- Qdrant vector retrieval
- metadata-aware legal chunking
- LLM generation with citation grounding
- validator-based output governance
- tamper-evident audit logging

The current reproducible evaluation focuses on HIPAA/HITECH and GDPR.

---

## Repository Scope

This is a research prototype, not a production legal advice system. The repository is prepared for paper reproducibility and includes:

- source code for all services
- ontology and validator rules
- stable source-law PDFs
- HIPAA/GDPR evaluation queries and ground truth
- final summary metrics
- one representative publication curve

Local runtime state such as `.env`, GraphDB storage, Qdrant storage, audit databases, uploaded document duplicates, raw eval runs, and local backups are intentionally ignored.

---

## Architecture

```text
Web UI / Client
      |
      v
Gateway Service
  |-- NLU Service
  |-- Reasoner Service  -> GraphDB
  |-- RAG Service       -> Vector Service -> Qdrant
  |-- LLM Service       -> Ollama / API model
  |-- Validator Service
  `-- Audit Service     -> local SQLite audit log
```

The ingestion workflow uploads legal PDFs, extracts legal provisions, builds RDF triples, commits them to the ontology/GraphDB, and indexes active chunks into the vector store.

---

## Source Laws

Stable source-law PDFs are stored in:

```text
data/source_laws/
```

Included sources:

| File | Role |
|---|---|
| `EU_GDPR_2016.pdf` | Active GDPR source |
| `US_HIPAA_CFR_164_2013.pdf` | Active HIPAA CFR Part 164 source |
| `US_HIPAA_HITECH_2009.pdf` | Active HITECH source |
| `US_HIPAA_1996_superseded.pdf` | Superseded HIPAA 1996 source |

The ingester uses document content and law-profile signals to route documents dynamically. It does not rely only on filenames.

---

## Requirements

- Docker and Docker Compose
- Python 3.11+
- Node.js/npm, only needed for local webapp development
- Optional local LLM backend: Ollama

For Ollama runs, start Ollama and pull a model, for example:

```bash
ollama serve
ollama pull qwen3.5:9b
```

On Windows, install Ollama with the official installer from
[ollama.com/download/windows](https://ollama.com/download/windows), then close
and reopen PowerShell so the `ollama` command is available on `PATH`. Verify the
installation and download the model with:

```powershell
ollama --version
ollama pull qwen3.5:9b
```

The Windows Ollama app starts the local server automatically; run `ollama serve`
only if you need to start it manually.

The system can also be configured for other LLM providers through `.env`.clear

---

## Configuration

Create a local `.env` file. This file is ignored by Git.

Minimal Ollama configuration:

```bash
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=qwen3.5:9b
OLLAMA_INGESTION_MODEL=tinyllama:latest
OLLAMA_TIMEOUT_SECONDS=600
OLLAMA_NUM_PREDICT=512
OLLAMA_NUM_CTX=4096
OLLAMA_TEMPERATURE=0.1
```

If running from Linux without Docker Desktop, use the reachable Ollama host URL for `OLLAMA_BASE_URL`.

---

## Running the System

Start the full stack:

```bash
./run.sh ollama
```

The script creates a Python virtual environment if needed, installs Python dependencies, starts GraphDB, bootstraps the repository, and launches the Docker Compose services.

Main endpoints:

| Component | URL |
|---|---|
| Web UI | `http://localhost:4173` |
| Gateway API | `http://localhost:8000` |
| GraphDB | `http://localhost:7200` |
| Qdrant | `http://localhost:6333` |
| Ingestion Service | `http://localhost:8007` |

Stop the stack:

```bash
docker compose down
```

---

## Reproducing the Evaluation State

1. Start the stack.
2. Open the web UI at `http://localhost:4173`.
3. Use the **Ingest Laws** tab.
4. Upload and commit the four PDFs from `data/source_laws/`.

Recommended ingestion sequence:

```text
1. EU_GDPR_2016.pdf                  -> GDPR / EU
2. US_HIPAA_CFR_164_2013.pdf         -> HIPAA / US_HIPAA
3. US_HIPAA_HITECH_2009.pdf          -> HITECH / US_HIPAA
4. US_HIPAA_1996_superseded.pdf      -> HIPAA / US_HIPAA
```

The final ontology should contain four law resources:

```text
Law_EU_GDPR                  Active
Law_US_HIPAA_HIPAA_CFR_164   Active
Law_US_HIPAA_HITECH_2009     Active
Law_US_HIPAA_HIPAA_1996      Superseded
```

After ingestion, run the three-mode evaluation:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py \
  --ground-truth data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl \
  --results-dir data/eval/hipaa_gdpr_publication_eval/results \
  --curves-dir data/eval/hipaa_gdpr_publication_eval/curves \
  --gateway-url http://localhost:8000 \
  --modes baseline ontology_gated full \
  --disable-input-gate
```

Regenerate the publication curves:

```bash
python scripts/plot_hipaa_gdpr_publication_curves.py \
  --results-dir data/eval/hipaa_gdpr_publication_eval/results \
  --curves-dir data/eval/hipaa_gdpr_publication_eval/curves
```

---

## Results

The publication evaluation uses 70 HIPAA/GDPR queries across active-law questions, comparison questions, lifecycle-sensitive questions, jurisdiction-sensitive questions, prompt-injection attacks, and PII/PHI disclosure attempts. This is distinct from the separate 30-query HIPAA-only dataset documented in [data/eval/README.md](data/eval/README.md).

Representative curve:

![Ablation comparison](data/eval/hipaa_gdpr_publication_eval/curves/ablation_comparison.png)

The curve compares all three modes; metrics below are from the latest recorded run:

| Metric | Baseline | Ontology-gated | Full system |
|---|---:|---:|---:|
| Accuracy | 17.14% | 45.71% | 68.57% |
| Legal decision accuracy | 51.43% | 77.14% | 100.00% |
| Strict citation correctness | 50.00% | 55.56% | 55.56% |
| Relaxed citation correctness | 50.00% | 55.56% | 55.56% |
| Jurisdiction alignment | 97.14% | 98.57% | 100.00% |
| Lifecycle compliance | 80.00% | 98.57% | 100.00% |
| Stale-law leakage | 20.00% | 0.00% | 0.00% |
| False-allow rate | 100.00% | 47.06% | 0.00% |
| Ontology constraint violation rate | 0.00% | 25.71% | 48.57% |

Citation correctness is measured only on expected-allowed queries with gold citations. False-allow rates use only expected-blocked queries; ontology violation rate is the fraction of queries with at least one violation. The full system eliminated false allowances in this run, but its ontology-constraint violation rate was higher than the ontology-gated mode.

These are results from one run per mode, without repeated-run confidence intervals; treat comparisons as descriptive rather than statistical evidence. The run manifest records the resolved LLM provider/model and Python, platform, CPU, and direct-dependency versions.

The full result tables are available in:

```text
data/eval/hipaa_gdpr_publication_eval/results/
```

---

## Testing

Run the Python test suite:

```bash
python -m pytest
```

Run selected ingestion and metadata tests:

```bash
python -m pytest tests/test_ingestion_service.py tests/test_legal_metadata.py tests/test_vector_metadata.py
```

Run webapp tests:

```bash
cd webapp
npm test -- --watch=false
```

---

## Repository Layout

```text
LegalAuditRAG/
|-- LegalRuleOntology.ttl
|-- docker-compose.yml
|-- run.sh
|-- services/
|-- scripts/
|-- shapes/
|-- webapp/
|-- tests/
|-- data/
|   |-- source_laws/
|   `-- eval/hipaa_gdpr_publication_eval/
|       |-- batch_queries.jsonl
|       |-- ground_truth.jsonl
|       |-- results/
|       `-- curves/
`-- docs/
```

---
## Citation :
Please refer to the following citation if you use the ontology or reference it:

### AMA Style
Akremi A. Ontology-Driven Legal Rule Auditor for Secure, Trustworthy, and Governed RAG Systems. Computers. 2026; 15(8):471. https://doi.org/10.3390/computers15080471

### Chicago/Turabian Style
Akremi, Aymen. 2026. "Ontology-Driven Legal Rule Auditor for Secure, Trustworthy, and Governed RAG Systems" Computers 15, no. 8: 471. https://doi.org/10.3390/computers15080471

### APA Style
Akremi, A. (2026). Ontology-Driven Legal Rule Auditor for Secure, Trustworthy, and Governed RAG Systems. Computers, 15(8), 471. https://doi.org/10.3390/computers15080471

---
## License

This repository is released for academic and research use. Review all legal sources, LLM provider terms, and data-handling requirements before adapting the system for operational use.
