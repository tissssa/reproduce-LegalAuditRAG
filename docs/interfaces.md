## Interface Contracts

This document describes the high-level inputs and outputs for the core components
of the Legal Rule Auditor system. The concrete Python models and JSON Schemas
live in the `services/common` package.

### SPARQL Endpoint

- **Input**: SPARQL `SELECT` / `ASK` query string
- **Output**: JSON SPARQL result set (W3C SPARQL 1.1 protocol compatible)

### NLU Parser

- **Input**: User query text (optionally language metadata)
- **Output**:
  - `topic` – normalized ontology topic identifier
  - `jurisdiction` – normalized jurisdiction identifier
  - `intent` – high-level intent label (e.g. `legal_query`)
  - `risk` – list of risk flags (e.g. `pii_request`)
  - `constraints` – optional structured constraints (date ranges, entities, etc.)

### Reasoner

- **Input**: Ontology (TBox + ABox) loaded from the legal knowledge base
- **Output**: Per-law status classification
  - `Active`
  - `Superseded`
  - `Deprecated`
  - (optionally) validity periods and provenance

### RAG Retriever

- **Input**:
  - `topic`
  - `jurisdiction`
  - optional list of law IRIs
- **Output**:
  - list of text chunks
  - provenance information (law IRI, article number, source URI)

### LLM Backend

- **Input**: Validated request containing user query, ontology-grounded context,
  and retrieved chunks
- **Output**: Raw model answer with citations and a preliminary validity status

### Output Validator

- **Input**: LLM answer and associated metadata (citations, jurisdictions,
  risk flags, etc.)
- **Output**: Allow/block decision with an explanation and any violated rules

### Audit Logger

- **Input**: Trace of one end-to-end request (query, intermediate results,
  final answer, validator report)
- **Output**: Immutable audit entry, including a cryptographic hash

