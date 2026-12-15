# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PostgresKeyValueStorage with fake engine."""

from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.event_streaming.mapping_service import EventMappingService
from docpipe.storage.exceptions import StorageValidationError
from docpipe.storage.factory import StorageFactory
from docpipe.storage.postgres.postgres_key_value_storage import PostgresKeyValueStorage


class _FakeResult:
    """Mock result for SQLAlchemy statements."""

    def __init__(self, *, rows: list[Any] | None = None, scalar: Any = None):
        self._rows = rows or []
        self._scalar = scalar

    def fetchall(self) -> list[Any]:
        return self._rows

    def scalar(self) -> Any:
        return self._scalar

    def scalars(self) -> MagicMock:
        return MagicMock(all=MagicMock(return_value=self._rows))


class _FakeEngine:
    """Fake SQLAlchemy engine that records statements."""

    def __init__(self) -> None:
        self.statements: list[tuple[str, Any]] = []
        self.store: dict[str, dict[str, Any]] = {}
        self.table_exists = True

    @contextmanager
    def connect(self):
        yield self

    @contextmanager
    def begin(self):
        yield self

    def execute(self, statement: Any, parameters: Any = None) -> _FakeResult:
        sql = str(statement).strip()
        self.statements.append((sql, parameters))

        if "information_schema.tables" in sql:
            return _FakeResult(scalar=self.table_exists)

        if "SELECT EXISTS" in sql and "WHERE key =" in sql:
            key = parameters.get("key") if parameters else None
            return _FakeResult(scalar=bool(key and key in self.store))

        if "SELECT EXISTS" in sql:
            return _FakeResult(scalar=self.table_exists)

        if "SELECT data FROM" in sql and "WHERE key =" in sql:
            key = parameters.get("key") if parameters else None
            val = self.store.get(key) if key else None
            return _FakeResult(scalar=val)

        if "SELECT data FROM" in sql:
            return _FakeResult(rows=list(self.store.values()))

        if "DELETE FROM" in sql:
            key = parameters.get("key") if parameters else None
            if key and key in self.store:
                del self.store[key]
                return _FakeResult(rows=[(key,)])
            return _FakeResult(rows=[])

        if "INSERT INTO" in sql:
            key = parameters.get("key")
            data = parameters.get("data")
            self.store[key] = data
            return _FakeResult()

        return _FakeResult()


@pytest.fixture
def fake_engine(monkeypatch) -> _FakeEngine:
    engine = _FakeEngine()
    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        lambda postgres, owner: engine,
    )
    return engine


def test_postgres_key_value_storage_save_and_get(fake_engine: _FakeEngine) -> None:
    """Save record and retrieve it from Postgres key-value storage."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    data = {"flow_id": "f1", "key": "invoices"}
    storage.save_record(collection="event_mappings", key="invoices", data=data)

    retrieved = storage.get_record(collection="event_mappings", key="invoices")
    assert retrieved == data

    assert storage.record_exists(collection="event_mappings", key="invoices") is True


def test_postgres_key_value_storage_list_and_delete(fake_engine: _FakeEngine) -> None:
    """List records and delete record by key."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    storage.save_record(collection="event_mappings", key="k1", data={"id": 1})
    storage.save_record(collection="event_mappings", key="k2", data={"id": 2})

    records = storage.list_records(collection="event_mappings")
    assert len(records) == 2

    assert storage.delete_record(collection="event_mappings", key="k1") is True
    assert storage.get_record(collection="event_mappings", key="k1") is None
    assert storage.delete_record(collection="event_mappings", key="k1") is False


def test_postgres_key_value_storage_validation_errors(fake_engine: _FakeEngine) -> None:
    """Reject empty or invalid collection and key names."""
    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    with pytest.raises(StorageValidationError):
        storage.save_record(collection="invalid collection!", key="k", data={})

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


def test_event_streaming_factory_create_mapping_service_with_postgres_flat_config(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EventStreamingFactory creates mapping service when global_storage is flat postgres config."""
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
        classmethod(lambda cls, key, default_type: ("postgres", flat_config)),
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


def test_postgres_key_value_storage_init_failures(monkeypatch) -> None:
    """Test PostgresKeyValueStorage initialization failures."""
    from docpipe.exceptions.docpipe_exceptions import PostgresConnectionException
    from docpipe.storage.exceptions import StorageConnectionError

    # 1. get_shared_postgres_engine raises PostgresConnectionException
    def mock_raise_conn_exc(postgres, owner):
        raise PostgresConnectionException(message="Connection failed")

    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        mock_raise_conn_exc,
    )
    with pytest.raises(StorageConnectionError) as exc_info:
        PostgresKeyValueStorage(schema="public", postgres={"host": "localhost"})
    assert "Failed to connect to PostgreSQL storage" in str(exc_info.value)

    # 2. get_shared_postgres_engine returns None
    monkeypatch.setattr(
        "docpipe.storage.postgres.postgres_key_value_storage.get_shared_postgres_engine",
        lambda postgres, owner: None,
    )
    with pytest.raises(StorageConnectionError) as exc_info:
        PostgresKeyValueStorage(schema="public", postgres={"host": "localhost"})
    assert "PostgreSQL connection is not configured" in str(exc_info.value)

    # 3. engine.begin() raises Exception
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
    from docpipe.storage.exceptions import StorageValidationError

    # Non-string identifier
    with pytest.raises(StorageValidationError):
        PostgresKeyValueStorage._validate_identifier(identifier=123, kind="schema name")

    # Empty identifier
    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_identifier(identifier="", kind="schema name")
    assert "schema name cannot be empty" in str(exc_info.value)

    # Too long identifier (> 63 chars)
    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_identifier(identifier="a" * 64, kind="schema name")
    assert "Must be at most 63 characters" in str(exc_info.value)

    # Non-string key
    with pytest.raises(StorageValidationError):
        PostgresKeyValueStorage._validate_key(key=None)

    # Empty key
    with pytest.raises(StorageValidationError) as exc_info:
        PostgresKeyValueStorage._validate_key(key="")
    assert "Key cannot be empty" in str(exc_info.value)


def test_postgres_key_value_storage_save_failures(fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test failures during save_record."""
    from docpipe.exceptions.docpipe_exceptions import DocpipeException

    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    # JSON serialization failure (TypeError)
    with pytest.raises(DocpipeException) as exc_info:
        storage.save_record(collection="event_mappings", key="k", data={"unserializable": {1, 2}})
    assert "Failed to serialize data" in str(exc_info.value)

    # Database execution failure during save
    original_execute = fake_engine.execute

    def failing_execute(statement, parameters=None):
        if "INSERT INTO" in str(statement):
            raise Exception("Save failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_execute)

    with pytest.raises(DocpipeException) as exc_info:
        storage.save_record(collection="event_mappings", key="k", data={"val": 1})
    assert "Failed to save record" in str(exc_info.value)

    # Database execution failure during table creation
    monkeypatch.setattr(fake_engine, "execute", original_execute)

    def failing_create_table(statement, parameters=None):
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
    """Test get_record edge cases with different return types and errors."""
    from docpipe.exceptions.docpipe_exceptions import DocpipeException

    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    # 1. Nonexistent collection
    monkeypatch.setattr(fake_engine, "table_exists", False)
    assert storage.get_record(collection="nonexistent_collection", key="k") is None

    # Restore table exists
    monkeypatch.setattr(fake_engine, "table_exists", True)

    # 2. Result is a dict
    original_execute = fake_engine.execute

    def dict_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar={"a": 1})
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", dict_execute)
    assert storage.get_record(collection="coll", key="k") == {"a": 1}

    # 3. Result is a string representing valid JSON
    def str_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar='{"b": 2}')
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", str_execute)
    assert storage.get_record(collection="coll", key="k") == {"b": 2}

    # 4. Result is an integer (something else)
    def int_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar=123)
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", int_execute)
    assert storage.get_record(collection="coll", key="k") == 123

    # 5. Result is an invalid JSON string (JSONDecodeError)
    def invalid_json_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" in str(statement):
            return _FakeResult(scalar="{invalid_json")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", invalid_json_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.get_record(collection="coll", key="k")
    assert "Corrupted data" in str(exc_info.value)

    # 6. General DB failure
    def failing_get_execute(statement, parameters=None):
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
    """Test list_records with various row formats and error cases."""
    from docpipe.exceptions.docpipe_exceptions import DocpipeException

    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    # 1. Nonexistent collection
    monkeypatch.setattr(fake_engine, "table_exists", False)
    assert storage.list_records(collection="nonexistent_collection") == []

    # Restore table exists
    monkeypatch.setattr(fake_engine, "table_exists", True)

    # 2. Rows with different types: dict, valid JSON str, invalid JSON str, and other object (e.g. int)
    original_execute = fake_engine.execute
    mixed_rows = [{"type": "dict"}, '{"type": "json_str"}', "{invalid_json", 456]

    def mixed_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" not in str(statement):
            return _FakeResult(rows=mixed_rows)
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", mixed_execute)

    records = storage.list_records(collection="coll")
    assert len(records) == 3
    assert records[0] == {"type": "dict"}
    assert records[1] == {"type": "json_str"}
    assert records[2] == 456

    # 3. General DB exception in list_records
    def failing_list_execute(statement, parameters=None):
        if "SELECT data FROM" in str(statement) and "WHERE key =" not in str(statement):
            raise Exception("List failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_list_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.list_records(collection="coll")
    assert "Failed to list records" in str(exc_info.value)


def test_postgres_key_value_storage_other_methods_failures(
    fake_engine: _FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test other storage methods failures and edge cases."""
    from docpipe.exceptions.docpipe_exceptions import DocpipeException

    storage = PostgresKeyValueStorage(schema="public", postgres={"host": "localhost", "password": "pass"})

    # 1. delete_record nonexistent collection
    monkeypatch.setattr(fake_engine, "table_exists", False)
    assert storage.delete_record(collection="nonexistent", key="k") is False

    # Restore table exists
    monkeypatch.setattr(fake_engine, "table_exists", True)

    # 2. delete_record general exception
    original_execute = fake_engine.execute

    def failing_delete_execute(statement, parameters=None):
        if "DELETE FROM" in str(statement):
            raise Exception("Delete failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_delete_execute)
    with pytest.raises(DocpipeException) as exc_info:
        storage.delete_record(collection="coll", key="k")
    assert "Failed to delete record" in str(exc_info.value)

    # 3. collection_exists general exception
    monkeypatch.setattr(fake_engine, "execute", original_execute)

    def failing_exists_execute(statement, parameters=None):
        if "information_schema.tables" in str(statement):
            raise Exception("Exists query failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_exists_execute)
    assert storage.collection_exists(collection="coll") is False

    # 4. record_exists nonexistent collection
    monkeypatch.setattr(fake_engine, "execute", original_execute)
    monkeypatch.setattr(fake_engine, "table_exists", False)
    assert storage.record_exists(collection="coll", key="k") is False

    # Restore table exists
    monkeypatch.setattr(fake_engine, "table_exists", True)

    # 5. record_exists general exception
    def failing_record_exists_execute(statement, parameters=None):
        if "SELECT EXISTS" in str(statement) and "WHERE key =" in str(statement):
            raise Exception("Record exists failed")
        return original_execute(statement, parameters)

    monkeypatch.setattr(fake_engine, "execute", failing_record_exists_execute)
    assert storage.record_exists(collection="coll", key="k") is False
