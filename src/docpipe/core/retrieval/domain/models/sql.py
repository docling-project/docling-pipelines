# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""What a query on the table of a document set reads, returns and fails with."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from docpipe.core.retrieval.domain.models.query import NoteCode, SqlResultItem

_SKIPPED_NOTES = {NoteCode.SQL_UNSUPPORTED_BACKEND, NoteCode.SQL_TARGET_INVALID}


class SqlErrorCategory(StrEnum):
    """Why a query failed; safe to log and to send to the model."""

    SYNTAX_ERROR = "syntax_error"
    MISSING_COLUMN = "missing_column"
    TYPE_MISMATCH = "type_mismatch"
    REJECTED = "rejected"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    LOCK_TIMEOUT = "lock_timeout"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"

    @property
    def repairable(self) -> bool:
        """Whether the model may correct the statement."""
        return self in (self.SYNTAX_ERROR, self.MISSING_COLUMN, self.TYPE_MISMATCH)


@dataclass(frozen=True, kw_only=True)
class SqlTableTarget:
    """The table of one document set. The database path is left out: the engine opens only the configured file."""

    document_set_id: str
    document_set_name: str
    table_name: str


@dataclass(frozen=True, kw_only=True)
class SqlColumn:
    """A column of the table, as the model sees it."""

    name: str
    type: str
    description: str | None = None


@dataclass(frozen=True, kw_only=True)
class SqlTable:
    """The table of one document set with the columns that a statement can read."""

    target: SqlTableTarget
    columns: list[SqlColumn]


@dataclass(frozen=True, kw_only=True)
class ValidatedSql:
    """A statement that the validator wrote from the tree it checked, never the text of the model.

    ``tables`` are the names of the tables it reads, in lower case.
    """

    text: str
    tables: frozenset[str]


@dataclass(frozen=True, kw_only=True)
class SqlRows:
    """JSON-safe rows; ``truncated`` tells whether the query had more of them."""

    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


@dataclass(frozen=True, kw_only=True)
class SqlOutcome:
    """The rows for one document set, and a note when some or all of them are missing."""

    result: SqlResultItem | None = None
    note: NoteCode | None = None

    @property
    def attempted(self) -> bool:
        """Whether the document set has a table to query."""
        return self.note not in _SKIPPED_NOTES

    @property
    def found_nothing(self) -> bool:
        """Whether the query ran and no document matched. A total over no rows is one row of NULL, and a count is 0."""
        if self.result is None:
            return False
        rows = self.result.rows
        return not rows or (
            len(rows) == 1 and all(cell is None or (type(cell) is int and cell == 0) for cell in rows[0])
        )

    @property
    def failed(self) -> bool:
        """Whether rows are missing that the table could have given."""
        return self.attempted and self.result is None and self.note is not NoteCode.SQL_NOT_APPLICABLE
