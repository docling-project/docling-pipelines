# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""A retrieval question and its answer."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from docpipe.core.retrieval.domain.models.agent import AgentBudget, AgentStep, CitedDocument

MAX_QUERY_LENGTH = 2048
MAX_LIMIT = 100


class NoteCode(StrEnum):
    """Why part of a search was skipped or cut short; never names a store, host, or model."""

    NO_VECTOR_STORE = "no_vector_store"
    NO_EMBEDDING_MODEL = "no_embedding_model"
    EMBEDDING_TYPE_UNSUPPORTED = "embedding_type_unsupported"
    EMBEDDING_MODEL_NOT_ALLOWED = "embedding_model_not_allowed"
    EMBEDDING_CONFLICT = "embedding_conflict"
    PROVIDER_UNSUPPORTED = "provider_unsupported"
    CONNECTION_NOT_CONFIGURED = "connection_not_configured"
    ACL_PROTECTED_STORE_SKIPPED = "acl_protected_store_skipped"
    STORE_FAILED = "store_failed"
    DOCUMENT_SET_LIMIT = "document_set_limit"
    NO_STORES_ATTEMPTED = "no_stores_attempted"
    NO_STORES_FOUND = "no_stores_found"
    SQL_DISABLED = "sql_disabled"
    SQL_UNSUPPORTED_BACKEND = "sql_unsupported_backend"
    SQL_TARGET_INVALID = "sql_target_invalid"
    SQL_NOT_APPLICABLE = "sql_not_applicable"
    SQL_REJECTED = "sql_rejected"
    SQL_TIMEOUT = "sql_timeout"
    SQL_UNAVAILABLE = "sql_unavailable"
    SQL_FAILED = "sql_failed"
    SQL_ROWS_TRUNCATED = "sql_rows_truncated"
    AGENT_STOPPED_EARLY = "agent_stopped_early"
    AGENT_CITATION_REMOVED = "agent_citation_removed"
    AGENT_NO_QUESTION = "agent_no_question"


class QueryStatus(StrEnum):
    """Outcome of a search."""

    SUCCESS = "success"
    PARTIAL = "partial"
    ERROR = "error"


@dataclass(frozen=True, kw_only=True)
class QueryRequest:
    """A question for one document library or one document set."""

    query: str = field(repr=False)
    document_library_id: str | None = None
    document_set_id: str | None = None
    limit: int | None = None
    disable_cache: bool = False

    def __post_init__(self) -> None:
        if not self.query.strip() or len(self.query) > MAX_QUERY_LENGTH:
            raise ValueError(f"query must be non-blank and at most {MAX_QUERY_LENGTH} characters")
        if bool(self.document_library_id) == bool(self.document_set_id):
            raise ValueError("Exactly one of document_library_id and document_set_id is required")
        if self.limit is not None and not 1 <= self.limit <= MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")


@dataclass(frozen=True, kw_only=True)
class Hit:
    """One chunk found in a vector store."""

    document_id: str | None
    text: str | None
    score: float
    document_name: str | None = None

    def __post_init__(self) -> None:
        """Reject a stored value of another type, such as a list, so only the store that holds it fails."""
        if not all(isinstance(value, str | None) for value in (self.document_id, self.document_name, self.text)):
            raise TypeError("A hit's document ID, document name and text must be strings")


@dataclass(frozen=True, kw_only=True)
class ResultItem:
    """The hits of one store, best first.

    ``correlatable`` tells whether the hits carry the ``id`` that the document set's table uses.
    """

    document_set_id: str
    data: list[Hit]
    correlatable: bool = False


@dataclass(frozen=True, kw_only=True)
class SqlResultItem:
    """The rows a generated query returned from the tables of document sets, and whether it had more of them."""

    document_set_ids: list[str]
    statement: str
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False


@dataclass(frozen=True, kw_only=True)
class AdditionalInfo:
    """Notes about what the search left out, and what the agent did if it ran."""

    notes: list[NoteCode] = field(default_factory=list)
    agent_steps: list[AgentStep] = field(default_factory=list)
    agent_budget: AgentBudget | None = None
    cited_documents: list[CitedDocument] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class QueryResponse:
    """Results of a search, with an answer when one was written."""

    request_id: str
    status: QueryStatus
    execution_time_ms: int
    generated_text: str | None = None
    results: list[ResultItem | SqlResultItem] = field(default_factory=list)
    additional_info: AdditionalInfo = field(default_factory=AdditionalInfo)
