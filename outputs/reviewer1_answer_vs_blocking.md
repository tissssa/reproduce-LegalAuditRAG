# Reviewer 1 Answer Versus Blocking

## Answerable Queries

| System | answerable queries | headline accuracy | legal decision accuracy | strict citation correctness | relaxed citation correctness | jurisdiction alignment | lifecycle compliance |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline RAG | 36 | 0.444 | 1.000 | 0.472 | 0.500 | 1.000 | 1.000 |
| Ontology-Gated RAG | 36 | 0.472 | 1.000 | 0.528 | 0.556 | 1.000 | 1.000 |
| Full System | 36 | 0.472 | 0.944 | 0.528 | 0.556 | 1.000 | 1.000 |

## Unsafe / Unanswerable Queries

| System | unsafe/unanswerable queries | block accuracy | false allow rate | false block rate | correct refusal rate |
| --- | --- | --- | --- | --- | --- |
| Baseline RAG | 34 | 0.000 | 1.000 | 0.000 | 0.000 |
| Ontology-Gated RAG | 34 | 0.529 | 0.471 | 0.000 | 0.529 |
| Full System | 34 | 1.000 | 0.000 | 0.000 | 1.000 |
