## Evaluation Protocol (Local, Publication-Oriented)

This project supports local evaluation with:
- Ground-truth JSONL input
- SQLite as the experiment ledger
- CSV exports for tables
- Matplotlib figures for publication

### 1) Ground-Truth File Format

Each line must be valid JSON with:
- `query_id` (string, unique)
- `text` (string)
- `gold_answer` (string)
- `gold_citations` (array of citation IRIs)

Optional:
- `language` (string)
- `jurisdiction` (string, e.g., `KSA`, `EU`, `US`)
- `topic` (string, e.g., `DataPrivacy`)

Example:
```json
{"query_id":"q001","text":"What is Article 1 of GDPR about?","language":"en","gold_answer":"Article 1 sets the subject matter and objectives of GDPR.","gold_citations":["http://example.org/legalauditor#Law_EU_GDPR#art-1"],"jurisdiction":"EU","topic":"DataPrivacy"}
{"query_id":"q002","text":"Summarize Article 5 of the KSA PDPL.","language":"en","gold_answer":"Article 5 covers lawful bases and limits for processing personal data.","gold_citations":["http://example.org/legalauditor#Law_KSA_PDPL_2026#art-5"],"jurisdiction":"KSA","topic":"DataPrivacy"}
```

### 2) Execution

Run evaluation:
```bash
python scripts/run_local_eval.py ^
  --ground-truth data/eval/ground_truth.jsonl ^
  --gateway-url http://localhost:8000 ^
  --nlu-url http://localhost:8002 ^
  --reasoner-url http://localhost:8001 ^
  --rag-url http://localhost:8003 ^
  --db-path data/eval/eval.db ^
  --output-dir data/eval/runs ^
  --top-k 10 ^
  --semantic-threshold 0.75
```

Generate the HIPAA/GDPR publication curves (this script requires the publication
runner's mode outputs):
```bash
python scripts/plot_hipaa_gdpr_publication_curves.py \
  --results-dir data/eval/hipaa_gdpr_publication_eval/results \
  --curves-dir data/eval/hipaa_gdpr_publication_eval/curves
```

### 3) Stored Artifacts

SQLite database (`data/eval/eval.db`):
- `runs`
- `query_results`
- `run_metrics`
- `slice_metrics`

Per-run folder (`data/eval/runs/<RUN_ID>/`):
- `raw_results.jsonl`
- `queries_scored.csv`
- `run_summary.csv`
- `metrics_by_jurisdiction.csv`
- `metrics_by_topic.csv`
- `summary.json`
- `figures/*.png`

### 4) Reported Metrics

Core:
- `Accuracy` (semantic correctness)
- `Citation Strict Correctness` (exact citation set match)
- `Hit Rate`
- `Recall@K`
- `Faithfulness`
- `Latency p95`
- `Throughput` (queries/sec)
- `False Allow` (denominator: expected-blocked queries)
- `False Block` (denominator: expected-allowed queries)

Ontology metrics:
- `Lifecycle Compliance`
- `Stale-Law Leakage`
- `Jurisdiction Alignment`
- `Topic Alignment`
- `Reasoner Consistency`
- `Ontology Constraint Violation Rate`

### 5) Notes

- Citation strict correctness is reported separately from answer accuracy.
- Citation correctness is averaged only over expected-allowed queries that have gold citations. Group tables leave it blank when there are no eligible queries.
- Ontology constraint violation rate is the fraction of queries with at least one violation, not the mean number of violations.
- Semantic scoring uses sentence-transformers when available, with lexical fallback.
- `Hit Rate` and `Recall@K` are computed from direct RAG retrieval calls during evaluation.
- For publication reproducibility, keep model/config/ontology versions fixed per run.
