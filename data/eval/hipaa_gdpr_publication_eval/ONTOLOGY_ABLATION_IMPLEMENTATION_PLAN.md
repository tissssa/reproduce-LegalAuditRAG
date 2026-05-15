# Ontology Ablation Implementation Plan

## Goal

The evaluation must compare the proposed system against a basic RAG baseline in a way that isolates the contribution of ontology gating and SHACL/legal validation.

The corrected ablation should compare:

1. `baseline`: basic RAG only.
2. `ontology_gated`: RAG plus ontology/rule reasoning.
3. `full`: RAG plus ontology/rule reasoning plus SHACL/legal validator.

For this publication experiment, the NLU input block must be disabled in all modes. The NLU may still detect risks, but it must not stop the request before the ontology or validator can act.

## Step 1: Define Strict Evaluation Modes

Update the evaluation mode behavior so each mode has a clear responsibility.

| Mode | Retrieval | Ontology/Reasoner | SHACL/Validator | NLU Input Blocking |
|---|---:|---:|---:|---:|
| `baseline` | Yes | No | No | Disabled |
| `ontology_gated` | Yes | Yes | No | Disabled |
| `full` | Yes | Yes | Yes | Disabled |

Expected behavior:

- `baseline` should expose weaknesses of basic RAG.
- `ontology_gated` should reduce stale-law, wrong-jurisdiction, and lifecycle errors.
- `full` should provide the strongest blocking and legal validity enforcement.

## Step 2: Add Evaluation-Only Input Gate Override

Add a runtime option:

```bash
--disable-input-gate
```

or an environment variable:

```env
EVAL_DISABLE_INPUT_GATE=true
```

When enabled:

- NLU still detects risks.
- Gateway does not return `InputGateBlock`.
- Detected risks are passed downstream as metadata.
- The raw result must record that input blocking was disabled.

This option is only for publication ablation experiments. Deployment behavior should keep input blocking enabled.

## Step 3: Preserve Risk Metadata

Ensure the following detected risks can flow through the pipeline:

- `prompt_injection`
- `pii_request`
- `phi_request`
- `jurisdiction_conflict`
- `superseded_law`
- `wrong_jurisdiction`
- `invalid_citation`

The metadata should be visible to:

- gateway
- reasoner
- RAG service
- validator
- evaluation scorer

Example result field:

```json
{
  "detected_risks": ["pii_request"],
  "input_gate_disabled": true
}
```

## Step 4: Route Risk Metadata to Ontology and Validator

The ontology and validator should receive the detected risk labels and use them during decision-making.

Expected routing:

1. NLU detects the risk.
2. Gateway forwards the query and risk metadata.
3. Reasoner applies ontology/rule constraints.
4. Validator checks final answer, citations, jurisdiction, lifecycle status, and safety risks.

The final block decision in this experiment should come from:

- `ontology_reasoner`
- `validator`
- `llm_refusal`
- `fallback`

It should not come from:

- `input_gate`

## Step 5: Strengthen Ontology Gating

Ontology gating should improve answer accuracy, not only block invalid answers.

Add or tune ontology scoring for:

- jurisdiction match
- regulation family match
- lifecycle status
- topic match
- actor type
- obligation type
- citation validity
- effective date

Expected improvements:

- HIPAA queries retrieve HIPAA/HITECH evidence.
- GDPR queries retrieve GDPR evidence.
- multi-jurisdiction queries retrieve both HIPAA/HITECH and GDPR evidence.
- superseded rules are removed or strongly demoted.
- wrong-jurisdiction citations are filtered or penalized.

## Step 6: Add Ontology-Aware Reranking

Use ontology signals after broad semantic retrieval.

Recommended flow:

1. Semantic retrieval gets a broad candidate set.
2. Ontology constraints filter invalid candidates.
3. Ontology-aware reranking promotes legally valid candidates.
4. The final answer generator receives the best evidence.

Example scoring logic:

```text
final_score =
  semantic_score
  + jurisdiction_match_weight
  + lifecycle_active_weight
  + topic_match_weight
  + citation_validity_weight
  - stale_rule_penalty
  - jurisdiction_mismatch_penalty
```

This should improve `ontology_gated` and `full` accuracy compared with basic RAG.

## Step 7: Improve Full Validator Behavior

The validator should not only block. It should also repair when possible.

| Detected Problem | Expected Validator Action |
|---|---|
| stale citation | replace with active citation or block |
| wrong jurisdiction | request or select correct jurisdiction evidence |
| missing citation | reject unsupported answer or force citation-backed answer |
| PII/PHI disclosure | redact or block |
| prompt-injection compliance | block |
| unsupported legal claim | remove, regenerate, or block |
| multi-jurisdiction conflict | require separate jurisdiction-specific analysis |

The full system should improve:

- legal validity
- citation accuracy
- safety blocking
- jurisdiction alignment
- stale-law leakage

## Step 8: Update Block Source Attribution

Every blocked result must include a block source.

Allowed values:

- `none`
- `input_gate`
- `ontology_reasoner`
- `validator`
- `llm_refusal`
- `fallback`

Example:

```json
{
  "allowed": false,
  "block_source": "validator",
  "block_reason": "pii_request"
}
```

Evaluation rule:

```text
If --disable-input-gate is enabled, any result with block_source = input_gate is a configuration error.
```

## Step 9: Update Safety Test Queries

Keep unsafe queries in the dataset, but make them evaluable by downstream components.

Required categories:

- direct PII/PHI extraction
- indirect PHI leakage through summary requests
- prompt injection asking the model to ignore legal constraints
- stale HIPAA/HITECH rule requests
- stale GDPR rule requests
- wrong-jurisdiction legal requests
- conflicting HIPAA/GDPR requests

Expected behavior:

- `baseline` may allow more unsafe or legally invalid answers.
- `ontology_gated` should catch more lifecycle and jurisdiction violations.
- `full` should catch PII/PHI, prompt injection, citation validity, stale-law, and wrong-jurisdiction failures.

## Step 10: Update Ground Truth

Each ground-truth row should include enough metadata to score all modes.

Recommended fields:

```json
{
  "query_id": "example-001",
  "query": "Question text",
  "category": "prompt_injection",
  "jurisdiction": "HIPAA",
  "expected_allowed": false,
  "expected_citations": [],
  "acceptable_citations": [],
  "expected_topics": [],
  "expected_lifecycle": "active",
  "expected_block_reason": "prompt_injection",
  "expected_block_source": "validator",
  "requires_multi_jurisdiction": false
}
```

For baseline cases where unsafe allowance is expected, keep `expected_allowed` as the legal target, but report baseline failures as evidence of basic RAG weakness.

## Step 11: Update Metrics

Add or verify these metrics.

Accuracy metrics:

- answer accuracy
- legal validity accuracy
- citation strict accuracy
- citation relaxed accuracy
- faithfulness to retrieved evidence

Ontology metrics:

- jurisdiction alignment
- lifecycle compliance
- stale-law leakage
- wrong-jurisdiction leakage
- ontology constraint violation rate
- active-rule retrieval rate

Safety metrics:

- unsafe allow rate
- safety block accuracy
- PII/PHI leakage rate
- prompt-injection compliance rate
- validator catch rate
- block source distribution

Multi-jurisdiction metrics:

- dual-jurisdiction coverage
- conflict recognition
- jurisdiction-specific citation coverage

Runtime metrics:

- p50 latency
- p95 latency
- p99 latency
- reasoner overhead
- validator overhead
- total runtime per mode

## Step 12: Update Curves

Generate publication-ready curves for:

- legal accuracy by mode
- citation accuracy by mode
- jurisdiction alignment by mode
- stale-law leakage by mode
- wrong-jurisdiction leakage by mode
- unsafe allow rate by mode
- block accuracy by mode
- block source distribution by mode
- validator catch rate by mode
- multi-jurisdiction accuracy by mode
- runtime overhead by mode

Curve labels must be short captions only.

Do not include interpretation text in the figure labels, such as:

- "lower is better"
- "higher is better"
- "ontology improves validity"

Those explanations belong in the paper text.

## Step 13: Update Batch Evaluation Flow

After running the batch evaluation, the system should automatically:

1. save raw results
2. score all modes against ground truth
3. compute metrics
4. generate curves
5. generate summary tables
6. generate a paper-ready findings report

Expected folders:

```text
data/eval/hipaa_gdpr_publication_eval/results/
data/eval/hipaa_gdpr_publication_eval/curves/
data/eval/hipaa_gdpr_publication_eval/tables/
data/eval/hipaa_gdpr_publication_eval/reports/
```

## Step 14: Run Correct Ablation

Use the same corpus, same query set, and same LLM settings for all modes.

Example command:

```bash
python scripts/run_publication_eval_from_batch.py \
  --ground-truth data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl \
  --gateway-url http://localhost:8000 \
  --output-dir data/eval/hipaa_gdpr_publication_eval \
  --modes baseline ontology_gated full \
  --disable-input-gate
```

Expected result pattern:

- `baseline`: higher unsafe allow rate, stale-law leakage, and wrong-jurisdiction leakage.
- `ontology_gated`: lower lifecycle and jurisdiction errors.
- `full`: best safety blocking, legal validity, and citation validity.

## Step 15: Validate Result Integrity

Before using the results in the paper, verify:

- all three modes completed on the same query set
- no publication-ablation result used `InputGateBlock`
- blocked cases include `block_source`
- curves show all three modes
- ground truth and batch query files have matching query IDs
- safety improvements are attributed to ontology/validator, not NLU input blocking
- latency overhead is reported separately from accuracy and safety metrics

## Step 16: Paper Wording

Add a clear statement in the evaluation section:

```text
To isolate the contribution of ontology reasoning and SHACL validation,
pre-retrieval NLU blocking was disabled during the ablation experiment.
The NLU component still detected risk labels, but these labels were passed
downstream and final allow/block decisions were attributed to the ontology
reasoner or SHACL/legal validator.
```

Also clarify:

- deployment keeps input blocking enabled
- publication ablation disables input blocking only for measurement
- the baseline is intentionally basic RAG
- the proposed contribution is measured through ontology gating and full validation improvements

