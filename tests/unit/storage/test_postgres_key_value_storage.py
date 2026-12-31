# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PostgresKeyValueStorage with per-collection fake engine."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.event_streaming.mapping_service import EventMappingService
from docpipe.exceptions.docpipe_exceptions import DocpipeException, PostgresConnectionException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.storage.exceptions import StorageConnectionError, StorageValidationError
from docpipe.storage.factory import StorageFactory
from docpipe.storage.postgres.postgres_key_value_storage import PostgresKeyValueStorage

_TABLE_NAME_RE = re.compile(r'"[^"]+"\."([^"]+)"')


class _FakeResult:
    """Mock result for SQLAlchemy statements."""

    def __init__(self, *, rows: list[Any] | None = None, scalar: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def fetchall(self) -> list[Any]:
        return self._rows

    def scalar(self) -> Any:
        return self._scalar

    def scalars(self) -> MagicMock:
        return MagicMock(all=MagicMock(return_value=self._rows))


class _FakeEngine:
    """Fake SQLAlchemy engine that tracks per-collection tables and recorded statements."""

    def __init__(self) -> None:
        self.statements: list[tuple[str, Any]] = []
        self.tables: dict[str, dict[str, Any]] = {}
        self.force_table_exists: bool | None = None

    @contextmanager
    def connect(self) -> Iterator[_FakeEngine]:
        yield self

    @contextmanager
    def begin(self) -> Iterator[_FakeEngine]:
        yield self

    @staticmethod
    def _extract_table(sql: str) -> str:
        match = _TABLE_NAME_RE.search(sql)
        return match.group(1) if match else "_default"

    def execute(self, statement: Any, parameters: Any = None) -> _FakeResult:
        sql = str(statement).strip()
        self.statements.append((sql, parameters))

        if "CREATE TABLE IF NOT EXISTS" in sql:
            table = self._extract_table(sql)
            self.tables.setdefault(table, {})
            return _FakeResult()

        if "information_schema.tables" in sql:
            if self.force_table_exists is not None:
                return _FakeResult(scalar=self.force_table_exists)
            table_name = parameters.get("table_name") if parameters else None
            return _FakeResult(scalar=bool(table_name and table_name in self.tables))

        if "SELECT EXISTS" in sql and "WHERE key =" in sql:
            table = self._extract_table(sql)
            key = parameters.get("key") if parameters else None
            return _FakeResult(scalar=bool(key and key in self.tables.get(table, {})))

        if "SELECT data FROM" in sql and "WHERE key =" in sql:
            table = self._extract_table(sql)
            key = parameters.get("key") if parameters else None
            val = self.tables.get(table, {}).get(key) if key else None
            return _FakeResult(scalar=val)

        if "SELECT data FROM" in sql:
            table = self._extract_table(sql)
            return _FakeResult(rows=list(self.tables.get(table, {}).values()))

        if "DELETE FROM" in sql:
            table = self._extract_table(sql)
            key = parameters.get("key") if parameters else None
            table_store = self.tables.get(table, {})
            if key and key in table_store:
                del table_store[key]
                return _FakeResult(rows=[(key,)])
            return _FakeResult(rows=[])

        if "INSERT INTO" in sql:
            table = self._extract_table(sql)
            key = parameters.get("key")
            data = parameters.get("data")
            self.tables.setdefault(table, {})[key] = data
            return _FakeResult()

        return _FakeResult()


@pytest.fixture
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> _FakeEngine:
    engine = _FakeEngine()
    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        lambda postgres, owner: engine,
    )
    return engine


def test_postgres_key_value_storage_save_and_get(fake_engine: _FakeEngine) -> None:
    """Save record and retrieve it from Postgres key-value storage."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    assert storage.collection_exists(collection="event_mappings") is False
    assert storage.record_exists(collection="event_mappings", key="invoices") is False
    assert storage.get_record(collection="event_mappings", key="invoices") is None

    data = {"flow_id": "f1", "key": "invoices"}
    storage.save_record(collection="event_mappings", key="invoices", data=data)

    assert storage.collection_exists(collection="event_mappings") is True
    assert storage.record_exists(collection="event_mappings", key="invoices") is True
    assert storage.get_record(collection="event_mappings", key="invoices") == data


def test_postgres_key_value_storage_upsert_overwrites_existing_record(fake_engine: _FakeEngine) -> None:
    """Saving a record with an existing key overwrites the stored value without duplicating."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    storage.save_record(collection="event_mappings", key="k1", data={"id": "k1", "version": 1})
    storage.save_record(collection="event_mappings", key="k1", data={"id": "k1", "version": 2})

    assert storage.get_record(collection="event_mappings", key="k1") == {"id": "k1", "version": 2}
    assert storage.list_records(collection="event_mappings") == [{"id": "k1", "version": 2}]


def test_postgres_key_value_storage_multiple_collections_are_isolated(fake_engine: _FakeEngine) -> None:
    """Records saved in different collections are stored in separate tables and stay isolated."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    storage.save_record(collection="flows", key="shared_key", data={"type": "flow"})
    storage.save_record(collection="event_mappings", key="shared_key", data={"type": "mapping"})

    assert storage.get_record(collection="flows", key="shared_key") == {"type": "flow"}
    assert storage.get_record(collection="event_mappings", key="shared_key") == {"type": "mapping"}
    assert storage.list_records(collection="flows") == [{"type": "flow"}]
    assert storage.list_records(collection="event_mappings") == [{"type": "mapping"}]


def test_postgres_key_value_storage_ensure_table_uses_advisory_lock_and_caches(fake_engine: _FakeEngine) -> None:
    """Collection table creation acquires an advisory lock once and is cached for subsequent writes."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    storage.save_record(collection="event_mappings", key="k1", data={"id": 1})
    storage.save_record(collection="event_mappings", key="k2", data={"id": 2})

    create_table_stmts = [sql for sql, _ in fake_engine.statements if "CREATE TABLE IF NOT EXISTS" in sql]
    table_lock_stmts = [
        (sql, params) for sql, params in fake_engine.statements if "pg_advisory_xact_lock(hashtext(:lock_key))" in sql
    ]
    assert len(create_table_stmts) == 1
    assert len(table_lock_stmts) == 1
    assert table_lock_stmts[0][1] == {"lock_key": "public.event_mappings"}


def test_postgres_key_value_storage_list_and_delete(fake_engine: _FakeEngine) -> None:
    """List records, delete existing record, and confirm deleting a missing key returns False."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    storage.save_record(collection="event_mappings", key="k1", data={"id": 1})
    storage.save_record(collection="event_mappings", key="k2", data={"id": 2})

    records = storage.list_records(collection="event_mappings")
    assert len(records) == 2

    assert storage.delete_record(collection="event_mappings", key="missing") is False
    assert storage.delete_record(collection="event_mappings", key="k1") is True
    assert storage.get_record(collection="event_mappings", key="k1") is None
    assert storage.record_exists(collection="event_mappings", key="k2") is True
    assert storage.delete_record(collection="event_mappings", key="k1") is False


def test_postgres_key_value_storage_validation_errors(fake_engine: _FakeEngine) -> None:
    """Reject empty, non-ASCII, or invalid collection and key names."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    with pytest.raises(StorageValidationError):
        storage.save_record(collection="invalid collection!", key="k", data={})

    with pytest.raises(StorageValidationError):
        storage.save_record(collection="café", key="k", data={})

    with pytest.raises(StorageValidationError):
        storage.save_record(collection="coll", key="", data={})


def test_storage_factory_creates_postgres_key_value_storage(fake_engine: _FakeEngine) -> None:
    """StorageFactory creates PostgresKeyValueStorage instance."""
    storage = StorageFactory.create_key_value_storage(
        storage_type="postgres",
        schema="public",
        postgres={"host": "localhost", "password": "pass"},  # pragma: allowlist secret
    )
    assert isinstance(storage, PostgresKeyValueStorage)


def test_two_mapping_services_share_postgres_storage(fake_engine: _FakeEngine) -> None:
    """Two EventMappingService instances connected to the same Postgres share mappings."""
    storage1 = StorageFactory.create_key_value_storage(
        storage_type="postgres",
        schema="public",
        postgres={"host": "localhost", "password": "pass"},  # pragma: allowlist secret
    )
    storage2 = StorageFactory.create_key_value_storage(
        storage_type="postgres",
        schema="public",
        postgres={"host": "localhost", "password": "pass"},  # pragma: allowlist secret
    )

    service1 = EventMappingService(storage=storage1)
    service2 = EventMappingService(storage=storage2)

    service1.create_mapping(key="invoices", flow_id="flow-123")
    mapping = service2.get_mapping(key="invoices")

    assert mapping.key == "invoices"
    assert mapping.flow_id == "flow-123"


def test_event_streaming_factory_create_mapping_service_with_postgres_flat_config_case_insensitive(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EventStreamingFactory normalizes backend name case when reading flat postgres config."""
    from docpipe.core.event_streaming.factory import EventStreamingFactory
    from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

    flat_config = {
        "host": "localhost",
        "port": 5432,
        "database": "docpipe_test",
        "user": "postgres",
        "password": "secretpassword",  # pragma: allowlist secret
        "schema": "custom_schema",
    }
    monkeypatch.setattr(
        DocpipeConfigLoader,
        "get_storage",
        classmethod(lambda cls, key, default_type: ("POSTGRES", flat_config)),
    )

    service = EventStreamingFactory.create_event_mapping_service()
    assert isinstance(service._storage, PostgresKeyValueStorage)
    assert service._storage.schema == "custom_schema"


def test_event_streaming_factory_create_mapping_service_with_postgres_nested_config(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EventStreamingFactory creates mapping service when storage config is already nested."""
    from docpipe.core.event_streaming.factory import EventStreamingFactory
    from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

    nested_config = {
        "postgres": {
            "host": "localhost",
            "port": 5432,
            "database": "docpipe_test",
            "user": "postgres",
            "password": "secretpassword",  # pragma: allowlist secret
        },
        "schema": "nested_schema",
    }
    monkeypatch.setattr(
        DocpipeConfigLoader,
        "get_storage",
        classmethod(lambda cls, key, default_type: ("postgres", nested_config)),
    )

    service = EventStreamingFactory.create_event_mapping_service()
    assert isinstance(service._storage, PostgresKeyValueStorage)
    assert service._storage.schema == "nested_schema"


def test_postgres_key_value_storage_init_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test PostgresKeyValueStorage initialization failures."""

    def mock_raise_conn_exc(postgres: Any, owner: str) -> None:
        raise PostgresConnectionException(message="Connection failed")

    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        mock_raise_conn_exc,
    )
    with pytest.raises(StorageConnectionError) as exc_info:
        PostgresKeyValueStorage(schema="public", postgres={"host": "localhost"})
    assert "Failed to connect to PostgreSQL storage" in str(exc_info.value)

    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        lambda postgres, owner: None,
    )
    with pytest.raises(StorageConnectionError) as exc_info:
        PostgresKeyValueStorage(schema="public", postgres={"host": "localhost"})
    assert "PostgreSQL connection is not configured" in str(exc_info.value)

    fake_engine_instance = MagicMock()
    fake_engine_instance.begin.side_effect = Exception("DB error")
    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        lambda postgres, owner: fake_engine_instance,
    )
    with pytest.raises(StorageConnectionError) as exc_info:
        PostgresKeyValueStorage(schema="public", postgres={"host": "localhost"})
    assert "Failed to connect to PostgreSQL storage" in str(exc_info.value)


def test_postgres_key_value_storage_identifier_and_key_validation() -> None:
    """Test PostgresKeyValueStorage identifier and key validation edge cases."""
    with pytest.raises(StorageValidationError):
        PostgresKeyValueStorage._validate_identifier(identifier=123, kind="schema name")  # type: ignore[arg-type]

    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_identifier(identifier="", kind="schema name")
    assert "schema name cannot be empty" in str(exc_info.value)

    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_identifier(identifier="a" * 64, kind="schema name")
    assert "Must be at most 63 characters" in str(exc_info.value)

    with pytest.raises(StorageValidationError):
        PostgresKeyValueStorage._validate_key(key=None)  # type: ignore[arg-type]

    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_key(key="")
    assert "Key cannot be empty" in str(exc_info.value)


def test_postgres_key_value_storage_save_failures(fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test failures during save_record."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    with pytest.raises(DocpipeException) as exc_info:
        storage.save_record(collection="event_mappings", key="k", data={"unserializable": {1, 2}})
    assert "Failed to serialize data" in str(exc_info.value)

    original_execute = fake_engine.execute

    def failing_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "INSERT INTO" in str(statement):
            raise Exception("Save failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_execute)

    with pytest.raises(DocpipeException) as exc_info:
        storage.save_record(collection="event_mappings", key="k", data={"val": 1})
    assert "Failed to save record" in str(exc_info.value)

    monkeypatch.setattr(fake_engine, "execute", original_execute)

    def failing_create_table(statement: Any, parameters: Any = None) -> _FakeResult:
        if "CREATE TABLE IF NOT EXISTS" in str(statement):
            raise Exception("Create table failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_create_table)

    with pytest.raises(DocpipeException) as exc_info:
        storage.save_record(collection="new_collection", key="k", data={"val": 1})
    assert "Failed to create collection table" in str(exc_info.value)


def test_postgres_key_value_storage_get_record_edge_cases(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test get_record edge cases including rejecting non-dict JSON payloads."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    assert storage.get_record(collection="nonexistent_collection", key="k") is None

    fake_engine.force_table_exists = True
    original_execute = fake_engine.execute

    def dict_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar={"a": 1})
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", dict_execute)
    assert storage.get_record(collection="coll", key="k") == {"a": 1}

    def str_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar='{"b": 2}')
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", str_execute)
    assert storage.get_record(collection="coll", key="k") == {"b": 2}

    # Non-dict scalar (e.g. int) must raise DocpipeException to preserve dict[str, Any] return type
    def int_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar=123)
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", int_execute)
    with pytest.raises(DocpipeException, match="expected JSON object"):
        storage.get_record(collection="coll", key="k")

    # Non-dict JSON string (e.g. array) must also raise DocpipeException
    def json_list_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar="[1, 2, 3]")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", json_list_execute)
    with pytest.raises(DocpipeException, match="expected JSON object"):
        storage.get_record(collection="coll", key="k")

    def invalid_json_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar="{invalid_json")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", invalid_json_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.get_record(collection="coll", key="k")
    assert "Corrupted data" in str(exc_info.value)

    def failing_get_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            raise Exception("Get failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_get_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.get_record(collection="coll", key="k")
    assert "Failed to get record" in str(exc_info.value)


def test_postgres_key_value_storage_list_records_edge_cases(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test list_records filters out corrupted or non-object payloads and raises on DB errors."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    assert storage.list_records(collection="nonexistent_collection") == []

    fake_engine.force_table_exists = True
    original_execute = fake_engine.execute
    mixed_rows = [{"type": "dict"}, '{"type": "json_str"}', "{invalid_json", "[1, 2]", 456]

    def mixed_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" not in str(statement):
            return _FakeResult(rows=mixed_rows)
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", mixed_execute)

    records = storage.list_records(collection="coll")
    assert records == [{"type": "dict"}, {"type": "json_str"}]

    def failing_list_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT data FROM" in str(statement) and "WHERE key =" not in str(statement):
            raise Exception("List failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_list_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.list_records(collection="coll")
    assert "Failed to list records" in str(exc_info.value)


def test_postgres_key_value_storage_propagates_db_errors_in_exists_and_delete(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Database errors in collection_exists/record_exists/delete_record propagate instead of returning False."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    assert storage.delete_record(collection="nonexistent", key="k") is False

    fake_engine.force_table_exists = True
    original_execute = fake_engine.execute

    def failing_delete_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "DELETE FROM" in str(statement):
            raise Exception("Delete failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_delete_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.delete_record(collection="coll", key="k")
    assert "Failed to delete record" in str(exc_info.value)

    monkeypatch.setattr(fake_engine, "execute", original_execute)

    def failing_exists_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "information_schema.tables" in str(statement):
            raise Exception("Postgres outage")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_exists_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.collection_exists(collection="coll")
    assert exc_info.value.error_code == ErrorCode.STORAGE_ERROR
    assert "Failed to check collection existence" in str(exc_info.value)

    # get_record must also propagate DB outage rather than returning None (which would become a false 404/DLQ)
    with pytest.raises(DocpipeException) as exc_info:
        storage.get_record(collection="coll", key="k")
    assert exc_info.value.error_code == ErrorCode.STORAGE_ERROR

    monkeypatch.setattr(fake_engine, "execute", original_execute)
    fake_engine.force_table_exists = False
    assert storage.record_exists(collection="coll", key="k") is False

    fake_engine.force_table_exists = True

    def failing_record_exists_execute(statement: Any, parameters: Any = None) -> _FakeResult:
        if "SELECT EXISTS" in str(statement) and "WHERE key =" in str(statement):
            raise Exception("Record exists failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_record_exists_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.record_exists(collection="coll", key="k")
    assert exc_info.value.error_code == ErrorCode.STORAGE_ERROR
    assert "Failed to check record existence" in str(exc_info.value)
