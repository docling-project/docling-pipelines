# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Tests for FlowDefinitionSnapshotStorageFactory, its register decorator and the
module-level get_default_factory() / get_flow_definitions_snapshot_storage() singletons.
"""

import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml

import docpipe.core.job_management.adapters.config.flow_definition_snapshot_storage_factory as factory_module
from docpipe.core.job_management.adapters.config.flow_definition_snapshot_storage_factory import (
    FlowDefinitionSnapshotStorageFactory,
    get_default_factory,
    get_flow_definitions_snapshot_storage,
    register_flow_definition_snapshot_storage,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage import DuckDBKeyValueStorage, KeyValueFileSystemStorage
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader

FAKE_BACKEND = "fake-snapshot-store"


class _FakeSnapshotStore:
    """Minimal store class: records the base_dir the factory passes in."""

    STORE_BACKEND = FAKE_BACKEND

    def __init__(self, *, base_dir: str) -> None:
        self.base_dir = base_dir


@pytest.fixture(autouse=True)
def isolated_factory(monkeypatch):
    """Restore the class registry and reset the module singleton and config loader around each test."""
    original = dict(FlowDefinitionSnapshotStorageFactory._stores)
    monkeypatch.setattr(factory_module, "_default_factory", None)
    DocpipeConfigLoader.reset()
    yield
    FlowDefinitionSnapshotStorageFactory._stores.clear()
    FlowDefinitionSnapshotStorageFactory._stores.update(original)
    DocpipeConfigLoader.reset()


def _write_config(*, tmp_path: Path, monkeypatch, data: dict) -> None:
    """Write ``data`` as the docpipe YAML config and point DOCPIPE_CONFIG_PATH at it."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))


class TestRegistry:
    """The class-level registry of snapshot store adapters."""

    def test_builtin_filesystem_and_duckdb_stores_are_registered(self):
        """Importing the storage package registers the filesystem and DuckDB key-value stores."""
        types = FlowDefinitionSnapshotStorageFactory.list_storage_types()

        assert {"filesystem", "duckdb"} <= set(types)
        assert FlowDefinitionSnapshotStorageFactory._stores["filesystem"] is KeyValueFileSystemStorage
        assert FlowDefinitionSnapshotStorageFactory._stores["duckdb"] is DuckDBKeyValueStorage

    def test_decorator_registers_and_returns_the_class(self):
        """The decorator returns the class unchanged and lists its STORE_BACKEND."""
        returned = register_flow_definition_snapshot_storage(_FakeSnapshotStore)  # type: ignore[arg-type]

        assert returned is _FakeSnapshotStore
        assert FAKE_BACKEND in FlowDefinitionSnapshotStorageFactory.list_storage_types()

    def test_class_without_store_backend_is_rejected(self):
        """A store class without STORE_BACKEND raises TypeError naming the class and is not registered."""

        class NoBackendStore:
            pass

        before = FlowDefinitionSnapshotStorageFactory.list_storage_types()

        with pytest.raises(TypeError, match=re.escape("Store class NoBackendStore must define STORE_BACKEND")):
            FlowDefinitionSnapshotStorageFactory.register(NoBackendStore)  # type: ignore[arg-type]

        assert FlowDefinitionSnapshotStorageFactory.list_storage_types() == before

    def test_registering_a_known_backend_again_replaces_it(self):
        """A second class with the same STORE_BACKEND replaces the first one."""

        class ReplacementStore(_FakeSnapshotStore):
            pass

        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        FlowDefinitionSnapshotStorageFactory.register(ReplacementStore)  # type: ignore[arg-type]

        assert FlowDefinitionSnapshotStorageFactory._stores[FAKE_BACKEND] is ReplacementStore
        assert FlowDefinitionSnapshotStorageFactory.list_storage_types().count(FAKE_BACKEND) == 1

    def test_clear_registry_removes_every_store_type(self):
        """clear_registry() leaves no registered storage type."""
        FlowDefinitionSnapshotStorageFactory.clear_registry()

        assert FlowDefinitionSnapshotStorageFactory.list_storage_types() == []


class TestGetStore:
    """Instance-level lazy creation of the store."""

    def test_store_is_built_once_with_the_configured_base_dir(self, tmp_path):
        """get_store() builds the registered class with config base_dir and returns the same object afterwards."""
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        factory = FlowDefinitionSnapshotStorageFactory(storage_type=FAKE_BACKEND, config={"base_dir": str(tmp_path)})

        store = factory.get_store()

        assert isinstance(store, _FakeSnapshotStore)
        assert store.base_dir == str(tmp_path)
        assert factory.get_store() is store

    def test_base_dir_defaults_to_the_data_path(self, tmp_path, monkeypatch):
        """Without a configured base_dir the store is rooted at get_data_path()."""
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        monkeypatch.setattr(factory_module, "get_data_path", lambda: str(tmp_path / "data"))

        store = FlowDefinitionSnapshotStorageFactory(storage_type=FAKE_BACKEND).get_store()

        assert isinstance(store, _FakeSnapshotStore)
        assert store.base_dir == str(tmp_path / "data")

    def test_unknown_storage_type_lists_the_available_types(self):
        """An unregistered storage type raises DocpipeException naming it and the registered types."""
        FlowDefinitionSnapshotStorageFactory.clear_registry()
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        factory = FlowDefinitionSnapshotStorageFactory(storage_type="nosuch")

        with pytest.raises(DocpipeException) as exc_info:
            factory.get_store()

        assert str(exc_info.value) == (
            f"Unknown flow Definition snapshot store type: 'nosuch'. Available storage types: {FAKE_BACKEND}"
        )

    def test_unknown_storage_type_with_empty_registry_reports_none(self):
        """With nothing registered the error says that no storage type is available."""
        FlowDefinitionSnapshotStorageFactory.clear_registry()

        with pytest.raises(DocpipeException, match=re.escape("Available storage types: none")):
            FlowDefinitionSnapshotStorageFactory(storage_type="filesystem").get_store()


class TestCreateDefaultFactory:
    """create_default_factory() reads the flow_definition_snapshot storage block."""

    def test_configured_storage_type_and_config_are_used(self, tmp_path, monkeypatch):
        """The service-specific storage type and config end up in the store the factory builds."""
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        _write_config(
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            data={
                "flow_definition_snapshot": {
                    "storage": {"type": FAKE_BACKEND, "config": {"base_dir": str(tmp_path / "snaps")}}
                }
            },
        )

        store = FlowDefinitionSnapshotStorageFactory.create_default_factory().get_store()

        assert isinstance(store, _FakeSnapshotStore)
        assert store.base_dir == str(tmp_path / "snaps")

    def test_unregistered_configured_type_is_rejected(self, tmp_path, monkeypatch):
        """A configured type that no store registered raises DocpipeException listing the available types."""
        FlowDefinitionSnapshotStorageFactory.clear_registry()
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        _write_config(
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            data={"flow_definition_snapshot": {"storage": {"type": "nosuch"}}},
        )

        with pytest.raises(DocpipeException) as exc_info:
            FlowDefinitionSnapshotStorageFactory.create_default_factory()

        assert str(exc_info.value) == (
            f"Invalid storage type 'nosuch' for flow definition snapshot storage. Available: {FAKE_BACKEND}"
        )

    def test_unregistered_type_with_empty_registry_reports_none(self, tmp_path, monkeypatch):
        """With nothing registered the default filesystem type is rejected and 'none' is listed."""
        FlowDefinitionSnapshotStorageFactory.clear_registry()
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))

        with pytest.raises(DocpipeException, match=re.escape("Available: none")):
            FlowDefinitionSnapshotStorageFactory.create_default_factory()


class TestModuleSingleton:
    """get_default_factory() and get_flow_definitions_snapshot_storage()."""

    def test_default_factory_is_built_once(self, tmp_path, monkeypatch):
        """Repeated calls return the factory built by the first call."""
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        _write_config(
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            data={"flow_definition_snapshot": {"storage": {"type": FAKE_BACKEND}}},
        )

        assert get_default_factory() is get_default_factory()

    def test_snapshot_storage_comes_from_the_default_factory(self, tmp_path, monkeypatch):
        """get_flow_definitions_snapshot_storage() returns the store of the default factory."""
        FlowDefinitionSnapshotStorageFactory.register(_FakeSnapshotStore)  # type: ignore[arg-type]
        _write_config(
            tmp_path=tmp_path,
            monkeypatch=monkeypatch,
            data={
                "flow_definition_snapshot": {
                    "storage": {"type": FAKE_BACKEND, "config": {"base_dir": str(tmp_path / "snaps")}}
                }
            },
        )

        store = get_flow_definitions_snapshot_storage()

        assert isinstance(store, _FakeSnapshotStore)
        assert store.base_dir == str(tmp_path / "snaps")
        assert get_flow_definitions_snapshot_storage() is store

    def test_factory_built_while_waiting_for_the_lock_is_reused(self, monkeypatch):
        """If another thread builds the factory while this one waits for the lock, that factory is returned."""
        built_by_other_thread = FlowDefinitionSnapshotStorageFactory(storage_type=FAKE_BACKEND)

        class _LockWonByOtherThread:
            """Lock stand-in: the other thread finishes creating the factory before this one gets the lock."""

            def __enter__(self):
                factory_module._default_factory = built_by_other_thread

            def __exit__(self, *exc_info):
                return False

        create = MagicMock(side_effect=AssertionError("a second factory was built"))
        monkeypatch.setattr(factory_module, "_default_factory_lock", _LockWonByOtherThread())
        monkeypatch.setattr(FlowDefinitionSnapshotStorageFactory, "create_default_factory", create)

        assert get_default_factory() is built_by_other_thread
        create.assert_not_called()
