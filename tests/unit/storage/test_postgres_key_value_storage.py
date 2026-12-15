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
