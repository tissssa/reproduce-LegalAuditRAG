# Reviewer 2 Reproducibility Table

| Item | Value | Evidence/File Path | Notes |
| --- | --- | --- | --- |
| LLM family/backend model | ollama / llama3.1:8b | results_full.jsonl raw_model_info | Publication logs record actual runtime raw_model_info. |
| LLM parameter size | 8B inferred from llama3.1:8b | results_full.jsonl raw_model_info | Inference from model tag; add exact model card citation manually if required. |
| Quantization scheme | Q4_K_M | ~/.ollama/models/manifests/registry.ollama.ai/library/llama3.1/8b; config blob sha256:455f34728c9b5dd3376378bfb809ee166c145b0b4c1f1a6feca069055066ef9a | Local manifest config sha256:455f34728c9b5dd3376378bfb809ee166c145b0b4c1f1a6feca069055066ef9a; model layer sha256:667b0c1932bc6ffc593ed1d03f895bf2dc8dc6df21db3042284a6f4416b06a29. Publication logs identify the same model tag but do not embed these digests. |
| Runtime backend | Ollama | results_full.jsonl; docker-compose.yml | LLM_PROVIDER defaults to ollama and result rows confirm provider. |
| Embedding model | BAAI/bge-m3 | services/common/vector_config.py; docker-compose.yml | VECTOR service config. |
| Reranker model | BAAI/bge-reranker-v2-m3; cross-encoder disabled in docker-compose | docker-compose.yml; services/vector_service.py | Hybrid retrieval remains active. |
| Vector database | Qdrant v1.12.3, collection laws | docker-compose.yml | Qdrant-backed vector store. |
| Triplestore | Ontotext GraphDB 10.8.0, repository legal-auditor | docker-compose.yml | Reasoner service queries GraphDB. |
| Reasoning libraries | GraphDB/SPARQL plus owlready2 and rdflib dependencies | requirements.txt; services/reasoner_service.py | Prototype combines triplestore reasoning/status resolution and Python RDF tooling. |
| SHACL library | pyshacl>=0.25 | requirements.txt; services/validator_service.py | Validator imports pyshacl.validate. |
| Python version used for reviewer scripts | 3.14.2 | local execution environment | Runtime for metrics scripts, not necessarily Docker image Python. |
| Hardware | NOT FOUND | Add CPU/GPU/RAM to manuscript or run log | No hardware manifest found in logs. |
| Decoding settings | num_predict=768; num_ctx=8192; temperature default 0.1 | results_full.jsonl; services/llm_service.py | Temperature is code/env default; result rows do not repeat it. |
| Top-k | 10 | mode_runs.json; eval_modes.db | Evaluation command top-k. |
| Chunk size/chunking strategy | Article-level chunk plus 120-220 token paragraph subchunks with 30-token overlap | services/common/chunking.py | Hierarchical chunking supports parent/child recall reporting. |
| Dependency file | requirements.txt | requirements.txt | Python dependencies available for reproducibility. |
