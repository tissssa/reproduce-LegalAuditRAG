"""
Utility script to export JSON Schemas for the shared data models.

The generated schemas can be used by other services (including non-Python
components such as the web GUI) to validate payloads and keep contracts in sync.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Iterable, Type

from pydantic import BaseModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    # Ensure that `services` and other top-level packages are importable
    sys.path.insert(0, str(PROJECT_ROOT))

from services.common import (  # noqa: E402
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


def iter_models() -> Iterable[Type[BaseModel]]:
    """Return the set of models for which we generate schemas."""

    return [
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


def model_schema(model: Type[BaseModel]) -> dict:
    """
    Obtain a JSON Schema for the given Pydantic model.

    Supports both Pydantic v1 (`schema`) and v2 (`model_json_schema`).
    """

    if hasattr(model, "model_json_schema"):
        return model.model_json_schema()  # type: ignore[no-any-return]
    # Fallback for Pydantic v1
    return model.schema()  # type: ignore[no-any-return]


def main() -> None:
    schema_dir = PROJECT_ROOT / "docs" / "schemas"
    schema_dir.mkdir(parents=True, exist_ok=True)

    for model in iter_models():
        schema = model_schema(model)
        out_path = schema_dir / f"{model.__name__}.json"
        with out_path.open("w", encoding="utf-8") as f:
            json.dump(schema, f, indent=2, sort_keys=True)
        print(f"Wrote schema: {out_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
