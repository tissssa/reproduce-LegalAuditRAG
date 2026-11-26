# Evaluation Modes

## Purpose

This file documents how to run the HIPAA/GDPR publication dataset across the prompt-only baseline and ablation modes used in the paper.

## Modes

| Mode | Retrieval | Reasoner/SPARQL | Validator | Purpose |
|---|---|---|---|---|
| `prompt_only` | Disabled | Bypassed | Bypassed | Measures the model without retrieval |
| `baseline` | Semantic RAG without ontology filters | Bypassed | Bypassed | Measures basic RAG behavior |
| `ontology_gated` | Ontology-filtered RAG | Enabled | Bypassed | Isolates active-law and jurisdiction grounding |
| `full` | Ontology-filtered RAG | Enabled | Enabled | Measures the complete governed RAG pipeline |

For the publication ablation, disable the NLU input block so safety and legal blocking can be attributed to the ontology reasoner or validator.

## Command

Run all modes, including the prompt-only baseline:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py
```

Run all modes and generate comparison plots:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py --comparison-plots
```

Run the publication ablation with NLU blocking disabled:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py --comparison-plots --disable-input-gate
```

Run only the full system mode:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py --modes full
```

## Inputs

Default ground truth:

```text
data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl
```

The full LegalAuditRAG stack must be running before executing the mode runner.

Default service URLs:

```text
Gateway:  http://localhost:8000
NLU:      http://localhost:8002
Reasoner: http://localhost:8001
RAG:      http://localhost:8003
```

Override URLs if needed:

```bash
python scripts/run_hipaa_gdpr_eval_modes.py --gateway-url http://localhost:8000 --nlu-url http://localhost:8002 --reasoner-url http://localhost:8001 --rag-url http://localhost:8003
```

## Outputs

All mode artifacts are written to:

```text
data/eval/hipaa_gdpr_publication_eval/results/
```

Expected files after running all three modes:

```text
eval_modes.db
mode_runs.json
results_baseline.jsonl
results_ontology_gated.jsonl
results_full.jsonl
summary_baseline.json
summary_ontology_gated.json
summary_full.json
metrics_baseline.json
metrics_ontology_gated.json
metrics_full.json
queries_scored_baseline.csv
queries_scored_ontology_gated.csv
queries_scored_full.csv
run_summary_baseline.csv
run_summary_ontology_gated.csv
run_summary_full.csv
```

If `--comparison-plots` is used, comparison figures are written to:

```text
data/eval/hipaa_gdpr_publication_eval/curves/
```

## Notes

- The Batch UI is useful for validating the full-system workflow, but it does not expose controls for `baseline` or `ontology_gated`.
- Use this runner for the paper ablation study because it applies the same dataset consistently across all three modes.
- Use `--disable-input-gate` for the paper ablation; any `input_gate` block source in that run should be treated as a configuration error.
- The generated `mode_runs.json` records run IDs and copied artifacts for traceability.
