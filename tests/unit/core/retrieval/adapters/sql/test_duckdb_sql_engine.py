# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for running queries, on real DuckDB files."""

import asyncio
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import duckdb
import pytest

from docpipe.core.retrieval.adapters.sql.duckdb_sql_engine import DuckDBSqlEngine
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import (
    SqlColumn,
    SqlErrorCategory,
    SqlRows,
    SqlTableTarget,
    ValidatedSql,
)
from docpipe.core.retrieval.factories.config import SqlConfig
from docpipe.utils.duckdb import DuckDBConnectionManager, connection_manager

# Joins the table with itself until it takes minutes; the text comparison keeps DuckDB from skipping the work.
_ENDLESS = "SELECT count(*) FROM t a, t b, t c, t d WHERE a.vendor || b.vendor || c.vendor || d.vendor = 'x'"
_ENDLESS_SQL = ValidatedSql(text=_ENDLESS, tables=frozenset())

_TARGET = SqlTableTarget(document_set_id="set", document_set_name="Set", table_name="t")
_SELECT_ONE = ValidatedSql(text="SELECT 1", tables=frozenset())


@pytest.fixture
def database(tmp_path: Path) -> Path:
    # The first use logs a line of its own, which the tests that read the log do not expect.
    DuckDBConnectionManager()
    path = tmp_path / "sets.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute("CREATE TABLE t AS SELECT i AS id, 'Acme ' || i AS vendor FROM range(1000) AS r(i)")
    return path


def _engine(database: Path, **settings: Any) -> DuckDBSqlEngine:
    return DuckDBSqlEngine(database_path=str(database), config=SqlConfig.model_validate(settings))


def _execute(database: Path, sql: str, **settings: Any) -> SqlRows:
    return asyncio.run(_engine(database, **settings).execute(sql=ValidatedSql(text=sql, tables=frozenset({"t"}))))


def _failure(run: Callable[[], object]) -> SqlQueryError:
    with pytest.raises(SqlQueryError) as error:
        run()
    # The engine's own exception would bring its message along.
    assert error.value.__context__ is None
    assert error.value.__cause__ is None
    return error.value


def _is_locked(database: Path) -> bool:
    lock = DuckDBConnectionManager()._get_file_lock(str(database))
    if not lock.acquire(blocking=False):
        return True
    lock.release()
    return False


class TestDescribe:
    @staticmethod
    def _describe(database: Path, table_name: str) -> list[SqlColumn]:
        target = SqlTableTarget(document_set_id="set", document_set_name="Set", table_name=table_name)
        return asyncio.run(_engine(database).describe(target=target))

    def test_returns_names_and_types(self, database: Path) -> None:
        assert self._describe(database, "t") == [
            SqlColumn(name="id", type="BIGINT", description="Identifies the document. Not known to readers."),
            SqlColumn(name="vendor", type="VARCHAR"),
        ]
        assert not _is_locked(database)

    def test_leaves_out_nested_columns(self, database: Path) -> None:
        with duckdb.connect(str(database)) as connection:
            connection.execute(
                "CREATE TABLE nested (vendor VARCHAR, chunks JSON, vector DOUBLE[], fixed FLOAT[3], "
                "page STRUCT(number INTEGER), tags MAP(VARCHAR, VARCHAR), price DECIMAL(18, 2))"
            )

        assert [column.name for column in self._describe(database, "nested")] == ["vendor", "price"]

    def test_missing_table_has_no_columns(self, database: Path) -> None:
        assert self._describe(database, "gone") == []


class TestInternalColumns:
    @pytest.fixture
    def table(self, database: Path) -> SqlTableTarget:
        with duckdb.connect(str(database)) as connection:
            connection.execute("CREATE TABLE documents (id VARCHAR, name VARCHAR, path VARCHAR, vector DOUBLE[])")
            connection.execute('ALTER TABLE documents ADD COLUMN "entity_total ""net""" VARCHAR')
            connection.execute("INSERT INTO documents VALUES ('1', 'a.pdf', '/srv/a.pdf', [0.5], '5')")
        return SqlTableTarget(document_set_id="set", document_set_name="Set", table_name="documents")

    @staticmethod
    def _run(database: Path, table: SqlTableTarget, sql: str) -> SqlRows:
        return asyncio.run(_engine(database).execute(sql=ValidatedSql(text=sql, tables=frozenset({table.table_name}))))

    @pytest.mark.parametrize("name", ["documents", '"DOCUMENTS"'])
    def test_star_returns_the_described_columns(self, database: Path, table: SqlTableTarget, name: str) -> None:
        described = asyncio.run(_engine(database).describe(target=table))

        result = self._run(database, table, f"SELECT * FROM {name}")

        assert result.columns == [column.name for column in described] == ["id", "document_name", 'entity_total "net"']
        assert result.rows == [["1", "a.pdf", "5"]]

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT path FROM documents",
            "SELECT documents.path FROM documents",
            "WITH documents AS (SELECT * FROM documents) SELECT path FROM documents",
            "SELECT (SELECT max(path) FROM documents) FROM documents",
        ],
    )
    def test_hidden_column_cannot_be_read(self, database: Path, table: SqlTableTarget, sql: str) -> None:
        assert _failure(lambda: self._run(database, table, sql)).category is SqlErrorCategory.MISSING_COLUMN

    def test_joined_tables_are_all_covered(self, database: Path, table: SqlTableTarget) -> None:
        with duckdb.connect(str(database)) as connection:
            connection.execute(
                "CREATE TABLE contracts AS SELECT '1' AS id, '/srv/c.pdf' AS path, 'EUR' AS entity_currency"
            )
        tables = frozenset({"documents", "contracts"})

        def run(sql: str) -> SqlRows:
            return asyncio.run(_engine(database).execute(sql=ValidatedSql(text=sql, tables=tables)))

        assert run("SELECT d.document_name, c.* FROM documents d JOIN Contracts c USING (id)").columns == [
            "document_name",
            "id",
            "entity_currency",
        ]
        failure = _failure(lambda: run("SELECT c.path FROM documents d JOIN contracts c USING (id)"))
        assert failure.category is SqlErrorCategory.MISSING_COLUMN

    def test_table_without_visible_columns_is_not_read(self, database: Path) -> None:
        with duckdb.connect(str(database)) as connection:
            connection.execute("CREATE TABLE secrets AS SELECT '/srv/a.pdf' AS path")
        table = SqlTableTarget(document_set_id="set", document_set_name="Set", table_name="secrets")

        failure = _failure(lambda: self._run(database, table, "SELECT * FROM secrets"))

        assert failure.category is SqlErrorCategory.UNAVAILABLE

    def test_nothing_is_written_to_the_file(self, database: Path, table: SqlTableTarget) -> None:
        self._run(database, table, "SELECT id FROM documents")

        with duckdb.connect(str(database), read_only=True) as connection:
            assert connection.execute("SELECT count(*) FROM duckdb_views() WHERE NOT internal").fetchall() == [(0,)]


class TestHardening:
    """The statements here never pass the validator; the connection must stop them by itself."""

    def test_settings_are_in_place_when_the_statement_runs(self, database: Path) -> None:
        names = [
            "temp_directory",
            "enable_external_access",
            "autoinstall_known_extensions",
            "autoload_known_extensions",
            "threads",
            "lock_configuration",
        ]
        settings = ", ".join(f"current_setting('{name}')" for name in names)

        assert _execute(database, f"SELECT {settings}", threads=1).rows == [["", False, False, False, 1, True]]

    @pytest.mark.parametrize("function", ["read_csv", "read_text"])
    def test_files_cannot_be_read(self, database: Path, function: str) -> None:
        secret = database.with_name("secret.csv")
        secret.write_text("a\n1\n")

        error = _failure(lambda: _execute(database, f"SELECT * FROM {function}('{secret}')"))

        assert (error.category, error.error_type) == (SqlErrorCategory.FAILED, "PermissionException")

    @pytest.mark.parametrize(
        "sql",
        [
            "SET enable_external_access = true",
            "SET max_memory = '8GB'",
            "SET threads = 8",
            "SET temp_directory = 'spill'",
            "SET lock_configuration = false",
            "RESET max_memory",
            "DELETE FROM sets.main.t",
            "ATTACH 'other.duckdb' AS other",
        ],
    )
    def test_nothing_can_be_changed(self, database: Path, sql: str) -> None:
        assert _failure(lambda: _execute(database, sql)).category is SqlErrorCategory.FAILED

    def test_query_over_the_memory_limit_fails_and_writes_nothing(self, database: Path) -> None:
        spilling = (
            "SELECT max(position) FROM (SELECT row_number() OVER (ORDER BY a.vendor || b.vendor || c.id) AS position"
            " FROM t a, t b, (SELECT id FROM t LIMIT 5) c)"
        )

        with duckdb.connect(str(database), read_only=True) as connection:
            connection.execute("SET max_memory = '64MB'")
            connection.execute("SET threads = 2")
            result = connection.execute(spilling).fetchall()
            files = {path.name for path in database.parent.iterdir()}
        # The query does write to disk on an ordinary connection, so the check below can fail.
        assert result == [(5_000_000,)]
        assert "sets.duckdb.tmp" in files

        error = _failure(lambda: _execute(database, spilling, max_memory="64MB"))
        assert (error.category, error.error_type) == (SqlErrorCategory.FAILED, "OutOfMemoryException")
        assert [path.name for path in database.parent.iterdir()] == ["sets.duckdb"]

    def test_statement_does_not_run_when_a_setting_fails(self, database: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        engine = _engine(database)
        # model_copy does not validate, unlike the configuration that a server starts with.
        monkeypatch.setattr(engine, "_config", engine._config.model_copy(update={"max_memory": "lots"}))
        fetch = MagicMock()
        monkeypatch.setattr(engine, "_fetch", fetch)

        error = _failure(lambda: asyncio.run(engine.execute(sql=_SELECT_ONE)))

        assert error.category is SqlErrorCategory.UNAVAILABLE
        fetch.assert_not_called()
        assert not _is_locked(database)

    def test_other_users_of_the_file_are_not_affected(self, database: Path) -> None:
        _execute(database, "SELECT 1")

        with DuckDBConnectionManager().get_connection(str(database)) as connection:
            connection.execute("SET threads = 3")
            connection.execute("DELETE FROM t")


class TestRows:
    @pytest.mark.parametrize(("max_rows", "truncated"), [(999, True), (1000, False), (1001, False)])
    def test_row_limit(self, database: Path, max_rows: int, truncated: bool) -> None:
        result = _execute(database, "SELECT id FROM t ORDER BY id", max_rows=max_rows)

        assert result.columns == ["id"]
        assert result.rows == [[i] for i in range(min(max_rows, 1000))]
        assert result.truncated is truncated

    def test_no_rows(self, database: Path) -> None:
        assert _execute(database, "SELECT id FROM t WHERE id < 0") == SqlRows(columns=["id"], rows=[], truncated=False)

    def test_reading_stops_one_row_after_the_limit(self, database: Path) -> None:
        connection = MagicMock()
        result = connection.execute.return_value
        result.description = [("id",)]
        result.fetchmany.side_effect = lambda size: [(1,)] * size

        rows = _engine(database, max_rows=250)._fetch(connection=connection, sql=_SELECT_ONE)

        assert [call.args[0] for call in result.fetchmany.call_args_list] == [100, 100, 51]
        assert (len(rows.rows), rows.truncated) == (250, True)

    @pytest.mark.parametrize(
        ("expression", "value"),
        [
            ("NULL", None),
            ("true", True),
            ("1.5::DOUBLE", 1.5),
            ("0.1::DOUBLE + 0.2::DOUBLE", 0.3),
            ("1e300::DOUBLE", 1e300),
            ("'nan'::DOUBLE", "nan"),
            ("1.10::DECIMAL(5, 2)", "1.10"),
            ("DATE '2024-01-31'", "2024-01-31"),
            ("TIMESTAMP '2024-01-31 10:20:30'", "2024-01-31T10:20:30"),
            ("INTERVAL 1 DAY", "1 day, 0:00:00"),
            ("'abc'::BLOB", "<3 bytes>"),
            ("repeat('x', 10000)", "x" * 10_000),
            ("repeat('x', 10001)", "x" * 10_000 + "... [truncated]"),
            ("range(60)", list(range(50))),
            ("[repeat('x', 10001)]", ["x" * 10_000 + "... [truncated]"]),
            ("{'a': 1.10::DECIMAL(5, 2)}", {"a": "1.10"}),
        ],
    )
    def test_cells_are_bounded_json_values(self, database: Path, expression: str, value: Any) -> None:
        assert _execute(database, f"SELECT {expression}").rows == [[value]]


class TestLock:
    def test_busy_file_is_given_up_after_the_lock_timeout(self, database: Path) -> None:
        with DuckDBConnectionManager().get_connection(str(database)):
            error = _failure(lambda: _execute(database, "SELECT 1", lock_timeout_seconds=0.05))

        assert (error.category, error.error_type) == (SqlErrorCategory.LOCK_TIMEOUT, "DuckDBLockTimeoutError")

    def test_file_held_by_another_process_is_unavailable(self, database: Path) -> None:
        script = "import duckdb, sys; c = duckdb.connect(sys.argv[1]); print('open', flush=True); sys.stdin.read()"
        with subprocess.Popen(
            [sys.executable, "-c", script, str(database)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as holder:
            assert holder.stdout is not None
            assert holder.stdout.readline() == "open\n"
            error = _failure(lambda: _execute(database, "SELECT 1"))
            holder.communicate("")

        assert (error.category, error.error_type) == (SqlErrorCategory.UNAVAILABLE, "IOException")

    def test_missing_file_is_unavailable_and_not_created(self, database: Path) -> None:
        missing = database.with_name("missing.duckdb")

        assert _failure(lambda: _execute(missing, "SELECT 1")).category is SqlErrorCategory.UNAVAILABLE
        assert not missing.exists()


class TestDeadline:
    def test_long_query_is_stopped_and_frees_the_file(self, database: Path, caplog: pytest.LogCaptureFixture) -> None:
        started = time.monotonic()

        error = _failure(lambda: _execute(database, _ENDLESS, timeout_seconds=0.3))

        assert error.category is SqlErrorCategory.TIMEOUT
        assert time.monotonic() - started < 4
        assert not _is_locked(database)
        [record] = caplog.records
        assert record.levelno == logging.WARNING
        assert record.getMessage() == "A document set query failed: timeout (TimeoutError)"

    def test_interrupt_that_comes_before_the_statement_is_repeated(
        self, database: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        engine = _engine(database, timeout_seconds=0.1)
        fetch = engine._fetch

        def _slow_start(**arguments: Any) -> SqlRows:
            time.sleep(0.25)
            return fetch(**arguments)

        monkeypatch.setattr(engine, "_fetch", _slow_start)

        error = _failure(lambda: asyncio.run(engine.execute(sql=_ENDLESS_SQL)))

        assert error.category is SqlErrorCategory.TIMEOUT
        assert not _is_locked(database)

    def test_query_that_does_not_stop_keeps_the_file_until_it_ends(
        self, database: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        engine = _engine(database, timeout_seconds=0.1, interrupt_grace_seconds=0.1)
        release = threading.Event()

        def _stuck(**_: Any) -> SqlRows:
            release.wait(10)
            raise duckdb.ConversionException("Could not convert string 'Acme'")

        monkeypatch.setattr(engine, "_fetch", _stuck)

        async def _run() -> None:
            with pytest.raises(SqlQueryError) as error:
                await engine.execute(sql=_SELECT_ONE)
            assert error.value.category is SqlErrorCategory.TIMEOUT
            assert _is_locked(database)
            release.set()
            async with asyncio.timeout(5):
                while _is_locked(database):
                    await asyncio.sleep(0.01)

        asyncio.run(_run())

        [record] = caplog.records
        assert record.levelno == logging.ERROR
        assert record.getMessage() == "A document set query failed: timeout (TimeoutError)"
        assert record.exc_info is None

    def test_cancelled_request_stops_the_query(self, database: Path) -> None:
        async def _run() -> None:
            request = asyncio.create_task(_engine(database).execute(sql=_ENDLESS_SQL))
            await asyncio.sleep(0.3)
            assert _is_locked(database)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert not _is_locked(database)

        asyncio.run(_run())

    def test_query_that_gets_the_file_too_late_does_not_run(
        self, database: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        engine = _engine(database, timeout_seconds=0.05, interrupt_grace_seconds=0.05)
        opened = MagicMock(wraps=duckdb.connect)
        fetch = MagicMock()
        monkeypatch.setattr(engine, "_fetch", fetch)

        async def _run() -> None:
            with DuckDBConnectionManager().get_connection(str(database)):
                monkeypatch.setattr(duckdb, "connect", opened)
                with pytest.raises(SqlQueryError) as error:
                    await engine.execute(sql=_SELECT_ONE)
                assert error.value.category is SqlErrorCategory.TIMEOUT
            # Leaving the loop waits for the thread, which can have the file now.

        asyncio.run(_run())

        opened.assert_called_once()
        fetch.assert_not_called()
        assert not _is_locked(database)


def test_failed_query_leaves_no_trace_in_the_logs(database: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=connection_manager.__name__):
        _failure(lambda: _execute(database, "SELECT vendor::INT FROM t"))

    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["A document set query failed: type_mismatch (ConversionException)"]
    assert "Acme" not in caplog.text
    assert str(database) not in caplog.text
    assert "Traceback" not in caplog.text
