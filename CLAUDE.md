# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

LegalAuditRAG is an ontology-driven legal rule auditor that combines OWL/RDF reasoning, a Retrieval-Augmented Generation (RAG) pipeline, LLM integration, SHACL validation, and an immutable audit trail. It processes natural-language legal queries against structured legal ontologies (PDPL, GDPR, HIPAA) and returns validated, cited answers.

## Commands

### Setup
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Running the full stack
```bash
./run.sh                         # Full bootstrap: venv, tests, Docker Compose
docker compose up --build        # Start all containers
docker compose down              # Stop all containers
```

### Running individual services (for development)
```bash
uvicorn services.gateway_service:app --reload --port 8000
uvicorn services.reasoner_service:app --reload --port 8001
uvicorn services.nlu_service:app --reload --port 8002
uvicorn services.rag_service:app --reload --port 8003
uvicorn services.llm_service:app --reload --port 8004
uvicorn services.validator_service:app --reload --port 8005
uvicorn services.audit_service:app --reload --port 8006
uvicorn services.ingestion_service:app --reload --port 8007
uvicorn services.vector_service:app --reload --port 8008
```

### Testing
```bash
pytest                                              # All tests
pytest tests/test_gateway_service.py               # Single file
pytest tests/test_gateway_service.py::test_query_happy_path  # Single test
pytest -k "test_nlu" -v                            # Pattern match
pytest --disable-warnings                          # CI mode
```

Tests skip Qdrant-dependent cases unless a live instance is available (`@pytest.mark.qdrant`).

### Webapp (React/Vite, located in `webapp/`)
```bash
npm ci && npm run build    # Production build
npm run dev                # Dev server on :5173
npm test -- --watch=false  # CI tests
```

## Architecture

### Service Map

All services are FastAPI apps communicating over HTTP. The **Gateway** (`services/gateway_service.py`, `:8000`) is the sole public entry point.

```
Client → Gateway (8000)
           ├─→ NLU Service (8002)       query classification
           ├─→ Reasoner Service (8001)  OWL inference → law lifecycle statuses
           ├─→ RAG Service (8003)       chunk retrieval (FAISS/Qdrant)
           ├─→ LLM Service (8004)       Ollama wrapper (qwen3.5:9b)
           ├─→ Validator Service (8005) SHACL output validation
           └─→ Audit Service (8006)     SQLite immutable ledger
                     ↕                      ↕
              GraphDB (7200)           Qdrant (6333)
              (RDF triple store)       (vector DB)
```

**Ingestion Service** (`:8007`) is a separate workflow: upload → preview → commit. It merges new law documents into `LegalRuleOntology.ttl`, pushes to GraphDB, then triggers Reasoner and RAG re-indexing. **Vector Service** (`:8008`) is the embedding backend abstraction used by RAG.

### Pipeline Flow (per query)

1. **NLU** classifies topic, jurisdiction, intent, and risk flags (spaCy + config-driven keyword rules)
2. **Reasoner** applies OWL reasoning (Owlready2/HermiT) to compute `Active/Superseded/Deprecated` status for each law
3. **RAG** retrieves relevant chunks filtered by topic, jurisdiction, and `Active` status only
4. **LLM** generates an answer with citation enforcement; Gateway filters citations against retrieved chunks
5. **Validator** checks output against SHACL shapes (`shapes/validator_shapes.ttl`): no superseded laws, jurisdiction consistency, no PII/injection
6. **Audit** records the full request/response with a SHA-256 tamper-evident hash to SQLite

### Data Stores

| Store | Purpose | Location |
|---|---|---|
| `LegalRuleOntology.ttl` | OWL source of truth (laws, articles, statuses) | repo root |
| GraphDB | RDF triple store mirroring ontology + inferred statuses | `:7200` |
| SQLite | Immutable audit ledger | `data/audit/audit.db` |
| FAISS/Qdrant | Vector index for RAG chunk retrieval | `:6333` |

### Shared Code (`services/common/`)

- **`models.py`** — Pydantic models used across all services: `NLUResult`, `ReasonerStatus`, `RAGChunk`, `LLMResponse`, `ValidationResult`, `AuditEntry`
- **`ontology_config.py`** — Jurisdiction/topic constants, keyword mappings for NLU, and IRI naming helpers (`law_iri()`, `article_iri()`)
- **`ingestion_config.py`** — Dataclass config sourced from environment variables; use `get_ingestion_config()` for DI
- **`vector_config.py`** — Embedding model (`BAAI/bge-m3`), collection name, embedding version string

## Key Conventions

### IRI Naming
- Laws: `http://example.org/legalauditor#Law_<COUNTRY>_<ID>_<YEAR>` (e.g., `Law_KSA_PDPL_2023`)
- Articles: `http://example.org/legalauditor#Article_<COUNTRY>_<ID>_<YEAR>_<num>` (e.g., `Article_KSA_PDPL_2023_5`)
- Chunk IDs: `<law_iri>#art-<article_num>` or `<law_iri>#p-<paragraph_idx>`

Always use the helpers in `ontology_config.py` rather than constructing IRIs manually.

### Configuration
Services read configuration from environment variables with defaults defined in code. The `ingestion_config.py` pattern (dataclass + factory function) is the model to follow for new configurable services.

### Citation Enforcement
Gateway normalizes IRIs (strips `#p-N` subchunk markers), filters LLM citations against retrieved chunk IRIs, and optionally re-ranks by query/answer overlap (`GATEWAY_ENABLE_LLM_RERANK=true`).

### Audit Hashing
SHA-256 is computed over deterministic JSON (`sorted keys`) of `query + sparql_result + llm_response + validation_result`. The SQLite `UNIQUE` constraint on hash prevents duplicates.

### Embedding Versioning
Qdrant payloads carry an `embedding_version` string (e.g., `bge-m3-2026-03-05`). Queries filter by this version, allowing old and new embeddings to coexist during migration.

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://localhost:11434` | LLM backend |
| `OLLAMA_MODEL` | `qwen3.5:9b` | Model name |
| `OLLAMA_TIMEOUT_SECONDS` | `180` | LLM request timeout |
| `GRAPHDB_URL` | `http://localhost:7200` | RDF store |
| `GRAPHDB_REPOSITORY_ID` | `legal-auditor` | Repository name |
| `GATEWAY_TIMEOUT_SECONDS` | `300` | End-to-end timeout |
| `GATEWAY_ENABLE_LLM_RERANK` | `false` | Citation re-ranking |
| `EMBED_BACKEND` | auto-detect | `embedanything` or `sentence_transformers` |
| `EMBEDDING_MODEL_ID` | `BAAI/bge-m3` | Vector embedding model |
| `INGESTION_BOOTSTRAP_ONTOLOGY_INDEX` | `false` | Auto-index ontology on startup |
| `INGESTION_REQUIRE_PDF_UPLOAD` | `false` | Enforce PDF-only uploads |
| `OPENROUTER_API_KEY` | `` | OpenRouter API key (required when `LLM_PROVIDER=openrouter`) |
| `OPENROUTER_MODEL` | `openai/gpt-oss-120b:free` | OpenRouter model ID |
| `OPENROUTER_INGESTION_MODEL` | same as `OPENROUTER_MODEL` | Model used for ingestion verify/repair |
| `OPENROUTER_TIMEOUT_SECONDS` | `120` | OpenRouter request timeout |
| `OPENROUTER_INGESTION_TIMEOUT_SECONDS` | `60` | Ingestion call timeout |
