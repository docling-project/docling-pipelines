# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Request and response bodies of the retrieval routes."""

from typing import Literal, Self

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

from docpipe.api.dto.field_definitions import UUID_PATTERN
from docpipe.core.retrieval.domain.models.query import MAX_LIMIT, MAX_QUERY_LENGTH, NoteCode, QueryStatus


class RetrievalSearchConfig(BaseModel):
    """Search options."""

    limit: int | None = Field(
        default=None,
        ge=1,
        le=MAX_LIMIT,
        description="Maximum number of hits per store; the configured default applies when omitted",
    )


class RetrievalSearchRequest(BaseModel):
    """A question for one document library or one document set.

    Unknown fields are ignored. Existing ``retrieval-v2`` clients send some that have no meaning here, such as
    ``container_id`` and ``evaluate``.
    """

    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH, description="Question to answer")
    document_library_id: str | None = Field(default=None, pattern=UUID_PATTERN, description="Library to search")
    document_set_id: str | None = Field(default=None, pattern=UUID_PATTERN, description="Document set to search")
    asset_id: str | None = Field(
        default=None, pattern=UUID_PATTERN, description="Library or document set to search, as named by asset_type"
    )
    asset_type: Literal["document_library", "document_set"] | None = Field(
        default=None, description="What asset_id refers to"
    )
    search_config: RetrievalSearchConfig | None = Field(
        default=None, validation_alias=AliasChoices("search_config", "searchConfig"), description="Search options"
    )
    disable_cache: bool = Field(default=False, description="Search again even if the answer is cached")

    @field_validator("query")
    @classmethod
    def _reject_blank_query(cls, query: str) -> str:
        if not query.strip():
            raise ValueError("query must not be blank")
        return query

    @model_validator(mode="after")
    def _require_one_target(self) -> Self:
        targets = [self.document_library_id, self.document_set_id, self.asset_id]
        if targets.count(None) != 2:
            raise ValueError("Exactly one of document_library_id, document_set_id and asset_id is required")
        if self.asset_id and self.asset_type is None:
            raise ValueError("asset_type is required with asset_id")
        return self


class RetrievalHitResponse(BaseModel):
    """One chunk that matched the question."""

    document_id: str | None = Field(description="Document the chunk belongs to")
    text: str | None = Field(description="Text of the chunk")
    score: float = Field(description="Similarity score; only comparable within one result")


class RetrievalResultMetadata(BaseModel):
    """Where the hits came from."""

    document_set_id: str = Field(description="Document set that was searched")


class RetrievalResultResponse(BaseModel):
    """The hits of one store, best first."""

    source: str = Field(description="Kind of store that was searched", examples=["vector"])
    data: list[RetrievalHitResponse] = Field(description="Matching chunks")
    metadata: RetrievalResultMetadata


class RetrievalAdditionalInfo(BaseModel):
    """What the search left out."""

    notes: list[NoteCode] = Field(description="Codes for what was skipped or cut short")


class RetrievalSearchResponse(BaseModel):
    """Result of a finished search."""

    request_id: str = Field(description="Identifier of this search")
    status: QueryStatus = Field(description="partial when some stores were left out, error when all of them failed")
    execution_time: int = Field(ge=0, description="Duration in milliseconds")
    generated_text: str | None = Field(description="Written answer, null when none was produced")
    results: list[RetrievalResultResponse] = Field(description="Hits per store")
    additional_info: RetrievalAdditionalInfo


class RetrievalPendingResponse(BaseModel):
    """A search that is still running."""

    query_id: str = Field(description="Identifier to poll with")
    status: Literal["pending"] = "pending"


class RetrievalProbeResponse(BaseModel):
    """State of the service."""

    status: Literal["ok", "unavailable"]
