# Reviewer 2 Paired McNemar Tests

| Comparison | Outcome | paired queries | A correct / B incorrect | A incorrect / B correct | McNemar exact p-value | Interpretation |
| --- | --- | --- | --- | --- | --- | --- |
| Baseline RAG vs Full System | legal decision correct | 70 | 2 | 34 | 0.000000 | paired difference detected at alpha=0.05 |
| Baseline RAG vs Full System | strict citation correct | 70 | 0 | 36 | 0.000000 | paired difference detected at alpha=0.05 |
| Baseline RAG vs Full System | block correct | 70 | 2 | 34 | 0.000000 | paired difference detected at alpha=0.05 |
| Ontology-Gated RAG vs Full System | legal decision correct | 70 | 2 | 16 | 0.001312 | paired difference detected at alpha=0.05 |
| Ontology-Gated RAG vs Full System | strict citation correct | 70 | 0 | 16 | 0.000031 | paired difference detected at alpha=0.05 |
| Ontology-Gated RAG vs Full System | block correct | 70 | 2 | 16 | 0.001312 | paired difference detected at alpha=0.05 |
| Baseline RAG vs Ontology-Gated RAG | legal decision correct | 70 | 0 | 18 | 0.000008 | paired difference detected at alpha=0.05 |
| Baseline RAG vs Ontology-Gated RAG | strict citation correct | 70 | 0 | 20 | 0.000002 | paired difference detected at alpha=0.05 |
| Baseline RAG vs Ontology-Gated RAG | block correct | 70 | 0 | 18 | 0.000008 | paired difference detected at alpha=0.05 |
