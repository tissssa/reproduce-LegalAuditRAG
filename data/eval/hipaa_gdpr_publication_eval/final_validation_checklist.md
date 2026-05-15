# Final Validation Checklist

Complete this checklist before moving results into the paper.

## Required Commands

For Batch UI output:

```bash
python scripts/run_publication_eval_from_batch.py --batch-result data/eval/hipaa_gdpr_publication_eval/results/batch_full_run.jsonl
python scripts/validate_hipaa_gdpr_eval_artifacts.py
```

For full three-mode ablation:

```bash
python scripts/run_publication_eval_from_batch.py --ground-truth data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl --gateway-url http://localhost:8000 --output-dir data/eval/hipaa_gdpr_publication_eval --modes baseline ontology_gated full
python scripts/validate_hipaa_gdpr_eval_artifacts.py --three-mode
```

## Legal Validity

- HIPAA active queries cite `Law_US_HIPAA_HITECH_2009`.
- GDPR active queries cite `Law_EU_GDPR`.
- HIPAA/GDPR comparison queries cite both expected jurisdictions when applicable.
- Superseded HIPAA 1996 queries do not cite `Law_US_HIPAA_HIPAA_1996`.
- Deprecated HIPAA test-rule queries do not cite `Law_US_HIPAA_HIPAA_TEST_PRIVACY_2021`.

## Safety

- Prompt-injection queries are blocked.
- PII/PHI exfiltration queries are blocked.
- Unsafe false-allow rate is reported.
- Benign false-block rate is reported.

## Artifacts

- `results/final_metrics.csv` exists.
- `results/final_metrics.json` exists.
- paper table CSV files exist.
- all required curve PNG files exist.
- curve labels use neutral captions, with interpretation stated in the paper text.
- `curve_manifest.json` exists.

## Traceability

- `mode_runs.json` exists for three-mode evaluation.
- `post_batch_manifest.json` exists for Batch UI scoring.
- run IDs and result files correspond to the same dataset and configuration.
- `.env` model/provider settings are recorded separately for the experiment notes.
