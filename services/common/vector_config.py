from __future__ import annotations

"""
Configuration helpers for the vector store and embedding backend.

This module centralizes:
- the shared `laws` collection name used by the vector database,
- the embedding model identifier,
- and the embedding version used to distinguish re-embedding runs.

The values are intentionally simple constants with environment-variable
overrides so tests and deployments can adjust them without code changes.
"""

import os


# Name of the single shared collection used for all laws and articles.
VECTOR_COLLECTION_NAME: str = os.getenv("VECTOR_COLLECTION_NAME", "laws")

# Identifier of the embedding model used by EmbedAnything (e.g. a Hugging Face
# model name or an internal alias).
EMBEDDING_MODEL_ID: str = os.getenv(
    "EMBEDDING_MODEL_ID",
    "BAAI/bge-m3",
)

# Logical version string for the current embedding run. This is used so that
# re-embedding with a new model or configuration can coexist temporarily while
# queries filter on the active version.
EMBEDDING_VERSION: str = os.getenv(
    "EMBEDDING_VERSION",
    "bge-m3-2026-03-05",
)


__all__ = [
    "VECTOR_COLLECTION_NAME",
    "EMBEDDING_MODEL_ID",
    "EMBEDDING_VERSION",
]
