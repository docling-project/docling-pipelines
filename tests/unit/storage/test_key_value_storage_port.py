# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the KeyValueStoragePort interface and its default get_records()."""

from typing import Any

import pytest

from docpipe.storage.interfaces.key_value_storage_port import KeyValueStoragePort


class _InMemoryKeyValueStorage(KeyValueStoragePort):
    """Minimal concrete implementation that records get_record calls."""

    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict[str, Any]]] = {}
        self.get_record_calls: list[tuple[str, str]] = []

    def save_record(self, *, collection: str, key: str, data: dict[str, Any]) -> None:
        self.data.setdefault(collection, {})[key] = data

    def get_record(self, *, collection: str, key: str) -> dict[str, Any] | None:
        self.get_record_calls.append((collection, key))
        return self.data.get(collection, {}).get(key)

    def list_records(self, *, collection: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return list(self.data.get(collection, {}).values())

    def delete_record(self, *, collection: str, key: str) -> bool:
        return self.data.get(collection, {}).pop(key, None) is not None

    def collection_exists(self, *, collection: str) -> bool:
        return collection in self.data

    def record_exists(self, *, collection: str, key: str) -> bool:
        return key in self.data.get(collection, {})


class TestKeyValueStoragePortAbstract:
    def test_cannot_instantiate_abstract_port(self) -> None:
        with pytest.raises(TypeError):
            KeyValueStoragePort()  # type: ignore[abstract]

    def test_partial_implementation_cannot_be_instantiated(self) -> None:
        class _Partial(KeyValueStoragePort):
            def save_record(self, *, collection: str, key: str, data: dict[str, Any]) -> None:
                return None

        with pytest.raises(TypeError):
            _Partial()  # type: ignore[abstract]

    def test_get_records_is_not_abstract(self) -> None:
        assert "get_records" not in KeyValueStoragePort.__abstractmethods__


class TestKeyValueStoragePortGetRecords:
    @pytest.fixture
    def storage(self) -> _InMemoryKeyValueStorage:
        storage = _InMemoryKeyValueStorage()
        storage.save_record(collection="flows", key="a", data={"id": "a"})
        storage.save_record(collection="flows", key="b", data={"id": "b"})
        storage.save_record(collection="other", key="c", data={"id": "c"})
        return storage

    def test_get_records_returns_all_found(self, storage: _InMemoryKeyValueStorage) -> None:
        result = storage.get_records(collection="flows", keys=["a", "b"])

        assert result == {"a": {"id": "a"}, "b": {"id": "b"}}

    def test_get_records_skips_missing_keys(self, storage: _InMemoryKeyValueStorage) -> None:
        result = storage.get_records(collection="flows", keys=["a", "missing"])

        assert result == {"a": {"id": "a"}}

    def test_get_records_empty_keys_returns_empty_dict(self, storage: _InMemoryKeyValueStorage) -> None:
        result = storage.get_records(collection="flows", keys=[])

        assert result == {}
        assert storage.get_record_calls == []

    def test_get_records_all_missing_returns_empty_dict(self, storage: _InMemoryKeyValueStorage) -> None:
        assert storage.get_records(collection="flows", keys=["x", "y"]) == {}

    def test_get_records_respects_collection(self, storage: _InMemoryKeyValueStorage) -> None:
        result = storage.get_records(collection="other", keys=["a", "c"])

        assert result == {"c": {"id": "c"}}

    def test_get_records_delegates_to_get_record_per_key(self, storage: _InMemoryKeyValueStorage) -> None:
        storage.get_records(collection="flows", keys=["a", "b", "zzz"])

        assert storage.get_record_calls == [("flows", "a"), ("flows", "b"), ("flows", "zzz")]

    def test_get_records_duplicate_keys_collapse(self, storage: _InMemoryKeyValueStorage) -> None:
        result = storage.get_records(collection="flows", keys=["a", "a"])

        assert result == {"a": {"id": "a"}}

    def test_get_records_includes_falsy_but_not_none_records(self) -> None:
        storage = _InMemoryKeyValueStorage()
        storage.save_record(collection="flows", key="empty", data={})

        assert storage.get_records(collection="flows", keys=["empty"]) == {"empty": {}}

    def test_get_records_propagates_errors(self) -> None:
        class _Failing(_InMemoryKeyValueStorage):
            def get_record(self, *, collection: str, key: str) -> dict[str, Any] | None:
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError, match="boom"):
            _Failing().get_records(collection="flows", keys=["a"])


class TestKeyValueStoragePortAbstractBodies:
    """Exercise the abstract method bodies via super() to cover the interface stubs."""

    def test_abstract_methods_return_none(self) -> None:
        class _Delegating(_InMemoryKeyValueStorage):
            pass

        storage = _Delegating()
        assert KeyValueStoragePort.save_record(storage, collection="c", key="k", data={}) is None
        assert KeyValueStoragePort.get_record(storage, collection="c", key="k") is None
        assert KeyValueStoragePort.list_records(storage, collection="c") is None
        assert KeyValueStoragePort.delete_record(storage, collection="c", key="k") is None
        assert KeyValueStoragePort.collection_exists(storage, collection="c") is None
        assert KeyValueStoragePort.record_exists(storage, collection="c", key="k") is None
