# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Failure-path tests for PostgresTableStorage, with an engine double instead of a live database.

The engine and connection are ``create_autospec`` doubles of the SQLAlchemy
classes. The connection answers the catalog queries the storage sends and can
fail every statement that contains a given SQL fragment, so each error handler
is reached by the statement that fails there in production.
"""

import re
from typing import Any
from unittest.mock import create_autospec

import pyarrow as pa
import pytest
from sqlalchemy.engine import Connection, CursorResult, Engine
from sqlalchemy.exc import OperationalError

from docpipe.storage.exceptions import StorageException, StorageValidationError
from docpipe.storage.postgres import postgres_table_storage
from docpipe.storage.postgres.postgres_table_storage import PostgresTableStorage


class _Database:
    """State behind the connection double: table existence, columns, rows and one failing statement."""

    def __init__(self) -> None:
        self.table_exists = True
        self.columns: list[dict[str, str]] = [{"column_name": "id", "data_type": "text"}]
        self.description: list[tuple[str, int]] = [("id", 25)]
        self.rows: list[tuple[Any, ...]] = []
        self.fail_on: str | None = None
        self.statements: list[tuple[str, Any]] = []

    def execute(self, statement: Any, parameters: Any = None) -> Any:
        """Record the statement and answer it like PostgreSQL, or fail it if it contains ``fail_on``."""
        sql = str(statement)
        self.statements.append((sql, parameters))
        if self.fail_on is not None and self.fail_on in sql:
            raise OperationalError(sql, parameters, Exception("server closed the connection"))
        result = create_autospec(CursorResult, instance=True)
        result.scalar.return_value = self.table_exists if "information_schema.tables" in sql else 0
        result.mappings.return_value.all.return_value = self.columns
        result.cursor.description = self.description
        result.fetchall.return_value = self.rows
        return result

    def sql(self, fragment: str) -> list[tuple[str, Any]]:
        """Return the recorded statements that contain a fragment."""
        return [(sql, params) for sql, params in self.statements if fragment in sql]


@pytest.fixture
def database() -> _Database:
    """Fresh database state; the ``invoice`` table exists with an ``id`` column."""
    return _Database()


@pytest.fixture
def storage(monkeypatch, database) -> PostgresTableStorage:
    """Storage in schema ``entities`` whose engine runs every statement on ``database``."""
    connection = create_autospec(Connection, instance=True)
    connection.execute.side_effect = database.execute
    engine = create_autospec(Engine, instance=True)
    engine.connect.return_value.__enter__.return_value = connection
    engine.begin.return_value.__enter__.return_value = connection
    monkeypatch.setattr(postgres_table_storage, "get_shared_postgres_engine", lambda **kwargs: engine)

    created = PostgresTableStorage(schema="entities")
    database.statements.clear()
    return created


def _assert_wrapped(*, exc_info: pytest.ExceptionInfo[StorageException]) -> None:
    """Assert the error is a plain StorageException caused by the driver error."""
    assert type(exc_info.value) is StorageException
    assert isinstance(exc_info.value.__cause__, OperationalError)
    assert "server closed the connection" in str(exc_info.value)


class TestCreateTableFailures:
    """create_table() error handling."""

    def test_invalid_column_name_is_raised_unwrapped(self, storage, database):
        """A StorageValidationError for a column name passes through and no DDL is sent."""
        schema = pa.schema([("id", pa.string()), ("bad-column", pa.string())])

        with pytest.raises(StorageValidationError, match=re.escape("Invalid column name: bad-column")):
            storage.create_table(table_name="invoice", schema=schema)

        assert not database.sql("CREATE TABLE")

    def test_ddl_failure_is_wrapped(self, storage, database):
        """A failing CREATE TABLE becomes a StorageException naming the table."""
        database.fail_on = "CREATE TABLE"

        with pytest.raises(StorageException, match=re.escape("Failed to create table invoice:")) as exc_info:
            storage.create_table(table_name="invoice", schema=pa.schema([("id", pa.string())]))

        _assert_wrapped(exc_info=exc_info)


class TestUpsertFailures:
    """upsert_data() error handling."""

    def test_insert_failure_is_wrapped(self, storage, database):
        """A failing INSERT becomes a StorageException naming the table."""
        database.fail_on = "INSERT INTO"

        with pytest.raises(StorageException, match=re.escape("Failed to upsert data into invoice:")) as exc_info:
            storage.upsert_data(table_name="invoice", data=pa.table({"id": ["doc1"]}))

        _assert_wrapped(exc_info=exc_info)


class TestReadDataFailures:
    """read_data() for missing tables, tables without ``id`` and failing reads."""

    def test_missing_table_fails_without_select(self, storage, database):
        """Reading a table that does not exist raises and sends no SELECT."""
        database.table_exists = False

        with pytest.raises(StorageException, match=re.escape("Table invoice does not exist")):
            storage.read_data(table_name="invoice")

        assert not database.sql("SELECT *")

    def test_table_without_id_is_read_unordered(self, storage, database):
        """Without an ``id`` column the SELECT has no ORDER BY and the rows come back as stored."""
        database.columns = [{"column_name": "event", "data_type": "text"}]
        database.description = [("event", 25)]
        database.rows = [("started",), ("finished",)]

        table = storage.read_data(table_name="events")

        [(sql, params)] = database.sql("SELECT *")
        assert sql == 'SELECT * FROM "entities"."events"'
        assert params == {}
        assert table.to_pylist() == [{"event": "started"}, {"event": "finished"}]

    def test_select_failure_is_wrapped(self, storage, database):
        """A failing SELECT becomes a StorageException naming the table."""
        database.fail_on = "SELECT *"

        with pytest.raises(StorageException, match=re.escape("Failed to read data from invoice:")) as exc_info:
            storage.read_data(table_name="invoice")

        _assert_wrapped(exc_info=exc_info)


class TestDeleteTableFailures:
    """delete_table() error handling."""

    def test_drop_failure_is_wrapped(self, storage, database):
        """A failing DROP TABLE becomes a StorageException naming the table."""
        database.fail_on = "DROP TABLE"

        with pytest.raises(StorageException, match=re.escape("Failed to delete table invoice:")) as exc_info:
            storage.delete_table(table_name="invoice")

        _assert_wrapped(exc_info=exc_info)


class TestGetRowCountFailures:
    """get_row_count() for missing tables and failing counts."""

    def test_missing_table_fails_without_count(self, storage, database):
        """Counting the rows of a table that does not exist raises and sends no COUNT."""
        database.table_exists = False

        with pytest.raises(StorageException, match=re.escape("Table invoice does not exist")):
            storage.get_row_count(table_name="invoice")

        assert not database.sql("COUNT(*)")

    def test_count_failure_is_wrapped(self, storage, database):
        """A failing COUNT becomes a StorageException naming the table."""
        database.fail_on = "COUNT(*)"

        with pytest.raises(StorageException, match=re.escape("Failed to get row count for invoice:")) as exc_info:
            storage.get_row_count(table_name="invoice")

        _assert_wrapped(exc_info=exc_info)
