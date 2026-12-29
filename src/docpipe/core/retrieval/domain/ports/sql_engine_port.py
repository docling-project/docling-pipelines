# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for querying the tables of document sets."""

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import (
    SqlColumn,
    SqlErrorCategory,
    SqlRows,
    SqlTableTarget,
    ValidatedSql,
)


class CancelHandle:
    """Lets the waiting task stop a statement that runs in a worker thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._interrupt: Callable[[], None] | None = None
        self._cancelled = False

    def cancel(self) -> None:
        """Interrupt the statement, or keep it from starting. Safe to call again."""
        with self._lock:
            self._cancelled = True
            if self._interrupt is not None:
                self._interrupt()

    @contextmanager
    def interruptible(self, *, interrupt: Callable[[], None]) -> Iterator[None]:
        """Run a block that ``interrupt`` can stop; the worker calls this.

        Raises:
            SqlQueryError: If the statement was cancelled before it started.
        """
        with self._lock:
            if self._cancelled:
                raise SqlQueryError(category=SqlErrorCategory.CANCELLED)
            self._interrupt = interrupt
        try:
            yield
        finally:
            with self._lock:
                self._interrupt = None


class SQLEnginePort(ABC):
    """Reads tables. It holds the file lock only during a call, so never while a model writes SQL.

    Both methods raise ``SqlQueryError``, which carries a category and no engine message.
    """

    @abstractmethod
    async def describe(self, *, target: SqlTableTarget) -> list[SqlColumn]:
        """Return the columns that a statement can read, or an empty list when the table does not exist."""

    @abstractmethod
    async def execute(self, *, sql: ValidatedSql) -> SqlRows:
        """Run a validated statement and return a bounded number of rows.

        It reads only the columns that ``describe`` returns for each table.
        """
