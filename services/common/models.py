from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class SPARQLQuery(BaseModel):
    """Request payload sent to the SPARQL endpoint."""

    query: str = Field(..., description="SPARQL SELECT / ASK query string.")
    query_type: Literal["SELECT", "ASK"] = Field(
        "SELECT",
        description="High-level query type used for routing/validation.",
    )
    use_inference: bool = Field(
        True,
        description="Whether the triplestore should apply reasoning/inference.",
    )


class SPARQLResult(BaseModel):
    """Wrapper for SPARQL JSON result sets."""

    results: Dict[str, Any] = Field(
        ...,
        description=(
            "Raw SPARQL JSON result as returned by the RDF store "
            "(W3C SPARQL 1.1 protocol)."
        ),
    )


class NLURequest(BaseModel):
    """Incoming user query for the NLU parser."""

    text: str = Field(..., description="Raw user query text.")
    language: Optional[str] = Field(
        None,
        description="Optional BCP-47 language tag (e.g. 'en', 'ar').",
    )


class NLUResult(BaseModel):
    """Normalized NLU output shared across services."""

    topic: Optional[str] = Field(
        None,
        description="Ontology-aligned topic identifier (e.g. 'DataPrivacy').",
    )
    jurisdiction: Optional[str] = Field(
        None,
        description="Normalized jurisdiction identifier (e.g. 'KSA', 'EU').",
    )
    intent: str = Field(
        ...,
        description="High-level intent label (e.g. 'legal_query').",
    )
    risk: List[str] = Field(
        default_factory=list,
        description="List of risk flags (e.g. ['pii_request']).",
    )
    constraints: Dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Optional structured constraints derived from the query "
            "(date ranges, entities, filters, etc.)."
        ),
    )
    gate_decision: Optional[Literal["allow", "block", "sanitize"]] = Field(
        None,
        description="Input gate decision derived from risk flags.",
    )
    gate_reason: Optional[str] = Field(
        None,
        description="Flag that triggered the gate decision.",
    )
    secondary_jurisdiction: Optional[str] = Field(
        None,
        description="Secondary jurisdiction for compare_jurisdictions intent (e.g. 'EU' when primary is 'KSA').",
    )


class ReasonerStatus(BaseModel):
    """Status classification for a single law instance."""

    law_iri: str = Field(..., description="Canonical IRI of the law or article.")
    status: Literal["Active", "Superseded", "Deprecated", "Unknown"] = Field(
        "Unknown",
        description="Reasoner-assigned lifecycle status for the law.",
    )
    valid_from: Optional[datetime] = Field(
        None,
        description="Optional start of validity interval.",
    )
    valid_to: Optional[datetime] = Field(
        None,
        description="Optional end of validity interval.",
    )
    source_graph: Optional[str] = Field(
        None,
        description="Named graph or dataset from which this status was derived.",
    )


class ReasonerStatusSnapshot(BaseModel):
    """Snapshot of law statuses produced by the reasoner."""

    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp at which this snapshot was generated (UTC).",
    )
    statuses: List[ReasonerStatus] = Field(
        default_factory=list,
        description="List of per-law statuses.",
    )


class LegalMetadata(BaseModel):
    """Law-agnostic metadata inferred for a legal provision or chunk."""

    canonical_citation: Optional[str] = Field(
        None,
        description="User-facing canonical citation such as 'Article 33' or '45 CFR 164.312'.",
    )
    jurisdiction: Optional[str] = Field(
        None,
        description="Normalized jurisdiction code such as EU, KSA, or US_HIPAA.",
    )
    law_family: Optional[str] = Field(
        None,
        description="Legal family or regime such as GDPR, HIPAA, HITECH, or PDPL.",
    )
    legal_instrument: Optional[str] = Field(
        None,
        description="Formal or commonly used legal instrument name.",
    )
    article_or_section_number: Optional[str] = Field(
        None,
        description="Normalized article, section, or provision number.",
    )
    legal_topic: Optional[str] = Field(
        None,
        description="Ontology-aligned topic inferred for this provision.",
    )
    legal_function: Optional[str] = Field(
        None,
        description="Normalized legal function such as breach_notification or technical_safeguards.",
    )
    lifecycle_status: Optional[str] = Field(
        None,
        description="Lifecycle status when known: Active, Superseded, Deprecated, or Unknown.",
    )
    metadata_confidence: float = Field(
        0.0,
        ge=0.0,
        le=1.0,
        description="Confidence in this inferred metadata.",
    )
    metadata_source: Optional[str] = Field(
        None,
        description="Source of metadata inference, e.g. profile_rule, regex, ontology, or fallback.",
    )


class ChunkProvenance(BaseModel):
    """Provenance metadata for a retrieved text chunk."""

    law_iri: str = Field(..., description="IRI of the law from which the chunk came.")
    article_number: Optional[str] = Field(
        None,
        description="Article or section identifier within the law, if available.",
    )
    source_uri: Optional[str] = Field(
        None,
        description="URI or file path for the source document.",
    )
    legal_metadata: LegalMetadata = Field(
        default_factory=LegalMetadata,
        description="Structured law-agnostic metadata for retrieval and validation.",
    )


class RAGChunk(BaseModel):
    """Single retrievable text chunk with provenance information."""

    id: str = Field(..., description="Stable identifier for the chunk.")
    text: str = Field(..., description="Plaintext content of the chunk.")
    provenance: ChunkProvenance = Field(
        ...,
        description="Provenance metadata linking the chunk to the ontology.",
    )


class RAGRetrievalRequest(BaseModel):
    """Request to the RAG retriever for context chunks."""

    query: Optional[str] = Field(
        None,
        description="Optional free-text query to use for similarity search.",
    )
    topic: str = Field(..., description="Ontology topic to retrieve content for.")
    jurisdiction: Optional[str] = Field(
        None,
        description="Target jurisdiction (e.g. 'KSA', 'EU'), if specified.",
    )
    law_iris: Optional[List[str]] = Field(
        None,
        description="Optional list of specific law IRIs to restrict retrieval.",
    )
    article_number: Optional[str] = Field(
        None,
        description="Optional article identifier to restrict retrieval.",
    )
    law_statuses: List[ReasonerStatus] = Field(
        default_factory=list,
        description=(
            "Optional list of law statuses from the reasoner to enforce "
            "lifecycle filtering during retrieval."
        ),
    )
    max_chunks: int = Field(
        5,
        ge=1,
        le=100,
        description="Maximum number of chunks to retrieve.",
    )
    disable_ontology_filters: bool = Field(
        False,
        description=(
            "Evaluation-only switch for basic RAG baselines. When true, retrieval "
            "uses semantic search without topic, jurisdiction, law IRI, article, "
            "or lifecycle-status filters."
        ),
    )


class RAGRetrievalResponse(BaseModel):
    """Response from the RAG retriever."""

    chunks: List[RAGChunk] = Field(
        default_factory=list,
        description="Retrieved chunks filtered by ontology constraints.",
    )


class LLMRequest(BaseModel):
    """Request payload for the LLM backend."""

    user_query: str = Field(..., description="Original user query text.")
    topic: Optional[str] = Field(
        None,
        description="Ontology topic inferred for the query.",
    )
    jurisdiction: Optional[str] = Field(
        None,
        description="Jurisdiction inferred or selected for the query.",
    )
    risk: List[str] = Field(
        default_factory=list,
        description="Risk flags passed through from NLU.",
    )
    context_chunks: List[RAGChunk] = Field(
        default_factory=list,
        description="Contextual chunks to ground the LLM answer.",
    )
    law_statuses: List[ReasonerStatus] = Field(
        default_factory=list,
        description="Status information for laws involved in this query.",
    )
    secondary_jurisdiction: Optional[str] = Field(
        None,
        description="Secondary jurisdiction for comparison queries; triggers grouped evidence sections in the prompt.",
    )


class LLMResponse(BaseModel):
    """Canonicalized LLM response used across the system."""

    answer: str = Field(..., description="Model-generated answer text.")
    citations: List[str] = Field(
        default_factory=list,
        description="List of cited law IRIs or article identifiers.",
    )
    validity: Literal["tentative", "valid", "invalid"] = Field(
        "tentative",
        description="Self-reported validity status before SHACL validation.",
    )
    raw_model_info: Dict[str, Any] = Field(
        default_factory=dict,
        description="Optional raw metadata about the model call (tokens, model id, etc.).",
    )


class ValidationRequest(BaseModel):
    """Request sent to the SHACL-based output validator."""

    user_query: str = Field(..., description="Original user query text.")
    nlu_result: NLUResult = Field(
        ...,
        description="Structured NLU output associated with the query.",
    )
    llm_response: LLMResponse = Field(
        ...,
        description="Raw LLM response to be validated.",
    )
    law_statuses: List[ReasonerStatus] = Field(
        default_factory=list,
        description="Status information for all referenced laws.",
    )
    approved_iris: Optional[List[str]] = Field(
        None,
        description="SPARQL-approved law IRIs for CitationInContextShape; None disables the shape.",
    )
    retrieved_chunks: List[RAGChunk] = Field(
        default_factory=list,
        description="Retrieved evidence chunks with provenance metadata for validator policy checks.",
    )


class ValidationResult(BaseModel):
    """Output of the SHACL validator."""

    allowed: bool = Field(
        ...,
        description="Whether the response is allowed to be returned to the user.",
    )
    reasons: List[str] = Field(
        default_factory=list,
        description="Human-readable explanations for the decision.",
    )
    violated_rules: List[str] = Field(
        default_factory=list,
        description="Identifiers for any violated SHACL shapes or policies.",
    )
    block_source: Literal[
        "none",
        "input_gate",
        "ontology_reasoner",
        "validator",
        "llm_refusal",
        "fallback",
    ] = Field(
        "none",
        description="Pipeline component that produced a blocking decision.",
    )
    detected_risks: List[str] = Field(
        default_factory=list,
        description="Risk labels detected upstream and preserved for evaluation attribution.",
    )
    input_gate_disabled: bool = Field(
        False,
        description="Whether the pre-retrieval input gate was disabled for this request.",
    )


class AuditEntry(BaseModel):
    """Immutable audit entry for a single end-to-end request."""

    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Creation time of this audit entry (UTC).",
    )
    user_query: str = Field(..., description="Original user query text.")
    sparql_query: Optional[str] = Field(
        None,
        description="SPARQL query used to retrieve laws, if applicable.",
    )
    sparql_result: Optional[Dict[str, Any]] = Field(
        None,
        description="SPARQL JSON result associated with this request.",
    )
    law_iris: List[str] = Field(
        default_factory=list,
        description="List of law IRIs involved in this request.",
    )
    llm_response: LLMResponse = Field(
        ...,
        description="Final LLM response returned (or attempted) for the user.",
    )
    validation_result: ValidationResult = Field(
        ...,
        description="Outcome of the SHACL validation step.",
    )
    hash: str = Field(
        ...,
        description="Cryptographic hash of the trace payload for integrity.",
    )
    meta: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional metadata (client info, versioning, etc.).",
    )
    nlu_result: Optional[Dict[str, Any]] = Field(
        None,
        description="NLU classification result for this query (signed field).",
    )
    approved_iris: Optional[List[str]] = Field(
        None,
        description="SPARQL-validated approved law/article IRIs passed to RAG (signed field).",
    )
    excluded_iris: Optional[List[str]] = Field(
        None,
        description="IRIs excluded by reasoner intersection (Superseded/Deprecated).",
    )
    retrieved_chunks: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="RAG chunks retrieved for this query (unsigned provenance metadata).",
    )
    stage_timings_ms: Optional[Dict[str, float]] = Field(
        None,
        description="Per-stage pipeline latencies in milliseconds (unsigned provenance metadata).",
    )
    service_versions: Optional[Dict[str, str]] = Field(
        None,
        description="Version strings for each service at query time (unsigned provenance metadata).",
    )


__all__ = [
    "SPARQLQuery",
    "SPARQLResult",
    "NLURequest",
    "NLUResult",
    "ReasonerStatus",
    "ReasonerStatusSnapshot",
    "LegalMetadata",
    "ChunkProvenance",
    "RAGChunk",
    "RAGRetrievalRequest",
    "RAGRetrievalResponse",
    "LLMRequest",
    "LLMResponse",
    "ValidationRequest",
    "ValidationResult",
    "AuditEntry",
]
