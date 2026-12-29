# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Data card API DTOs for GET and PATCH /document-sets/{id}/data-card.

Response DTOs:
  - DataCardResponse: The full card, descriptive fields and the nested ``flows`` provenance

Request DTOs:
  - DataCardUpdateRequest: PATCH body; only the descriptive fields, unknown fields refused

The response models carry no length limits, because they describe what is stored and a stored value must
always be readable. The request model enforces the limits.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .field_definitions import (
    DATA_CARD_CURATOR_FIELD_MAX_LENGTH,
    DATA_CARD_LANGUAGE_MAX_LENGTH,
    DESCRIPTION_MAX_LENGTH,
    DESCRIPTION_MIN_LENGTH,
    DESCRIPTION_PATTERN,
)

# ============================================================================
# RESPONSE DTOs
# ============================================================================


class DataCardCuratorResponse(BaseModel):
    """The person or group that curates the document set."""

    id: str | None = Field(default=None, description="Identifier of the curator", examples=["jane.doe"])
    type: str | None = Field(default=None, description="Kind of curator", examples=["user"])


class DataCardDocumentsResponse(BaseModel):
    """Document counts and sizes of a job."""

    input_count: int | None = Field(default=None, description="Documents received", examples=[120])
    processed_count: int | None = Field(default=None, description="Documents stored", examples=[118])
    input_size: int | None = Field(default=None, description="Size of the documents received, in bytes")
    processed_size: int | None = Field(default=None, description="Size of the documents stored, in bytes")


class DataCardSourceResponse(BaseModel):
    """A location an ingest source reads from. Never holds credentials."""

    input: str | None = Field(default=None, description="Provider name", examples=["s3"])
    name: str | None = Field(default=None, description="Bucket, drive, host or first path", examples=["support-bucket"])
    paths: list[str] = Field(default_factory=list, description="Prefixes, folders, paths or URLs read")


class DataCardEmbeddingResponse(BaseModel):
    """An embedding model used by an embeddings operator."""

    type: str | None = Field(default=None, description="Vector kind, dense or binary", examples=["dense"])
    provider: str | None = Field(default=None, description="Embedding provider", examples=["watsonx"])
    model_id: str | None = Field(default=None, description="Model identifier")
    feature: str | None = Field(default=None, description="Column holding the vectors", examples=["embeddings"])
    dimension_size: int | None = Field(default=None, description="Vector dimension", examples=[768])


class DataCardChunkDetailsResponse(BaseModel):
    """Chunking settings of a chunker operator."""

    type: str | None = Field(default=None, description="Chunking method", examples=["hybrid"])
    size: int | None = Field(default=None, description="Chunk size", examples=[512])


class DataCardFeatureMappingResponse(BaseModel):
    """One feature mapped to a column of the derivative store."""

    feature_name: str | None = Field(default=None, description="Feature in the table")
    mapped_column_name: str | None = Field(default=None, description="Column name in the store")


class DataCardEntityTableResponse(BaseModel):
    """An entity table that an entity_store operator writes to."""

    name: str | None = Field(default=None, description="Table name", examples=["entity_Invoice"])
    path: str | None = Field(
        default=None,
        description="Table name, with the schema for PostgreSQL",
        examples=["entity_Invoice", "docpipe_entities.entity_Invoice"],
    )


class DataCardDerivativeStoreResponse(BaseModel):
    """A store a flow writes derived data to. Holds no connection parameters."""

    name: str | None = Field(default=None, description="Store provider", examples=["opensearch"])
    path: str | None = Field(default=None, description="Index or collection name", examples=["support_v1"])
    connection: str | None = Field(default=None, description="Connection label", examples=["opensearch-prod"])
    add_sparse_vector: bool | None = Field(default=None, description="Whether a sparse vector is also written")
    similarity: str | None = Field(
        default=None, description="Vector similarity the flow asks for", examples=["cosine", "inner_product", "l2"]
    )
    feature_mappings: list[DataCardFeatureMappingResponse] | None = Field(
        default=None, description="Feature to column mappings, null when not set"
    )
    entities: list[DataCardEntityTableResponse] | None = Field(
        default=None, description="Tables of an entity_store operator, null for a vector index"
    )


class DataCardOperatorResponse(BaseModel):
    """One operator of the flow that took part in a run."""

    type: str | None = Field(default=None, description="Operator type", examples=["ingest_source"])
    node_id: str | None = Field(default=None, description="Node ID in the flow definition")
    name: str | None = Field(default=None, description="Node name in the flow definition")
    sources: list[DataCardSourceResponse] = Field(default_factory=list, description="Ingest locations")
    embeddings: list[DataCardEmbeddingResponse] = Field(default_factory=list, description="Embedding models")
    chunk_details: DataCardChunkDetailsResponse | None = Field(default=None, description="Chunking settings")
    derivative_store: DataCardDerivativeStoreResponse | None = Field(default=None, description="Derivative store")


class DataCardRunResponse(BaseModel):
    """One execution of a flow."""

    id: str | None = Field(default=None, description="Job run identifier")
    executed_at: str | None = Field(default=None, description="Start of the run (RFC 3339, UTC)")
    duration: int | None = Field(default=None, description="Duration in whole seconds")
    operators: list[DataCardOperatorResponse] = Field(default_factory=list, description="Operators of the run")


class DataCardJobResponse(BaseModel):
    """A job of a flow and its runs."""

    id: str | None = Field(default=None, description="Job identifier")
    name: str | None = Field(default=None, description="Job name")
    documents: DataCardDocumentsResponse | None = Field(default=None, description="Document counts and sizes")
    runs: list[DataCardRunResponse] = Field(default_factory=list, description="Runs of the job")


class DataCardFlowDetailsResponse(BaseModel):
    """Identity and jobs of a flow."""

    id: str | None = Field(default=None, description="Flow identifier")
    name: str | None = Field(default=None, description="Current flow name, or the name recorded at run time")
    jobs: list[DataCardJobResponse] = Field(default_factory=list, description="Jobs of the flow")


class DataCardFlowResponse(BaseModel):
    """A flow that wrote to the document set."""

    type: str | None = Field(default=None, description="Flow kind", examples=["docpipe_flow"])
    details: DataCardFlowDetailsResponse = Field(
        default_factory=DataCardFlowDetailsResponse, description="Flow identity and jobs"
    )


class DataCardResponse(BaseModel):
    """Response DTO for the data card of a document set.

    The descriptive fields are curated by users. ``flows`` is recorded by pipeline runs and is read-only.
    ``propagate_source_acls`` is true, false, or null when no run has been recorded and nobody has declared it.
    """

    purpose: str | None = Field(default=None, description="Why the document set exists")
    summary: str | None = Field(default=None, description="What the document set contains")
    curator: DataCardCuratorResponse | None = Field(default=None, description="Who curates the document set")
    language: str | None = Field(default=None, description="Language of the documents", examples=["en"])
    collection_criteria: str | None = Field(default=None, description="How documents were selected")
    propagate_source_acls: bool | None = Field(
        default=None, description="Whether the source access control lists are propagated; null when unknown"
    )
    flows: list[DataCardFlowResponse] = Field(default_factory=list, description="Flows that wrote to the set")

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "purpose": "Support knowledge base",
                    "summary": None,
                    "curator": {"id": "jane.doe", "type": "user"},
                    "language": "en",
                    "collection_criteria": None,
                    "propagate_source_acls": False,
                    "flows": [
                        {
                            "type": "docpipe_flow",
                            "details": {
                                "id": "5d0c1f4a-1c6e-4a54-9d0c-6f1f6f0f9a11",
                                "name": "support-ingest",
                                "jobs": [
                                    {
                                        "id": "job-1",
                                        "name": None,
                                        "documents": {
                                            "input_count": 120,
                                            "processed_count": 120,
                                            "input_size": None,
                                            "processed_size": None,
                                        },
                                        "runs": [
                                            {
                                                "id": "run-1",
                                                "executed_at": "2026-04-01T11:00:00Z",
                                                "duration": 42,
                                                "operators": [
                                                    {
                                                        "type": "ingest_source",
                                                        "node_id": "node_ingest",
                                                        "name": "Ingest",
                                                        "sources": [
                                                            {
                                                                "input": "s3",
                                                                "name": "support-bucket",
                                                                "paths": ["articles/"],
                                                            }
                                                        ],
                                                        "embeddings": [],
                                                        "chunk_details": None,
                                                        "derivative_store": None,
                                                    }
                                                ],
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                }
            ]
        }
    )

    @classmethod
    def from_card_dict(cls, *, data: dict[str, Any]) -> "DataCardResponse":
        """Build the response from the dictionary form of a domain card."""
        return cls.model_validate(data)


# ============================================================================
# REQUEST DTOs
# ============================================================================


def _drop_default(schema: dict[str, Any]) -> None:
    """Remove ``default`` from a field schema, so a field that rejects null does not advertise ``default: null``."""
    schema.pop("default", None)


class DataCardCuratorRequest(BaseModel):
    """Curator of the document set, as sent by a client."""

    id: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DATA_CARD_CURATOR_FIELD_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="Identifier of the curator",
        examples=["jane.doe"],
    )
    type: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DATA_CARD_CURATOR_FIELD_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="Kind of curator",
        examples=["user"],
    )

    model_config = ConfigDict(extra="forbid")


class DataCardUpdateRequest(BaseModel):
    """Request DTO for PATCH /document-sets/{id}/data-card.

    Only the keys the client sends are applied: an omitted field is left unchanged, and an explicit null clears
    ``purpose``, ``summary``, ``curator``, ``language`` or ``collection_criteria``. ``propagate_source_acls``
    accepts true or false only; null is rejected. ``flows`` and any unknown field are rejected.

    Example:
        >>> DataCardUpdateRequest(purpose="Support knowledge base").model_dump(exclude_unset=True)
        {'purpose': 'Support knowledge base'}
    """

    purpose: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DESCRIPTION_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="Why the document set exists. Omit to leave unchanged, null to clear.",
        examples=["Support knowledge base"],
    )
    summary: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DESCRIPTION_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="What the document set contains. Omit to leave unchanged, null to clear.",
        examples=["Published support articles and runbooks."],
    )
    curator: DataCardCuratorRequest | None = Field(
        default=None, description="Who curates the document set. Omit to leave unchanged, null to clear."
    )
    language: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DATA_CARD_LANGUAGE_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="Language of the documents. Omit to leave unchanged, null to clear.",
        examples=["en"],
    )
    collection_criteria: str | None = Field(
        default=None,
        min_length=DESCRIPTION_MIN_LENGTH,
        max_length=DESCRIPTION_MAX_LENGTH,
        pattern=DESCRIPTION_PATTERN,
        description="How documents were selected. Omit to leave unchanged, null to clear.",
        examples=["Published articles only"],
    )
    # StrictBool makes an explicit null or a non-boolean a validation error. An omitted key never reaches the
    # service, because the route sends model_dump(exclude_unset=True), so the schema must not advertise a default.
    propagate_source_acls: StrictBool = Field(
        default=None,  # type: ignore[assignment]
        description=(
            "True always accepted. False accepted only while the stored value is null or false (409 otherwise). "
            "Null is rejected."
        ),
        examples=[True],
        json_schema_extra=_drop_default,
    )

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"purpose": "Support knowledge base", "curator": {"id": "jane.doe"}}]},
    )
