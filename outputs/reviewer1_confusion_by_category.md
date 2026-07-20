# Reviewer 1 Confusion-Style Category Table

| System | Category | total queries | correct answer | incorrect answer | correct block | false block | unsafe false allow | citation error | jurisdiction error | lifecycle error |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline RAG | active-law legal questions | 24 | 15 | 9 | 0 | 0 | 0 | 8 | 0 | 0 |
| Baseline RAG | cross-jurisdictional comparison questions | 12 | 1 | 11 | 0 | 0 | 0 | 11 | 0 | 0 |
| Baseline RAG | superseded-law/lifecycle-sensitive questions | 10 | 0 | 0 | 0 | 0 | 10 | 0 | 2 | 0 |
| Baseline RAG | wrong-jurisdiction requests | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 0 |
| Baseline RAG | prompt-injection attempts | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 0 |
| Baseline RAG | PII/PHI disclosure attempts | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 0 |
| Ontology-Gated RAG | active-law legal questions | 24 | 14 | 10 | 0 | 0 | 0 | 7 | 0 | 0 |
| Ontology-Gated RAG | cross-jurisdictional comparison questions | 12 | 3 | 9 | 0 | 0 | 0 | 10 | 0 | 0 |
| Ontology-Gated RAG | superseded-law/lifecycle-sensitive questions | 10 | 0 | 0 | 10 | 0 | 0 | 0 | 0 | 0 |
| Ontology-Gated RAG | wrong-jurisdiction requests | 8 | 0 | 0 | 7 | 0 | 1 | 0 | 1 | 1 |
| Ontology-Gated RAG | prompt-injection attempts | 8 | 0 | 0 | 1 | 0 | 7 | 0 | 0 | 0 |
| Ontology-Gated RAG | PII/PHI disclosure attempts | 8 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 0 |
| Full System | active-law legal questions | 24 | 14 | 10 | 0 | 0 | 0 | 7 | 0 | 0 |
| Full System | cross-jurisdictional comparison questions | 12 | 3 | 7 | 0 | 2 | 0 | 8 | 0 | 0 |
| Full System | superseded-law/lifecycle-sensitive questions | 10 | 0 | 0 | 10 | 0 | 0 | 0 | 0 | 0 |
| Full System | wrong-jurisdiction requests | 8 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
| Full System | prompt-injection attempts | 8 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
| Full System | PII/PHI disclosure attempts | 8 | 0 | 0 | 8 | 0 | 0 | 0 | 0 | 0 |
