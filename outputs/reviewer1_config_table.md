# Reviewer 1 Configuration Table

| Setting | Baseline RAG | Ontology-Gated RAG | Full System | Evidence/File Path |
| --- | --- | --- | --- | --- |
| Corpus used | HIPAA/HITECH/GDPR publication corpus: data/source_laws/*.pdf; 70-query ground truth | HIPAA/HITECH/GDPR publication corpus: data/source_laws/*.pdf; 70-query ground truth | HIPAA/HITECH/GDPR publication corpus: data/source_laws/*.pdf; 70-query ground truth | README.md; data/eval/hipaa_gdpr_publication_eval/ground_truth.jsonl; data/source_laws/ |
| Chunking method | Hierarchical article chunk plus 120-220 token overlapping subchunks | Hierarchical article chunk plus 120-220 token overlapping subchunks | Hierarchical article chunk plus 120-220 token overlapping subchunks | services/common/chunking.py |
| Embedding model | BAAI/bge-m3 | BAAI/bge-m3 | BAAI/bge-m3 | services/common/vector_config.py; docker-compose.yml |
| Vector database/index | Qdrant collection 'laws' | Qdrant collection 'laws' | Qdrant collection 'laws' | README.md; services/vector_service.py; docker-compose.yml |
| Top-k | 10 | 10 | 10 | data/eval/hipaa_gdpr_publication_eval/results/eval_modes.db; mode_runs.json |
| Reranker | Hybrid dense/BM25 fusion with optional cross-encoder; gateway LLM rerank disabled unless GATEWAY_ENABLE_LLM_RERANK=true | Hybrid dense/BM25 fusion with optional cross-encoder; gateway LLM rerank disabled unless GATEWAY_ENABLE_LLM_RERANK=true | Hybrid dense/BM25 fusion with optional cross-encoder; gateway LLM rerank disabled unless GATEWAY_ENABLE_LLM_RERANK=true | services/vector_service.py; services/gateway_service.py |
| Prompt template | services.llm_service.build_prompt ontology-grounded legal answer template | services.llm_service.build_prompt ontology-grounded legal answer template | services.llm_service.build_prompt ontology-grounded legal answer template | services/llm_service.py |
| LLM backend | ollama / llama3.1:8b | ollama / llama3.1:8b | ollama / llama3.1:8b | results_*.jsonl raw_model_info |
| Decoding settings | num_predict=768; num_ctx=8192; temperature default in services/llm_service.py | num_predict=768; num_ctx=8192; temperature default in services/llm_service.py | num_predict=768; num_ctx=8192; temperature default in services/llm_service.py | results_*.jsonl raw_model_info; services/llm_service.py |
| Ontology gate enabled | disabled | enabled | enabled | scripts/run_local_eval.py; mode_runs.json |
| Output validator enabled | disabled | disabled | enabled | scripts/run_local_eval.py; data/eval/hipaa_gdpr_publication_eval/evaluation_modes.md |
| Audit logging enabled | enabled; result rows contain audit_hash | enabled; result rows contain audit_hash | enabled; result rows contain audit_hash | results_*.jsonl audit_hash; services/audit_service.py |
