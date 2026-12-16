# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the IncrementalMetadataFactory registry, base_dir handling and the process-wide singleton."""

import logging
import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

import docpipe.core.incremental_metadata.adapters.config.incremental_metadata_factory as _factory_mod
from docpipe.core.incremental_metadata.adapters.config.incremental_metadata_factory import (
    IncrementalMetadataFactory,
    get_default_factory,
    get_incremental_update_service,
    register_incremental_update_store,
    set_default_factory,
)
from docpipe.core.incremental_metadata.adapters.stores.filesystem import FilesystemIncrementalMetadataStore
from docpipe.core.incremental_metadata.domain import IncrementalMetadataStore
from docpipe.core.incremental_metadata.domain.models import IncrementalMetadataRecord
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


class _FirstDummyStore(FilesystemIncrementalMetadataStore):
    """Filesystem store registered under a test-only backend name."""

    STORE_BACKEND = "dummy"


class _SecondDummyStore(FilesystemIncrementalMetadataStore):
    """Second store class registered under the same test-only backend name."""

    STORE_BACKEND = "dummy"


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    """Give each test its own copy of the backend registry, no singleton factory and a fresh config cache."""
    monkeypatch.setattr(IncrementalMetadataFactory, "_stores", dict(IncrementalMetadataFactory._stores))
    monkeypatch.setattr(_factory_mod, "_default_factory", None)
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


@pytest.fixture
def docpipe_logs_propagate(monkeypatch):
    """Let caplog see records of the "docpipe" logger tree, which setup_logging() detaches from the root."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)


def _write_config(tmp_path: Path, monkeypatch, storage: dict[str, Any]) -> None:
    """Write an incremental_metadata storage block to a YAML file and point DOCPIPE_CONFIG_PATH at it."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({"incremental_metadata": {"storage": storage}}), encoding="utf-8")
    monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))


class TestRegistry:
    """Tests for register(), clear_registry() and the register_incremental_update_store decorator."""

    def test_register_without_store_backend_raises_type_error(self):
        """A class without a STORE_BACKEND attribute is rejected with a TypeError naming the class."""
        no_backend = cast("type[IncrementalMetadataStore]", type("NoBackendStore", (), {}))

        with pytest.raises(TypeError, match=re.escape("Store class NoBackendStore must define STORE_BACKEND")):
            register_incremental_update_store(no_backend)

        assert "NoBackendStore" not in IncrementalMetadataFactory.list_backends()

    def test_registering_a_backend_twice_warns_and_the_last_class_wins(
        self, *, tmp_path, caplog, docpipe_logs_propagate
    ):
        """Re-registering a backend name logs an overwrite warning and get_store() builds the newer class."""
        assert register_incremental_update_store(_FirstDummyStore) is _FirstDummyStore
        with caplog.at_level(logging.WARNING, logger=_factory_mod.logger.name):
            register_incremental_update_store(_SecondDummyStore)

        store = IncrementalMetadataFactory(storage_type="dummy", config={"base_dir": str(tmp_path)}).get_store()

        assert type(store) is _SecondDummyStore
        assert IncrementalMetadataFactory.list_backends().count("dummy") == 1
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert warnings == ["Store backend 'dummy' is already registered. Overwriting."]

    def test_first_registration_does_not_warn(self, *, caplog, docpipe_logs_propagate):
        """Registering a new backend name logs no warning."""
        with caplog.at_level(logging.WARNING, logger=_factory_mod.logger.name):
            register_incremental_update_store(_FirstDummyStore)

        assert "dummy" in IncrementalMetadataFactory.list_backends()
        assert not [r for r in caplog.records if r.levelno == logging.WARNING]

    def test_clear_registry_removes_all_backends(self):
        """After clear_registry() no backend is listed and get_store() reports that none are available."""
        IncrementalMetadataFactory.clear_registry()

        assert IncrementalMetadataFactory.list_backends() == []
        with pytest.raises(DocpipeException, match=re.escape("Available backends: none")):
            IncrementalMetadataFactory(storage_type="filesystem").get_store()


class TestFilesystemBaseDir:
    """Tests for how get_store() treats an unset filesystem base_dir."""

    def test_null_base_dir_falls_back_to_the_data_path(self, *, tmp_path, monkeypatch):
        """base_dir=None is passed through unresolved, so the store writes below DOCPIPE_DATA_PATH."""
        data_path = tmp_path / "data"
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(data_path))
        factory = IncrementalMetadataFactory(storage_type="filesystem", config={"base_dir": None})

        store = factory.get_store()
        store.upsert_records(
            job_id="job-1",
            job_run_id="run-1",
            records=[IncrementalMetadataRecord(job_id="job-1", doc_id="doc-1", modified_time=1, job_run_id="run-1")],
        )

        assert (data_path / "job-1" / "inc_update_metadata" / "inc_update_metadata.parquet").is_file()
        assert store.get_processed_docs(job_id="job-1") == {"doc-1": {"modified_time": 1, "job_run_id": "run-1"}}


class TestCreateDefaultFactoryStorageType:
    """Tests for create_default_factory() with a storage type that is not a string."""

    def test_non_string_storage_type_is_rejected(self, *, tmp_path, monkeypatch):
        """A numeric YAML type is not lower-cased and is rejected as an invalid storage type."""
        _write_config(tmp_path, monkeypatch, {"type": 123})

        with pytest.raises(DocpipeException, match=re.escape("Invalid storage type '123' for incremental metadata")):
            IncrementalMetadataFactory.create_default_factory()


class TestDefaultFactorySingleton:
    """Tests for get_default_factory(), set_default_factory() and get_incremental_update_service()."""

    def test_set_default_factory_installs_the_given_factory(self, *, tmp_path, monkeypatch):
        """After set_default_factory() both accessors use the installed factory instead of building one."""

        def _must_not_build() -> IncrementalMetadataFactory:
            raise AssertionError("create_default_factory() must not be called")

        monkeypatch.setattr(IncrementalMetadataFactory, "create_default_factory", _must_not_build)
        factory = IncrementalMetadataFactory(storage_type="filesystem", config={"base_dir": str(tmp_path)})

        set_default_factory(factory)

        assert get_default_factory() is factory
        assert get_incremental_update_service() is factory.get_service()

    def test_factory_installed_while_waiting_for_the_lock_is_kept(self, *, tmp_path, monkeypatch):
        """If another thread installs a factory while this one waits for the lock, that factory is returned."""
        winner = IncrementalMetadataFactory(storage_type="filesystem", config={"base_dir": str(tmp_path)})

        class _LockWonByAnotherThread:
            """Lock double whose acquisition happens after another thread already created the factory."""

            def __enter__(self) -> None:
                _factory_mod._default_factory = winner

            def __exit__(self, *exc_info: object) -> None:
                return None

        def _must_not_build() -> IncrementalMetadataFactory:
            raise AssertionError("create_default_factory() must not be called")

        monkeypatch.setattr(_factory_mod, "_default_factory_lock", _LockWonByAnotherThread())
        monkeypatch.setattr(IncrementalMetadataFactory, "create_default_factory", _must_not_build)

        assert get_default_factory() is winner
