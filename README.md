# Legal Audit RAG

An ontology‑driven legal rule auditor that combines a shared OWL ontology, a retrieval‑augmented generation (RAG) pipeline, and a web‑based GUI.  
The system answers legal questions over multi‑jurisdictional laws, validates answers against SHACL constraints, and keeps an immutable audit trail.  
It also includes a law ingestion workflow to populate the ontology and GraphDB from uploaded legal documents.

For detailed component interfaces, see `docs/interfaces.md`.

---

## High‑Level Architecture

Core concepts:

- **Legal ontology (`LegalRuleOntology.ttl`)** – Source of truth for laws, articles, topics, jurisdictions, and statuses.
- **GraphDB** – RDF store that mirrors the ontology and stores inferred law statuses.
- **RAG pipeline** – Retrieves law snippets filtered by ontology (topic, jurisdiction, status) and feeds them to the LLM.
- **Validation & audit** – SHACL shapes validate LLM answers; an audit ledger records all queries and responses.
- **Web GUI** – React SPA for querying the system and ingesting new law texts.

Microservices (FastAPI):

- `reasoner-service` – Loads the ontology, runs OWL reasoning, exposes law statuses, and syncs them into GraphDB.
- `nlu-service` – Classifies user queries by topic, jurisdiction, intent, and risk using spaCy + rule‑based mappings.
- `rag-service` – Chunks legal text, indexes it (FAISS‑backed), and retrieves ontology‑aligned snippets.
- `llm-service` – Wraps local Ollama (model: `qwen3.5:9b`) with a prompt that enforces valid citations and statuses.
- `validator-service` – Runs SHACL validation (pySHACL) over LLM outputs and ontology data.
- `audit-service` – Persists audit records (SQLite) with SHA‑256 hashes for tamper‑evidence.
- `ingestion-service` – Accepts uploaded legal documents, stores them under `data/docs`, and coordinates ontology/GraphDB updates and Reasoner refresh.
- `gateway-service` – Single entry point that orchestrates NLU → Reasoner → RAG → LLM → Validator → Audit and proxies ingestion APIs.
- `webapp` – React/Vite SPA providing:
  - a “Query” view for legal questions,
  - an “Ingest Laws” view for uploading and committing new legal texts.

Evaluation:

- Use local evaluation scripts (`scripts/run_local_eval.py` and `scripts/plot_eval_curves.py`) for metrics and publication curves.

All services are orchestrated via `docker-compose.yml` and the top‑level `run.sh` helper.

---

## Main Features

- **Ontology‑driven reasoning**
  - OWL ontology for laws, articles, topics, jurisdictions, statuses.
  - SWRL rules to infer statuses such as `Active`, `Superseded`, `Deprecated`.
  - Reasoner exports status assertions to GraphDB in a dedicated named graph.

- **Retrieval‑Augmented Generation (RAG)**
  - Chunking and FAISS‑backed indexing of legal text.
  - Retrieval constrained by ontology filters:
    - `hasStatus = Active`
    - `belongsToJurisdiction` = user jurisdiction (or `ALL`)
    - `coversTopic` = user topic.
  - Embedding backend prefers [EmbedAnything](https://pypi.org/project/embed-anything/) when available; otherwise falls back to deterministic hash embeddings for local/dev use.

- **NLU and risk detection**
  - spaCy + rule‑based mappings for topics, jurisdictions, intents, and risk indicators (e.g. PII requests).

- **LLM backend (Ollama)**
  - Uses local `qwen3.5:9b` via the Ollama HTTP API.
  - Prompt enforces:
    - use only validated legal excerpts,
    - cite IRIs for each referenced article,
    - avoid superseded/outdated law.

- **SHACL validation**
  - pySHACL shapes enforce:
    - no superseded laws in the answer,
    - jurisdiction consistency,
    - no PII/injection patterns.
  - Failsafe behavior: blocked or safe fallback answer when validation fails.

- **Audit ledger**
  - SQLite database under `data/audit`.
  - Each entry contains query, SPARQL/ontology context, LLM response, validation report, and a SHA‑256 hash.

- **Law ingestion workflow**
  - Upload raw legal text files into `data/docs`.
  - Preview ingestion sessions via the web GUI.
  - Commit ingestion, which:
    - updates ontology/GraphDB (design),
    - triggers a mandatory Reasoner refresh and GraphDB sync,
    - prepares the system for subsequent RAG indexing.

- **Web UI**
  - Query screen with answer, validation summary, and audit hash.
  - Ingestion screen to upload laws, inspect preview text, and commit ingestion sessions.

---

## Requirements

Local environment:

- **OS**: macOS / Linux (tested primarily on macOS).
- **Python**: 3.11+ (a `.venv` is recommended for development).
- **Docker** and **Docker Compose**.
- **Node.js + npm** (for the webapp; the Docker build also installs dependencies).
- **Ollama** installed and running locally with the model `deepseek-r1:1.5b`:
  - `ollama pull qwen3.5:9b`
  - Ollama default API URL: `http://localhost:11434`

- **AI agents**: AI agents must follow CODEX.md before making any changes.

Python dependencies are listed in `requirements.txt` (installed into the app image and your local venv).

---

## Quick Start (Full Stack)

The easiest way to run the whole system (services + GraphDB + webapp) is:

```bash
./run.sh
```

What `run.sh` does:

- (Optionally) sets up a local Python virtual environment.
- Runs the Python test suite via `pytest`.
- Builds and starts all containers with:

```bash
docker compose up --build
```

After the stack is up:

- Web GUI (SPA): `http://localhost:4173`
- API Gateway: `http://localhost:8000`
- GraphDB Workbench: `http://localhost:7200`
- Reasoner service: `http://localhost:8001`
- NLU service: `http://localhost:8002`
- RAG service: `http://localhost:8003`
- LLM service: `http://localhost:8004`
- Validator service: `http://localhost:8005`
- Audit service: `http://localhost:8006`
- Ingestion service: `http://localhost:8007`

> Note: The first `docker compose up --build` can take some time, especially when building the webapp and pulling the GraphDB image.

To stop the stack:

```bash
docker compose down
```

---

## Windows + WSL Notes

- Use Docker Desktop with WSL integration enabled for your Ubuntu distro; then run `bash ./run.sh` from inside WSL.
- If the webapp container exits with code 127 and shows `XSym ... vite: not found`, delete `webapp/node_modules` on the host, ensure `.dockerignore` excludes it, rebuild with `docker compose build --no-cache webapp`, then `docker compose up webapp`.
- Ollama can run on Windows at `http://localhost:11434` and is reachable from WSL; the `llm-service` uses `host.docker.internal:11434` inside Docker.

---

## Running Locally (Services Without Docker)

For development, you can run individual services directly in a Python venv:

1. Create and activate a venv (only once):

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Start GraphDB in Docker (for RDF storage):

   ```bash
   docker compose up -d graphdb
   ```

3. Run a service, for example the Reasoner:

   ```bash
   uvicorn services.reasoner_service:app --reload --port 8001
   ```

4. Repeat for other services (NLU, RAG, LLM, validator, audit, ingestion, gateway) as needed.

The SPA is built and served in Docker by default, but you can also run it locally from `webapp` using `npm run dev` if you prefer a local dev server.

---

## Troubleshooting

- **Webapp container exit code 127 with `XSym ... vite: not found`**: remove host `webapp/node_modules`, ensure `.dockerignore` excludes it, rebuild (`docker compose build --no-cache webapp`), then `docker compose up webapp`.
- **Reasoner ontology imports**: imports are stripped and Owlready2 is kept offline by default for deterministic tests. If you need LKIF/ELI content at runtime, add local copies or allow network imports and remove the import-stripping logic in `services/reasoner_service.py`.

---

## Embedding Backend (EmbedAnything)

- The vector service uses EmbedAnything when available (`pip install -r requirements.txt` installs it). If EmbedAnything cannot load, it automatically falls back to hash-based embeddings so local dev remains usable.
- Configure via env vars (defaults shown):
  - `EMBED_BACKEND=embed_anything`
- `EMBEDDING_MODEL_ID=BAAI/bge-m3`
  - `EMBEDDING_VERSION=2025-01-01`
- EmbedAnything will attempt to pull the specified Hugging Face model on first run; ensure you have network access and HF credentials if required.

---

## Using the System

### 1. Querying Legal Rules

1. Open the web GUI at `http://localhost:4173`.
2. Stay on the **“Query”** tab.
3. Enter a legal question, for example:

   > What are the data privacy obligations for personal data transfers from KSA to the EU?

4. Submit the query.
5. The UI will show:
   - **Validation summary** (allowed/blocked + reasons).
   - **LLM answer** with citations (article IRIs).
   - **Audit hash** to identify the logged transaction.

### 2. Ingesting New Laws

1. Switch to the **“Ingest Laws”** tab.
2. Choose a law PDF file with readable text for ingestion.
3. Optionally provide:
   - Jurisdiction hint (e.g. `KSA`, `EU`, `US`).
   - Language (e.g. `en`, `ar`).
4. Click **“Upload for preview”**:
   - The ingestion service stores the file in `data/docs`.
   - The UI shows a preview session ID and an excerpt of the text.
5. Click **“Commit (ontology + index)”**:
   - Ingestion triggers a Reasoner refresh (`/statuses?force_refresh=true`).
   - It also indexes article chunks into RAG and upserts vectors into Qdrant.
   - The Reasoner syncs statuses back to GraphDB (`/statuses/sync`).

> Note: Commit now performs ontology merge, reasoner refresh, and RAG/vector indexing for uploaded PDF content.

---

## Local Evaluation Pipeline (SQLite + CSV + Matplotlib)

For publication-oriented evaluation, use the local scripts:

- `scripts/run_local_eval.py`: runs end-to-end queries against the gateway, computes metrics, and stores results in SQLite + CSV.
- `scripts/plot_eval_curves.py`: generates figures from SQLite run data.

Ground-truth format (JSONL) is described in:
- `docs/eval_protocol.md`
- `data/eval/ground_truth.example.jsonl`

Run evaluation:

```bash
python scripts/run_local_eval.py \
  --ground-truth data/eval/ground_truth.jsonl \
  --gateway-url http://localhost:8000 \
  --nlu-url http://localhost:8002 \
  --reasoner-url http://localhost:8001 \
  --rag-url http://localhost:8003
```

Generate curves:

```bash
python scripts/plot_eval_curves.py --db-path data/eval/eval.db --run-id <RUN_ID>
```

Artifacts are written to `data/eval/runs/<RUN_ID>/` and include:
- `queries_scored.csv`
- `run_summary.csv`
- `metrics_by_jurisdiction.csv`
- `metrics_by_topic.csv`
- `figures/*.png`

---

## Testing

### Python Backend

Run all Python tests:

```bash
pytest
```

This covers:

- Ontology configuration and naming helpers.
- NLU classification.
- Reasoner status export and GraphDB SPARQL generation.
- RAG chunking, FAISS index behavior, and retrieval API.
- LLM wrapper (with mocked Ollama).
- SHACL validator behavior.
- Audit ledger hashing and persistence.
- Gateway orchestration.
- Ingestion service flow and configuration.

### Webapp

From the `webapp` directory:

```bash
npm test
```

This runs React unit tests. Cypress E2E tests can be added to cover the full query and ingestion flows against a running stack.

---

## Security, Privacy, and Limitations

- The system is designed for **local research and prototyping**, not production.
- LLM outputs are validated but not a substitute for professional legal advice.
- Uploaded documents are stored on disk under `data/docs`; ensure your environment complies with your data handling policies.
- Reasoner and RAG indexing rely on the ontology and configured services; ensure GraphDB has enough disk and heap space for your data.

---

## GraphDB Bootstrap (Manual Helper)

On a fresh environment you may optionally run:

```bash
scripts/bootstrap_graphdb.sh
```

after the `graphdb` container is up, to create the `legal-auditor` repository and upload the ontology.  
This script is not used by `run.sh` but remains available as a manual administration helper.

### GraphDB Data Location and Size

- The GraphDB home directory is persisted at `data/graphdb` on the host (mounted into the container as `/opt/graphdb/home`).
- Check current disk usage anytime:

  ```bash
  du -sh data/graphdb
  ```

---

## License and Contributions

This repository is intended for academic and experimental use.  
Before publishing or reusing it in production, review the ontology content, LLM configuration, and any organization‑specific compliance requirements.

Contributions (issues, pull requests) are welcome once the project is public on GitHub. Please include:

- A clear description of the change.
- Any relevant tests (for backend or webapp).
- Notes on how it affects the ontology, ingestion pipeline, or external services.
