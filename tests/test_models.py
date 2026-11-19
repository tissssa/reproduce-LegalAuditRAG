from __future__ import annotations

from typing import Type

from pydantic import BaseModel

from services.common import (
    AuditEntry,
    LLMRequest,
    LLMResponse,
    NLURequest,
    NLUResult,
    RAGChunk,
    RAGRetrievalRequest,
    RAGRetrievalResponse,
    ReasonerStatus,
    ReasonerStatusSnapshot,
    SPARQLQuery,
    SPARQLResult,
    ValidationRequest,
    ValidationResult,
)


def _schema_for(model: Type[BaseModel]) -> dict:
    if hasattr(model, "model_json_schema"):
        return model.model_json_schema()
    return model.schema()


def test_models_produce_valid_json_schemas() -> None:
    """Basic smoke test: all models should export JSON Schemas."""

    models = [
        SPARQLQuery,
        SPARQLResult,
        NLURequest,
        NLUResult,
        ReasonerStatus,
        ReasonerStatusSnapshot,
        RAGChunk,
        RAGRetrievalRequest,
        RAGRetrievalResponse,
        LLMRequest,
        LLMResponse,
        ValidationRequest,
        ValidationResult,
        AuditEntry,
    ]

    for model in models:
        schema = _schema_for(model)
        assert isinstance(schema, dict)
        assert schema.get("title") == model.__name__

