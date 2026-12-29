# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Runs validated queries on a locked-down DuckDB connection."""

import asyncio
import logging
import math
import re
from collections.abc import Callable
from datetime import date, datetime, time
from functools import partial
from typing import Any

import duckdb

from docpipe.core.retrieval.adapters.sql.engine_errors import classify, log_failure
from docpipe.core.retrieval.domain.document_table import visible_columns
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import (
    SqlColumn,
    SqlErrorCategory,
    SqlRows,
    SqlTableTarget,
    ValidatedSql,
)
from docpipe.core.retrieval.domain.ports.sql_engine_port import CancelHandle, SQLEnginePort
from docpipe.core.retrieval.factories.config import SqlConfig
from docpipe.utils.duckdb import DuckDBConnectionManager

_CHUNK_ROWS = 100
_MAX_TEXT_LENGTH = 10_000
_MAX_ELEMENTS = 50
_INTERRUPT_INTERVAL_SECONDS = 0.1

_NESTED_TYPE = re.compile(r"JSON$|STRUCT|MAP|UNION|.*\]$")


class DuckDBSqlEngine(SQLEnginePort):
    """Opens only the database file it was created with."""

    def __init__(self, *, database_path: str, config: SqlConfig) -> None:
        self._database_path = database_path
        self._config = config

    @staticmethod
    def _quote(name: str) -> str:
        """Quote an identifier. The name of an extracted field can hold any character."""
        return '"' + name.replace('"', '""') + '"'

    @staticmethod
    def _columns(*, connection: duckdb.DuckDBPyConnection, table_name: str) -> dict[str, SqlColumn]:
        """Map each stored column that a statement can use to what it is shown as.

        The validator allows no function that reads nested data, such as chunks and embeddings.
        """
        try:
            described = connection.execute(f"DESCRIBE {DuckDBSqlEngine._quote(table_name)}").fetchall()
        except duckdb.CatalogException:
            return {}
        stored = [SqlColumn(name=name, type=type_) for name, type_, *_ in described if not _NESTED_TYPE.match(type_)]
        return visible_columns(stored=stored)

    @staticmethod
    def _describe(*, connection: duckdb.DuckDBPyConnection, table_name: str) -> list[SqlColumn]:
        """List the columns as a statement sees them."""
        return list(DuckDBSqlEngine._columns(connection=connection, table_name=table_name).values())

    @staticmethod
    def _cover_table(*, connection: duckdb.DuckDBPyConnection, table_name: str) -> None:
        """Put a temporary view with the visible columns in front of the table.

        DuckDB finds temporary objects first, and the validator accepts no name with a schema, so a statement cannot
        reach the table behind the view, not even with ``SELECT *``.
        """
        columns = DuckDBSqlEngine._columns(connection=connection, table_name=table_name)
        if not columns:
            # Without the view, a statement would read the table itself.
            raise SqlQueryError(category=SqlErrorCategory.UNAVAILABLE)
        quote = DuckDBSqlEngine._quote
        shown = ", ".join(f"{quote(stored)} AS {quote(column.name)}" for stored, column in columns.items())
        [(database,)] = connection.execute("SELECT current_database()").fetchall()
        table = f"{quote(database)}.main.{quote(table_name)}"
        # Every name in it is quoted by DuckDB's own rules.
        connection.execute(f"CREATE TEMP VIEW {quote(table_name)} AS SELECT {shown} FROM {table}")  # nosec B608

    @staticmethod
    def _json_safe(value: Any) -> Any:
        """Convert a cell to a bounded JSON value."""
        match value:
            case None | bool() | int():
                return value
            case float():
                # JSON has no NaN and no infinity. A sum such as 415772.07999999996 is rounded, or a model cuts it to .07.
                return float(f"{value:.15g}") if math.isfinite(value) else str(value)
            case datetime() | date() | time():
                return value.isoformat()
            case bytes() | bytearray() | memoryview():
                return f"<{len(value)} bytes>"
            case list() | tuple():
                return [DuckDBSqlEngine._json_safe(item) for item in value[:_MAX_ELEMENTS]]
            case dict():
                items = list(value.items())[:_MAX_ELEMENTS]
                return {str(key): DuckDBSqlEngine._json_safe(item) for key, item in items}
        # Decimals too: a float would round them.
        text = str(value)
        return text if len(text) <= _MAX_TEXT_LENGTH else f"{text[:_MAX_TEXT_LENGTH]}... [truncated]"

    async def describe(self, *, target: SqlTableTarget) -> list[SqlColumn]:
        """Return the columns that a statement can read, or an empty list when the table does not exist."""
        return await self._run(query=partial(self._describe, table_name=target.table_name))

    async def execute(self, *, target: SqlTableTarget, sql: ValidatedSql) -> SqlRows:
        """Run a validated statement and return at most ``max_rows`` rows."""
        return await self._run(query=partial(self._fetch, table_name=target.table_name, sql=sql))

    async def _run[T](self, *, query: Callable[..., T]) -> T:
        """Run a query in a thread and stop it at the deadline, or when the caller is cancelled."""
        handle = CancelHandle()
        worker = asyncio.create_task(asyncio.to_thread(self._work, query=query, handle=handle))
        try:
            await asyncio.wait({worker}, timeout=self._config.timeout_seconds)
        except asyncio.CancelledError:
            await self._stop(worker=worker, handle=handle, category=SqlErrorCategory.CANCELLED)
            raise
        if not worker.done():
            raise await self._stop(worker=worker, handle=handle, category=SqlErrorCategory.TIMEOUT)

        outcome = worker.result()
        if isinstance(outcome, SqlQueryError):
            log_failure(error=outcome)
            raise outcome
        return outcome

    async def _stop(
        self, *, worker: asyncio.Task[Any], handle: CancelHandle, category: SqlErrorCategory
    ) -> SqlQueryError:
        """Interrupt the query and wait for the thread, because the file stays locked until it ends."""
        loop = asyncio.get_running_loop()
        give_up_at = loop.time() + self._config.interrupt_grace_seconds
        while not worker.done() and (left := give_up_at - loop.time()) > 0:
            # DuckDB forgets an interrupt that arrives between two statements, so one is not enough.
            handle.cancel()
            await asyncio.wait({worker}, timeout=min(left, _INTERRUPT_INTERVAL_SECONDS))

        error = SqlQueryError(category=category, error_type=TimeoutError.__name__)
        log_failure(error=error, level=logging.WARNING if worker.done() else logging.ERROR)
        return error

    def _work[T](self, *, query: Callable[..., T], handle: CancelHandle) -> T | SqlQueryError:
        """Open, harden and query in the current thread.

        A failure is returned, not raised: asyncio logs the traceback of an exception that nobody waits for any more.
        """
        hardened = False
        try:
            with (
                DuckDBConnectionManager().get_connection(
                    self._database_path,
                    read_only=True,
                    lock_timeout_seconds=self._config.lock_timeout_seconds,
                    quiet=True,
                ) as connection,
                handle.interruptible(interrupt=connection.interrupt),
            ):
                self._harden(connection=connection)
                hardened = True
                return query(connection=connection)
        except Exception as error:
            category = classify(error=error)
            # Until the statement runs, any other error means that the file or a setting is the problem.
            if not hardened and category is not SqlErrorCategory.LOCK_TIMEOUT:
                category = SqlErrorCategory.UNAVAILABLE
            return SqlQueryError(category=category, error_type=type(error).__name__)

    def _harden(self, *, connection: duckdb.DuckDBPyConnection) -> None:
        """Take away everything a SELECT does not need. The order matters.

        DuckDB refuses a new temp directory once external access is off, and every setting once they are locked.
        """
        for setting in (
            # Without this, a query over max_memory would write cell values to a file next to the database.
            "temp_directory = ''",
            "enable_external_access = false",
            "autoinstall_known_extensions = false",
            "autoload_known_extensions = false",
            f"max_memory = '{self._config.max_memory}'",
            f"threads = {self._config.threads}",
            "lock_configuration = true",
        ):
            connection.execute(f"SET {setting}")

    def _fetch(self, *, connection: duckdb.DuckDBPyConnection, table_name: str, sql: ValidatedSql) -> SqlRows:
        """Read in chunks and shorten each one, so that large cells do not pile up in memory."""
        self._cover_table(connection=connection, table_name=table_name)
        max_rows = self._config.max_rows
        result = connection.execute(sql.text)
        columns = [column[0] for column in result.description or []]
        rows: list[list[Any]] = []
        # One row more than allowed tells whether the result was cut.
        while len(rows) <= max_rows:
            chunk = result.fetchmany(min(_CHUNK_ROWS, max_rows + 1 - len(rows)))
            if not chunk:
                break
            rows.extend([self._json_safe(value) for value in row] for row in chunk)
        return SqlRows(columns=columns, rows=rows[:max_rows], truncated=len(rows) > max_rows)
