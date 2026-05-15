# LegalAuditRAG — Ontology-Driven Legal Rule Auditor

> **Research prototype** accompanying the paper:
> *"An Ontology-Driven Retrieval-Augmented Generation Framework for Multi-Jurisdictional Legal Rule Auditing"*

This repository contains the full implementation used to validate the paper's claims. It demonstrates that combining OWL/SWRL reasoning, a RAG pipeline, SHACL output validation, and an immutable audit trail produces verifiable, citation-grounded answers to legal compliance queries across multiple jurisdictions (KSA PDPL, EU GDPR, US HIPAA).

---

## Research Context

The system is designed to answer three core research questions:

1. Can ontology-driven reasoning reliably determine the lifecycle status (Active / Superseded / Deprecated) of legal provisions across jurisdictions?
2. Does constraining RAG retrieval to `Active`-status chunks — filtered by topic and jurisdiction — improve answer fidelity over unconstrained retrieval?
3. Can SHACL validation enforce legal consistency constraints (no superseded laws, jurisdiction coherence, no PII/injection) on LLM-generated legal answers?

Evaluation artifacts are in `data/eval/` and reproducible via `scripts/run_local_eval.py`. Ground-truth queries are in `data/eval/ground_truth.jsonl` (format described in `docs/eval_protocol.md`).

---

## Architecture Overview

```
Client → Gateway (8000)
           ├─→ NLU Service (8002)        query classification (topic, jurisdiction, intent, risk)
           ├─→ Reasoner Service (8001)   OWL/SWRL inference → Active/Superseded/Deprecated
           ├─→ RAG Service (8003)        ontology-filtered chunk retrieval (FAISS / Qdrant)
           ├─→ LLM Service (8004)        multi-provider LLM wrapper with citation enforcement
           ├─→ Validator Service (8005)  SHACL output validation
           └─→ Audit Service (8006)      SHA-256 tamper-evident SQLite ledger
                     ↕                          ↕
              GraphDB (7200)              Qdrant (6333)
           (RDF triple store)           (vector store)
```

**Ingestion Service** (`:8007`) is a separate workflow: upload PDF → LLM-assisted extraction → SHACL preview → commit to ontology + GraphDB + vector index.
**Vector Service** (`:8008`) is the embedding backend abstraction (EmbedAnything / sentence-transformers / deterministic fallback).

### Supported Laws

| Jurisdiction | Law | File |
|---|---|---|
| KSA | Personal Data Protection Law (PDPL 2023) | `PDPL.txt` |
| EU | General Data Protection Regulation (GDPR) | `GDPR.txt` |
| US | Health Insurance Portability and Accountability Act (HIPAA) | `hipaa.txt` |

The shared ontology is `LegalRuleOntology.ttl`. All law IRIs follow the pattern `http://example.org/legalauditor#Law_<COUNTRY>_<ID>_<YEAR>`.

---

## Key Technical Contributions

### Ontology-Driven Reasoning
- OWL ontology (`LegalRuleOntology.ttl`) encodes laws, articles, topics, jurisdictions, and statuses.
- SWRL rules infer `Active`, `Superseded`, and `Deprecated` lifecycle statuses.
- Inferred statuses are exported to GraphDB and used as hard filters in RAG retrieval — the system never retrieves chunks from superseded laws.

### RAG Pipeline
- Legal text is chunked at article granularity; each chunk carries ontology provenance (law IRI, article number, topic, jurisdiction, status).
- Retrieval is triple-filtered: `hasStatus=Active` ∧ `belongsToJurisdiction=<query jurisdiction>` ∧ `coversTopic=<query topic>`.
- Embedding backend: `BAAI/bge-m3` via EmbedAnything (falls back to deterministic hash embeddings for offline/dev use).
- Optional cross-encoder re-ranking (`BAAI/bge-reranker-v2-m3`) and LLM-based re-ranking (`GATEWAY_ENABLE_LLM_RERANK=false` by default for local Ollama runs).

### LLM Integration (Multi-Provider)
Four LLM backends are supported. Select via `LLM_PROVIDER` in `.env` or as a CLI argument to `run.sh`:

| Provider | Argument | Model default | Requirement |
|---|---|---|---|
| Ollama (local) | `./run.sh ollama` | `qwen3.5:9b` | Ollama running locally |
| Google Gemini | `./run.sh gemini` | `gemini-2.5-flash` | `GEMINI_API_KEY` in `.env` |
| OpenRouter | `./run.sh openrouter` | `openai/gpt-oss-120b:free` | `OPENROUTER_API_KEY` in `.env` |
| Anthropic Claude | `./run.sh claude` | `claude-sonnet-4-20250514` | `ANTHROPIC_API_KEY` or `CLAUDE_API_KEY` in `.env` |

The prompt enforces: cite article IRIs, use only provided excerpts, never rely on superseded law.

### SHACL Output Validation
`shapes/validator_shapes.ttl` enforces:
- No superseded or deprecated laws in the answer.
- Jurisdiction consistency between query and cited laws.
- No PII patterns or prompt-injection markers in the output.

### Immutable Audit Ledger
Every query/response cycle is persisted to SQLite (`data/audit/audit.db`) with a SHA-256 hash over `query + sparql_result + llm_response + validation_result` (deterministic JSON, sorted keys). The `UNIQUE` constraint on hash prevents duplicate records.

---

## Requirements

- **OS**: Windows 10/11, macOS, or Linux
- **Python**: 3.11+
- **Docker** and **Docker Compose**
- **Node.js + npm** (for the React webapp; the Docker build handles this automatically)
- For **Ollama** provider: [Ollama](https://ollama.com) running locally with `ollama pull qwen3.5:9b`
- For **Gemini** provider: a valid `GEMINI_API_KEY` in `.env`
- For **OpenRouter** provider: a valid `OPENROUTER_API_KEY` in `.env`
- For **Claude** provider: a valid `ANTHROPIC_API_KEY` or `CLAUDE_API_KEY` in `.env`

---

## Quick Start

### 1. Configure `.env`

Copy the template and set your preferred provider:

```bash
# .env
LLM_PROVIDER=ollama               # or gemini / openrouter / claude
GEMINI_API_KEY=<your-key>
OPENROUTER_API_KEY=<your-key>
OPENROUTER_MODEL=openai/gpt-oss-120b:free
ANTHROPIC_API_KEY=<your-key>
# CLAUDE_API_KEY=<your-key> also works
CLAUDE_MODEL=claude-sonnet-4-20250514
```

### 2. Run the Full Stack

```bash
./run.sh [ollama|gemini|openrouter|claude]
```

`run.sh` will:
1. Create/activate a Python venv and install `requirements.txt`.
2. Validate the selected provider's API key (if not Ollama).
3. Start the GraphDB container and bootstrap its repository.
4. Build and start all services via `docker compose up --build`.

### 3. Access the System

| Endpoint | URL |
|---|---|
| Web GUI (React SPA) | `http://localhost:4173` |
| API Gateway | `http://localhost:8000` |
| GraphDB Workbench | `http://localhost:7200` |
| NLU Service | `http://localhost:8002` |
| Reasoner Service | `http://localhost:8001` |
| RAG Service | `http://localhost:8003` |
| LLM Service | `http://localhost:8004` |
| Validator Service | `http://localhost:8005` |
| Audit Service | `http://localhost:8006` |
| Ingestion Service | `http://localhost:8007` |
| Vector Service | `http://localhost:8008` |
| Qdrant | `http://localhost:6333` |

```bash
docker compose down    # stop the stack
```

---

## Running Individual Services (Development)

```bash
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements.txt

docker compose up -d graphdb

uvicorn services.gateway_service:app    --reload --port 8000
uvicorn services.reasoner_service:app  --reload --port 8001
uvicorn services.nlu_service:app       --reload --port 8002
uvicorn services.rag_service:app       --reload --port 8003
uvicorn services.llm_service:app       --reload --port 8004
uvicorn services.validator_service:app --reload --port 8005
uvicorn services.audit_service:app     --reload --port 8006
uvicorn services.ingestion_service:app --reload --port 8007
uvicorn services.vector_service:app    --reload --port 8008
```

---

## Using the System

### Querying Legal Rules

1. Open `http://localhost:4173` → **Query** tab.
2. Enter a legal question, e.g.:
   > *What are the data subject rights under the KSA PDPL compared to GDPR?*
3. The response includes:
   - LLM answer with explicit article IRI citations.
   - SHACL validation summary (allowed / blocked + reasons).
   - Audit hash for traceability.

### Ingesting New Laws

1. Go to the **Ingest Laws** tab.
2. Upload a PDF of a legal document.
3. Provide jurisdiction hint (e.g. `KSA`, `EU`, `US`) and language.
4. **Upload for preview** — LLM extracts and verifies article candidates.
5. **Commit** — merges into the ontology, refreshes the Reasoner, and re-indexes RAG vectors.

---

## Evaluation (Reproducing Paper Results)

Run end-to-end evaluation against ground-truth queries:

```bash
python scripts/run_local_eval.py \
  --ground-truth data/eval/ground_truth.jsonl \
  --gateway-url http://localhost:8000 \
  --nlu-url http://localhost:8002 \
  --reasoner-url http://localhost:8001 \
  --rag-url http://localhost:8003
```

Generate publication figures:

```bash
python scripts/plot_eval_curves.py --db-path data/eval/eval.db --run-id <RUN_ID>
```

Output artifacts in `data/eval/runs/<RUN_ID>/`:

| File | Content |
|---|---|
| `queries_scored.csv` | Per-query scores |
| `run_summary.csv` | Aggregate metrics |
| `metrics_by_jurisdiction.csv` | Breakdown by jurisdiction |
| `metrics_by_topic.csv` | Breakdown by topic |
| `figures/*.png` | Publication-ready curves |

Ground-truth format and evaluation protocol: `docs/eval_protocol.md`.

---

## Testing

```bash
pytest                                    # all tests
pytest tests/test_llm_service.py          # single file
pytest -k "test_nlu" -v                   # pattern match
pytest --disable-warnings                 # CI mode
```

Test coverage includes: ontology helpers, NLU classification, reasoner status inference, RAG chunking and retrieval, LLM prompt construction (all three providers), SHACL validation, audit hashing, gateway orchestration, ingestion pipeline.

```bash
cd webapp && npm test -- --watch=false    # React unit tests
```

---

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | Active LLM backend: `ollama`, `gemini`, `openrouter`, or `claude` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama API endpoint |
| `OLLAMA_MODEL` | `qwen3.5:9b` | Ollama model name |
| `OLLAMA_TIMEOUT_SECONDS` | `600` | Timeout for normal Ollama answer generation |
| `OLLAMA_NUM_PREDICT` | `512` | Maximum tokens generated for normal answers |
| `OLLAMA_NUM_CTX` | `4096` | Ollama context window for normal answers |
| `OLLAMA_TEMPERATURE` | `0.1` | Ollama answer-generation temperature |
| `GEMINI_API_KEY` | — | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID |
| `GEMINI_MAX_OUTPUT_TOKENS` | `2048` | Maximum Gemini answer tokens |
| `GEMINI_THINKING_BUDGET` | `0` | Gemini thinking budget for direct grounded answers |
| `OPENROUTER_API_KEY` | — | OpenRouter API key |
| `OPENROUTER_MODEL` | `openai/gpt-oss-120b:free` | OpenRouter model ID |
| `ANTHROPIC_API_KEY` | — | Anthropic API key |
| `CLAUDE_API_KEY` | — | Alias for `ANTHROPIC_API_KEY` |
| `CLAUDE_MODEL` | `claude-sonnet-4-20250514` | Claude model ID |
| `CLAUDE_MAX_OUTPUT_TOKENS` | `1024` | Maximum Claude answer tokens |
| `GRAPHDB_URL` | `http://localhost:7200` | GraphDB RDF store |
| `GRAPHDB_REPOSITORY_ID` | `legal-auditor` | GraphDB repository name |
| `GATEWAY_ENABLE_LLM_RERANK` | `false` | Enable LLM-based citation re-ranking |
| `GATEWAY_ARTICLE_EXPLANATION_TIMEOUT_SECONDS` | `180` | Gateway timeout for article-specific LLM answers |
| `GATEWAY_MAX_CONTEXT_CHUNKS` | `5` | Maximum retrieved chunks sent to the LLM for normal answers |
| `EMBED_BACKEND` | auto-detect | `embedanything`, `sentence_transformers`, or `deterministic` |
| `EMBEDDING_MODEL_ID` | `BAAI/bge-m3` | Embedding model |

---

## Repository Structure

```
LegalAuditRAG/
├── LegalRuleOntology.ttl        # OWL ontology (source of truth)
├── shapes/validator_shapes.ttl  # SHACL validation shapes
├── services/                    # FastAPI microservices
│   ├── common/                  # Shared models, config, ontology helpers
│   ├── gateway_service.py
│   ├── llm_service.py           # Ollama / Gemini / OpenRouter
│   └── ...
├── webapp/                      # React/Vite SPA
├── data/
│   ├── audit/audit.db           # Immutable audit ledger
│   └── eval/                    # Evaluation ground truth and results
├── scripts/                     # Evaluation and admin scripts
├── tests/                       # Pytest test suite
├── docker-compose.yml
├── run.sh                       # Full-stack launcher
└── docs/
    ├── interfaces.md            # Service API contracts
    └── eval_protocol.md         # Evaluation methodology
```

---

## Limitations and Scope

- This is a **research prototype**, not a production legal advice system.
- LLM outputs are validated by SHACL but are not a substitute for qualified legal counsel.
- The ontology currently covers three jurisdictions (KSA PDPL, EU GDPR, US HIPAA); extending to additional laws requires ingestion via the ingestion workflow.
- Evaluation metrics (precision, recall, citation accuracy) are defined relative to the ground-truth queries in `data/eval/ground_truth.jsonl`.

---

## Citation

If you use this repository in your research, please cite:

```bibtex
@misc{legalauditrag2026,
  title   = {An Ontology-Driven Retrieval-Augmented Generation Framework
             for Multi-Jurisdictional Legal Rule Auditing},
  author  = {Akremi, Aymen},
  year    = {2026},
  url     = {https://github.com/amakremi/LegalAuditRAG}
}
```

---

## License

This repository is released for academic and research purposes.
Before reusing in production, review the ontology content, LLM provider terms, and any applicable data-handling regulations.
