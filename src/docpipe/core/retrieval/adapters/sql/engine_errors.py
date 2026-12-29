# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Turns DuckDB errors into categories, so that their text never leaves the engine."""

import logging

import duckdb

from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory
from docpipe.utils.duckdb import DuckDBLockTimeoutError
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_CATEGORIES: dict[type[Exception], SqlErrorCategory] = {
    duckdb.ParserException: SqlErrorCategory.SYNTAX_ERROR,
    duckdb.ConversionException: SqlErrorCategory.TYPE_MISMATCH,
    duckdb.IOException: SqlErrorCategory.UNAVAILABLE,
    duckdb.InterruptException: SqlErrorCategory.CANCELLED,
    DuckDBLockTimeoutError: SqlErrorCategory.LOCK_TIMEOUT,
}


def classify(*, error: Exception) -> SqlErrorCategory:
    """Return the category of an error raised while a query was prepared or run."""
    if isinstance(error, SqlQueryError):
        return error.category
    if isinstance(error, duckdb.BinderException):
        return _binder_category(message=str(error))
    return _CATEGORIES.get(type(error), SqlErrorCategory.FAILED)


def log_failure(*, error: SqlQueryError, level: int = logging.WARNING) -> None:
    """Write the one record of a failed query."""
    logger.log(level, "A document set query failed: %s (%s)", error.category, error.error_type)


def _binder_category(*, message: str) -> SqlErrorCategory:
    """Tell apart the errors that DuckDB raises as one class; the message is read here and then dropped."""
    # The second text is for a column that is written with its table, as in "invoices.total".
    if message.startswith("Binder Error: Referenced ") or "does not have a column named" in message:
        return SqlErrorCategory.MISSING_COLUMN
    if "explicit type cast" in message:
        return SqlErrorCategory.TYPE_MISMATCH
    return SqlErrorCategory.SYNTAX_ERROR
