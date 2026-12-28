# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Errors raised by retrieval."""

from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


class RetrievalException(DocpipeException):
    """Base class for retrieval errors."""


class RetrievalDisabledException(RetrievalException):
    """Retrieval is switched off, or its configuration is invalid."""

    def __init__(self) -> None:
        super().__init__("Retrieval is disabled", status_code=503, error_code=ErrorCode.RETRIEVAL_DISABLED)


class AgentDisabledException(RetrievalException):
    """The agent is switched off, or the configured model provider cannot call tools."""

    def __init__(self) -> None:
        super().__init__(
            "The retrieval agent is disabled", status_code=503, error_code=ErrorCode.RETRIEVAL_AGENT_DISABLED
        )


class QueueFullException(RetrievalException):
    """Too many asynchronous searches are pending."""

    def __init__(self) -> None:
        super().__init__(
            "Too many pending searches, try again later", status_code=503, error_code=ErrorCode.RETRIEVAL_QUEUE_FULL
        )


class QueryNotFoundException(RetrievalException):
    """The search is unknown or expired, or another user submitted it; the caller cannot tell which."""

    def __init__(self) -> None:
        super().__init__("Search not found", status_code=404, error_code=ErrorCode.QUERY_NOT_FOUND)


class SearchFailedException(RetrievalException):
    """An asynchronous search failed. The cause is left out, because it can hold a host or a credential."""

    def __init__(self) -> None:
        super().__init__("The search failed", status_code=500)


class SqlQueryError(RetrievalException):
    """A query failed. Of the engine's exception it keeps the class name only: the text can quote a path or a cell."""

    def __init__(self, *, category: SqlErrorCategory, error_type: str | None = None) -> None:
        super().__init__(f"SQL query failed: {category}")
        self.category = category
        self.error_type = error_type
