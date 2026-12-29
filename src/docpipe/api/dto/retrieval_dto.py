# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Request and response bodies of the retrieval routes."""

from typing import Annotated, Any, Literal, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from docpipe.api.dto.field_definitions import UUID_PATTERN
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentStepStatus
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
    document_name: str | None = Field(description="Name of that document, when the store holds it")
    text: str | None = Field(description="Text of the chunk")
    score: float = Field(description="Similarity score; only comparable within one result")


class RetrievalResultMetadata(BaseModel):
    """Where the hits came from."""

    document_set_id: str = Field(description="Document set that was searched")


class RetrievalResultResponse(BaseModel):
    """The hits of one store, best first."""

    source: Literal["vector"] = Field(default="vector", description="A vector store was searched")
    data: list[RetrievalHitResponse] = Field(description="Matching chunks")
    metadata: RetrievalResultMetadata


class RetrievalSqlDataResponse(BaseModel):
    """Rows of a query."""

    columns: list[str] = Field(description="Names of the selected columns")
    rows: list[list[Any]] = Field(description="Values in the order of the columns; long ones are shortened")


class RetrievalSqlResultMetadata(BaseModel):
    """Where the rows came from."""

    document_set_ids: list[str] = Field(description="Document sets whose tables were queried")
    statement: str = Field(description="SQL statement that was run")


class RetrievalSqlResultResponse(BaseModel):
    """The rows a generated query returned from the table of a document set."""

    source: Literal["sql"] = Field(default="sql", description="The table of a document set was queried")
    data: RetrievalSqlDataResponse
    metadata: RetrievalSqlResultMetadata


_AnyResult = Annotated[RetrievalResultResponse | RetrievalSqlResultResponse, Field(discriminator="source")]


class RetrievalAdditionalInfo(BaseModel):
    """What the search left out."""

    notes: list[NoteCode] = Field(description="Codes for what was skipped or cut short")


class RetrievalSearchResponse(BaseModel):
    """Result of a finished search."""

    request_id: str = Field(description="Identifier of this search")
    status: QueryStatus = Field(description="partial when some stores were left out, error when all of them failed")
    execution_time: int = Field(ge=0, description="Duration in milliseconds")
    generated_text: str | None = Field(description="Written answer, null when none was produced")
    results: list[_AnyResult] = Field(description="Rows per queried table, then hits per vector store")
    additional_info: RetrievalAdditionalInfo


class RetrievalPendingResponse(BaseModel):
    """A search that is still running."""

    query_id: str = Field(description="Identifier to poll with")
    status: Literal["pending"] = "pending"


class RetrievalAgentStep(BaseModel):
    """One step of the agent."""

    model_config = ConfigDict(from_attributes=True)

    action: AgentAction = Field(description="What the step does")
    reason: str | None = Field(
        description="Why the agent does it, in the words of the model. Show it as plain text. null when it gave none"
    )
    status: AgentStepStatus = Field(description="State of the step")
    result_count: int | None = Field(description="Passages or rows that were found")
    document_count: int | None = Field(description="Documents that the passages come from")
    duration_ms: int | None = Field(description="Duration in milliseconds, null while the step is running")


class RetrievalAgentStepResults(BaseModel):
    """What one step of the agent found."""

    results: list[_AnyResult] = Field(
        description="Rows, or passages with the best first. Empty while the step is running, and when it failed"
    )


class RetrievalAgentBudget(BaseModel):
    """What the agent used of its limits."""

    llm_calls: int = Field(description="Model calls, without the one that writes the answer of a stopped run")
    max_llm_calls: int = Field(description="Limit on all model calls")
    tool_calls: int = Field(description="Tool calls")
    max_tool_calls: int = Field(description="Limit on tool calls")


class RetrievalCitedDocument(BaseModel):
    """A document that the answer cites as [doc:<document_id>]."""

    document_id: str = Field(description="Identifier in the citation. Not known to readers")
    document_name: str | None = Field(description="Name to show instead of the citation, null when there is none")


class RetrievalAgentInfo(RetrievalAdditionalInfo):
    """What the agent left out and what it did."""

    agent_trace: list[RetrievalAgentStep] = Field(description="Steps in the order they were started")
    agent_budget: RetrievalAgentBudget | None = Field(description="null when there was nothing to search")
    cited_documents: list[RetrievalCitedDocument] = Field(description="In the order in which the answer cites them")


class RetrievalAgentResponse(RetrievalSearchResponse):
    """Result of a finished run of the agent."""

    additional_info: RetrievalAgentInfo


class RetrievalAgentPendingResponse(RetrievalPendingResponse):
    """A run of the agent that is still going on."""

    agent_trace: list[RetrievalAgentStep] = Field(
        description="Steps so far; the model is thinking when none is running"
    )


class RetrievalProbeResponse(BaseModel):
    """State of the service."""

    status: Literal["ok", "unavailable"]
