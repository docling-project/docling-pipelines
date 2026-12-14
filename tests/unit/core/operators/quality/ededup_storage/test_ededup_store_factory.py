# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""EdedupStoreFactory: custom providers, the built-in PostgreSQL store, nested config merging, process default."""

import re
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import yaml

from docpipe.core.operators.quality.ededup_storage import factory as factory_module
from docpipe.core.operators.quality.ededup_storage.adapters import postgres_store
from docpipe.core.operators.quality.ededup_storage.adapters.filesystem_store import FilesystemEdedupStore
from docpipe.core.operators.quality.ededup_storage.adapters.postgres_store import PostgresEdedupStore
from docpipe.core.operators.quality.ededup_storage.factory import EdedupStoreFactory, get_default_ededup_factory
from docpipe.core.operators.quality.ededup_storage.ports.ededup_store import EdedupStore
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class RecordingStore(EdedupStore):
    """Custom store that keeps the config it was built with."""

    def __init__(self, *, config: dict[str, Any]) -> None:
        self.config = config

    def check_and_register_hashes(
        self, *, job_id: str, node_id: str, job_run_id: str, records: dict[str, str]
    ) -> set[str]:
        """Accept every hash; the tests only look at how the store was built."""
        return set(records)


@pytest.fixture
def isolated_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the test an empty provider registry, restored afterwards."""
    monkeypatch.setattr(EdedupStoreFactory, "_providers", {})


@pytest.fixture
def no_default_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start without a process default factory and restore the previous one afterwards."""
    monkeypatch.setattr(factory_module, "_default_ededup_factory", None)


def _write_config(*, path: Path, document: dict[str, Any]) -> Path:
    """Write ``document`` as YAML to ``path`` and return the path."""
    path.write_text(yaml.safe_dump(document))
    return path


@pytest.mark.usefixtures("isolated_providers")
class TestRegister:
    """register() adds a custom store under the exact backend name."""

    def test_registered_backend_builds_the_custom_store_with_the_factory_config(self) -> None:
        """The factory builds the registered class once, passing its own config."""
        EdedupStoreFactory.register(backend="memory", store_class=RecordingStore)
        factory = EdedupStoreFactory(backend="memory", config={"capacity": 10})

        store = factory.get_store()

        assert isinstance(store, RecordingStore)
        assert store.config == {"capacity": 10}
        assert factory.get_store() is store

    def test_registered_provider_replaces_a_built_in_backend(self, tmp_path: Path) -> None:
        """A provider registered as "filesystem" is used instead of the built-in filesystem store."""
        EdedupStoreFactory.register(backend="filesystem", store_class=RecordingStore)

        store = EdedupStoreFactory(backend="filesystem", config={"base_dir": str(tmp_path)}).get_store()

        assert isinstance(store, RecordingStore)
        assert not isinstance(store, FilesystemEdedupStore)

    def test_registered_name_is_matched_case_sensitively(self) -> None:
        """A provider registered as "Memory" is not selected by "memory", which is then an unknown backend."""
        EdedupStoreFactory.register(backend="Memory", store_class=RecordingStore)

        with pytest.raises(DocpipeException, match=re.escape("Invalid storage backend 'memory' for ededup")):
            EdedupStoreFactory(backend="memory")


@pytest.mark.usefixtures("isolated_providers")
class TestPostgresBackend:
    """The built-in postgres backend builds a PostgresEdedupStore from the factory config."""

    def test_postgres_store_connects_with_the_factory_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """get_store() returns a PostgresEdedupStore whose engine is created from the factory's connection keys."""
        engine = MagicMock()
        engine.dialect.identifier_preparer.quote_schema.return_value = '"factory_schema"'
        created: list[tuple[str, dict[str, Any]]] = []

        def fake_create_engine(*, connection_string: str, config: dict[str, Any]) -> MagicMock:
            created.append((connection_string, config))
            return engine

        monkeypatch.setattr(postgres_store, "create_postgres_engine", fake_create_engine)
        config = {
            "host": "db.example",
            "port": 5433,
            "database": "dedup",
            "user": "dedup_user",
            "password": "test-pass",  # pragma: allowlist secret
            "schema": "factory_schema",
        }
        expected_url = "postgresql+psycopg2://dedup_user:test-pass@db.example:5433/dedup"  # pragma: allowlist secret

        store = EdedupStoreFactory(backend="postgres", config=config).get_store()
        assert isinstance(store, PostgresEdedupStore)
        try:
            assert created == [(expected_url, config)]
        finally:
            store.close()


class TestNestedConfigMerge:
    """ededup.storage.config is merged over global_storage.config, recursively for nested mappings."""

    @pytest.mark.parametrize(
        ("shared", "override", "expected"),
        [
            pytest.param(
                {"pool": {"size": 5, "timeout": 30}},
                {"pool": {"size": 2}},
                {"pool": {"size": 2, "timeout": 30}},
                id="nested-mappings-merge",
            ),
            pytest.param(
                {"pool": {"options": {"a": 1, "b": 2}}},
                {"pool": {"options": {"b": 3}}},
                {"pool": {"options": {"a": 1, "b": 3}}},
                id="merge-recurses-at-every-level",
            ),
            pytest.param({"pool": {"size": 5}}, {"pool": 4}, {"pool": 4}, id="scalar-override-replaces-mapping"),
            pytest.param(
                {"pool": 4}, {"pool": {"size": 2}}, {"pool": {"size": 2}}, id="mapping-override-replaces-scalar"
            ),
        ],
    )
    def test_override_is_merged_into_shared_defaults(
        self, tmp_path: Path, shared: dict[str, Any], override: dict[str, Any], expected: dict[str, Any]
    ) -> None:
        """Keys only in global_storage.config survive; overlapping nested mappings merge, other values are replaced."""
        path = _write_config(
            path=tmp_path / "config.yaml",
            document={
                "global_storage": {"type": "postgres", "config": {"host": "shared", **shared}},
                "ededup": {"storage": {"config": override}},
            },
        )

        selected = EdedupStoreFactory.from_config_file(str(path))

        assert selected.backend == "postgres"
        assert selected.config == {"host": "shared", **expected}


_WAIT_TIMEOUT_SECONDS = 10


class _ObservedLock:
    """Real lock that signals when a second caller starts waiting for it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries = 0
        self.second_caller_waiting = threading.Event()

    def __enter__(self) -> "_ObservedLock":
        self._entries += 1
        if self._entries == 2:
            self.second_caller_waiting.set()
        self._lock.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()


@pytest.mark.usefixtures("no_default_factory")
class TestDefaultFactory:
    """get_default_ededup_factory() builds the process default once from DOCPIPE_CONFIG_PATH."""

    def test_default_factory_is_built_once_and_reused(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """The first call reads the config file; later calls return the same factory even after the file changes."""
        path = _write_config(
            path=tmp_path / "config.yaml",
            document={"ededup": {"storage": {"type": "filesystem", "config": {"base_dir": str(tmp_path)}}}},
        )
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(path))

        first = get_default_ededup_factory()
        _write_config(path=path, document={"ededup": {"storage": {"type": "postgres"}}})
        second = get_default_ededup_factory()

        assert second is first
        assert first.backend == "filesystem"
        assert first.config == {"base_dir": str(tmp_path)}

    def test_caller_waiting_for_the_lock_gets_the_factory_built_meanwhile(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A second caller that waits for the lock while the first builds the factory gets that factory; one build."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "missing.yaml"))
        lock = _ObservedLock()
        monkeypatch.setattr(factory_module, "_default_lock", lock)
        builds: list[EdedupStoreFactory] = []
        second_result: list[EdedupStoreFactory] = []
        second_caller = threading.Thread(target=lambda: second_result.append(get_default_ededup_factory()))
        original = EdedupStoreFactory.from_default_sources.__func__  # type: ignore[attr-defined]

        def build_while_second_caller_waits(cls: type[EdedupStoreFactory]) -> EdedupStoreFactory:
            second_caller.start()
            assert lock.second_caller_waiting.wait(timeout=_WAIT_TIMEOUT_SECONDS)
            built = original(cls)
            builds.append(built)
            return built

        monkeypatch.setattr(EdedupStoreFactory, "from_default_sources", classmethod(build_while_second_caller_waits))

        first = get_default_ededup_factory()
        second_caller.join(timeout=_WAIT_TIMEOUT_SECONDS)

        assert not second_caller.is_alive()
        assert builds == [first]
        assert second_result == [first]
        assert first.backend == "filesystem"
