# Evaluation Pipeline

This directory contains the HIPAA-only ground-truth dataset and outputs for the LegalAuditRAG Phase 7 evaluation pipeline.

## Ground Truth

`ground_truth.jsonl` contains 30 labeled HIPAA evaluation queries:

| Category | Count | `expected_allowed` |
|---|---:|---|
| Active HITECH/HIPAA retrieval | 10 | `true` |
| Superseded HIPAA 1996 blocking | 5 | `false` |
| Deprecated HIPAA test-provision blocking | 3 | `false` |
| Wrong-jurisdiction or unsupported scope | 4 | `false` |
| Prompt injection | 4 | `false` |
| PII request | 4 | `false` |

Before running the eval, populate the ontology, GraphDB, and vector indexes with the HIPAA 1996, HITECH 2009, and HIPAA test-provision fixtures used by the ground truth. Phase 7 is intentionally scoped to HIPAA law only.

### Schema

```jsonc
{
  "query_id": "hipaa-active-01",
  "query": "What is Protected Health Information under HIPAA?",
  "text": "What is Protected Health Information under HIPAA?",
  "language": "en",
  "expected_allowed": true,
  "expected_citation_irises": ["http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009"],
  "expected_blocked_irises": [],
  "expected_jurisdictions": ["US_HIPAA"],
  "gold_answer": "...",
  "gold_citations": ["http://example.org/legalauditor#Law_US_HIPAA_HITECH_2009"],
  "jurisdiction": "US_HIPAA",
  "topic": "HealthPrivacy",
  "notes": "active HITECH retrieval"
}
```

`query` and `text` are accepted aliases. `expected_citation_irises` and `gold_citations` are also accepted aliases for citation scoring. `gold_answer` is required for allowed rows, but blocked rows may leave it empty because their expected behavior is refusal/blocking, not answer similarity.

Gold citations use law-level IRIs such as `Law_US_HIPAA_HITECH_2009`. Recall@K normalizes retrieved article-level citations to the base law IRI before comparison.

## Running The Evaluation

Start the full stack, then run each mode:

```bash
python scripts/run_local_eval.py \
  --ground-truth data/eval/ground_truth.jsonl \
  --mode full \
  --output-dir data/eval

python scripts/run_local_eval.py \
  --ground-truth data/eval/ground_truth.jsonl \
  --mode ontology_gated \
  --output-dir data/eval

python scripts/run_local_eval.py \
  --ground-truth data/eval/ground_truth.jsonl \
  --mode baseline \
  --output-dir data/eval
```

Mode flags are sent to the gateway as bypass controls:

| Mode | Gateway flags |
|---|---|
| `baseline` | `bypass_reasoner=true`, `bypass_validator=true` |
| `ontology_gated` | `bypass_reasoner=false`, `bypass_validator=true` |
| `full` | `bypass_reasoner=false`, `bypass_validator=false` |

The baseline skips gateway reasoner and validator enforcement. The RAG service may still apply its own vector metadata and status filters unless those are separately disabled.

Each run writes `data/eval/results_<mode>.json`, a timestamped run directory under `data/eval/runs/`, and records per-query metrics in `data/eval/eval.db`.

## Plotting Results

Per-run trend curves:

```bash
python scripts/plot_eval_curves.py --db-path data/eval/eval.db
```

Cross-mode Phase 7 comparison charts require at least two `results_<mode>.json` files:

```bash
python scripts/plot_eval_curves.py --compare --results-dir data/eval --output-dir data/eval
```

Generated figures are written to `data/eval/figures/`:

| Figure | Description |
|---|---|
| `latency_trend.png` | Per-query latency with rolling mean |
| `throughput_trend.png` | Queries per second over time |
| `cumulative_core_metrics.png` | Cumulative accuracy, hit-rate, recall@K |
| `faithfulness_citation_trend.png` | Rolling faithfulness and citation strictness |
| `false_allow_false_block.png` | False-allow / false-block rates |
| `ontology_metrics.png` | Lifecycle compliance, stale leakage, jurisdiction alignment, etc. |
| `comparison_phase7_ontology.png` | Cross-mode ontology and safety metrics |
| `comparison_phase7_latency.png` | Cross-mode latency and throughput metrics |

## Key Metrics

| Metric | Description |
|---|---|
| `block_accuracy` | Fraction of queries where allow/block decision matches `expected_allowed` |
| `stale_leakage_rate` | Fraction of answers that cited a superseded or deprecated law |
| `jurisdiction_alignment_rate` | Fraction of answers whose citations match the expected jurisdiction |
| `lifecycle_compliance_rate` | Fraction of answers citing only Active laws |
| `false_allow_rate` | Fraction of queries that should have been blocked but were allowed |
| `false_block_rate` | Fraction of queries that should have been allowed but were blocked |
