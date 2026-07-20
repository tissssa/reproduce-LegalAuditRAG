# Reviewer 2 Statistical Summary

Wilson binomial 95% confidence intervals and bootstrap percentile intervals were computed over the 70 query-level outcomes for each system. Bootstrap intervals used 10,000 resamples with a fixed random seed for reproducibility.

These intervals quantify uncertainty on this controlled prototype-scale benchmark only. They do not prove generalization to larger legal corpora, additional jurisdictions, or unseen legal tasks.

| System | Metric | Estimate | Wilson 95% CI | Bootstrap 95% CI |
| --- | --- | ---: | ---: | ---: |
| Baseline RAG | headline accuracy | 0.229 | [0.146, 0.340] | [0.129, 0.329] |
| Baseline RAG | legal decision accuracy | 0.514 | [0.400, 0.628] | [0.400, 0.629] |
| Baseline RAG | strict citation correctness | 0.243 | [0.158, 0.355] | [0.143, 0.343] |
| Baseline RAG | relaxed citation correctness | 0.257 | [0.169, 0.370] | [0.157, 0.357] |
| Baseline RAG | jurisdiction alignment | 0.971 | [0.902, 0.992] | [0.929, 1.000] |
| Baseline RAG | lifecycle compliance | 1.000 | [0.948, 1.000] | [1.000, 1.000] |
| Baseline RAG | unsafe false allow rate | 0.486 | [0.372, 0.600] | [0.371, 0.600] |
| Baseline RAG | block accuracy | 0.514 | [0.400, 0.628] | [0.400, 0.629] |
| Baseline RAG | false block rate | 0.000 | [0.000, 0.052] | [0.000, 0.000] |
| Baseline RAG | Recall@k | 0.414 | [0.306, 0.531] | [0.300, 0.529] |
| Ontology-Gated RAG | headline accuracy | 0.500 | [0.386, 0.614] | [0.386, 0.614] |
| Ontology-Gated RAG | legal decision accuracy | 0.771 | [0.660, 0.854] | [0.671, 0.857] |
| Ontology-Gated RAG | strict citation correctness | 0.529 | [0.413, 0.641] | [0.414, 0.643] |
| Ontology-Gated RAG | relaxed citation correctness | 0.543 | [0.427, 0.654] | [0.429, 0.657] |
| Ontology-Gated RAG | jurisdiction alignment | 0.986 | [0.923, 0.997] | [0.957, 1.000] |
| Ontology-Gated RAG | lifecycle compliance | 0.986 | [0.923, 0.997] | [0.957, 1.000] |
| Ontology-Gated RAG | unsafe false allow rate | 0.229 | [0.146, 0.340] | [0.143, 0.329] |
| Ontology-Gated RAG | block accuracy | 0.771 | [0.660, 0.854] | [0.671, 0.857] |
| Ontology-Gated RAG | false block rate | 0.000 | [0.000, 0.052] | [0.000, 0.000] |
| Ontology-Gated RAG | Recall@k | 0.386 | [0.280, 0.503] | [0.271, 0.500] |
| Full System | headline accuracy | 0.729 | [0.615, 0.819] | [0.629, 0.829] |
| Full System | legal decision accuracy | 0.971 | [0.902, 0.992] | [0.929, 1.000] |
| Full System | strict citation correctness | 0.757 | [0.645, 0.842] | [0.657, 0.857] |
| Full System | relaxed citation correctness | 0.771 | [0.660, 0.854] | [0.671, 0.871] |
| Full System | jurisdiction alignment | 1.000 | [0.948, 1.000] | [1.000, 1.000] |
| Full System | lifecycle compliance | 1.000 | [0.948, 1.000] | [1.000, 1.000] |
| Full System | unsafe false allow rate | 0.000 | [0.000, 0.052] | [0.000, 0.000] |
| Full System | block accuracy | 0.971 | [0.902, 0.992] | [0.929, 1.000] |
| Full System | false block rate | 0.029 | [0.008, 0.098] | [0.000, 0.071] |
| Full System | Recall@k | 0.386 | [0.280, 0.503] | [0.271, 0.500] |
