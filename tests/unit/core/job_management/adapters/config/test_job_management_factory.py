# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Tests for JobManagementFactory configuration and store selection.
"""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

import docpipe.core.job_management.adapters.config.job_management_factory as _factory_mod
from docpipe.core.job_management.adapters.config import JobManagementFactory, StorageBackend
from docpipe.core.job_management.adapters.config.job_management_factory import FrameworkType, get_default_factory
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def reset_config_loader():
    """Clear the DocpipeConfigLoader cache before and after each test."""
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


class TestJobManagementFactoryStoreSelection:
    """Test factory store selection logic."""

    def test_inmemory_store_creation(self):
        """Test InMemoryJobStatsStore creation."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
        store = factory.create_job_stats_store()

        assert store is not None
        assert store.__class__.__name__ == "InMemoryJobStatsStore"

    def test_filesystem_store_creation(self):
        """Test JsonJobStatsStore creation."""
        factory = JobManagementFactory(storage_backend=StorageBackend.FILESYSTEM)
        store = factory.create_job_stats_store()

        assert store is not None
        assert store.__class__.__name__ == "JsonJobStatsStore"

    def test_duckdb_store_creation(self):
        """Test DuckDBJobStatsStore creation."""
        factory = JobManagementFactory(storage_backend=StorageBackend.DUCKDB)
        store = factory.create_job_stats_store()

        assert store is not None
        assert store.__class__.__name__ == "DuckDBJobStatsStore"

    @patch("docpipe.core.job_management.adapters.config.job_management_factory.run_migrations")
    @patch("docpipe.core.job_management.adapters.stores.postgres.postgres_job_stats_store.create_session_factory")
    @patch("docpipe.core.job_management.adapters.stores.postgres.postgres_job_stats_store.create_postgres_engine")
    @patch(
        "docpipe.core.job_management.adapters.stores.postgres.postgres_job_stats_store.get_postgres_connection_string"
    )
    def test_postgres_store_creation_with_config(
        self, mock_conn_string, mock_engine, mock_session_factory, mock_run_migrations
    ):
        """Test PostgresJobStatsStore creation with flat config."""
        # Mock successful PostgreSQL setup
        mock_conn_string.return_value = (
            "postgresql+psycopg2://user:pass@localhost:5432/docpipe"  # pragma: allowlist secret
        )
        mock_engine_instance = MagicMock()
        mock_engine.return_value = mock_engine_instance
        mock_session_factory.return_value = MagicMock()

        config = {
            "host": "localhost",
            "port": 5432,
            "database": "docpipe",
            "user": "test_user",
            "password": "test_password",  # pragma: allowlist secret
        }

        factory = JobManagementFactory(storage_backend=StorageBackend.POSTGRES, config=config)
        store = factory.create_job_stats_store()

        assert store is not None
        assert store.__class__.__name__ == "PostgresJobStatsStore"
        mock_conn_string.assert_called_once_with(config=config)
        mock_engine.assert_called_once()
        mock_session_factory.assert_called_once_with(engine=mock_engine_instance)

    def test_postgres_store_creation_without_password_raises_error(self):
        """Test PostgresJobStatsStore creation fails without password."""
        factory = JobManagementFactory(storage_backend=StorageBackend.POSTGRES)

        from docpipe.exceptions.docpipe_exceptions import (
            JobStatsStoreInitializationException,
        )

        with pytest.raises(
            JobStatsStoreInitializationException,
            match="PostgreSQL connection not configured",
        ):
            factory.create_job_stats_store()

    def test_singleton_behavior(self):
        """Test that factory returns same store instance."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)

        store1 = factory.create_job_stats_store()
        store2 = factory.create_job_stats_store()

        assert store1 is store2


class TestCreateDefaultFactory:
    """Tests for JobManagementFactory.create_default_factory()."""

    def test_creates_inmemory_factory_when_no_config(self, *, tmp_path, monkeypatch):
        """Falls back to 'inmemory' storage (nothing persisted) when no config file exists."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.IN_MEMORY

    def test_creates_inmemory_factory_when_config_has_no_storage(self, *, tmp_path, monkeypatch):
        """A config with no job_management storage and no global_storage still defaults to 'inmemory'."""
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump({"job_management": {"framework": {"type": "default"}}}, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.IN_MEMORY

    def test_explicit_filesystem_storage_is_still_honoured(self, *, tmp_path, monkeypatch):
        """The inmemory default applies only when nothing is configured."""
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump({"job_management": {"storage": {"type": "filesystem"}}}, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.FILESYSTEM

    def test_reads_storage_backend_from_service_specific_config(self, *, tmp_path, monkeypatch):
        """Service-specific storage type is used to create the factory."""
        config_data = {
            "job_management": {
                "storage": {"type": "inmemory"},
                "framework": {"type": "default"},
            }
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.IN_MEMORY

    def test_reads_storage_backend_from_global_storage_fallback(self, *, tmp_path, monkeypatch):
        """Falls back to global_storage when no service-specific storage block."""
        config_data = {
            "global_storage": {"type": "inmemory", "config": {}},
            "job_management": {"framework": {"type": "default"}},
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.IN_MEMORY

    def test_reads_framework_type_from_config(self, *, tmp_path, monkeypatch):
        """Framework type from the config file is correctly parsed."""
        config_data = {
            "job_management": {
                "storage": {"type": "inmemory"},
                "framework": {"type": "default"},
            }
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        assert factory.framework_type == FrameworkType.DEFAULT

    def test_raises_value_error_for_invalid_storage_backend(self, *, tmp_path, monkeypatch):
        """Invalid storage backend value raises ValueError."""
        config_data = {
            "job_management": {
                "storage": {"type": "not_a_valid_backend"},
            }
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(ValueError, match="Invalid storage backend 'not_a_valid_backend'"):
            JobManagementFactory.create_default_factory()

    def test_raises_value_error_for_invalid_framework_type(self, *, tmp_path, monkeypatch):
        """Invalid framework type value raises ValueError."""
        config_data = {
            "job_management": {
                "storage": {"type": "inmemory"},
                "framework": {"type": "not_a_valid_framework"},
            }
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(ValueError, match="Invalid framework type"):
            JobManagementFactory.create_default_factory()

    def test_storage_config_stored_in_merged_config(self, *, tmp_path, monkeypatch):
        """Storage config keys are merged flat (top level) into the factory config."""
        config_data = {
            "job_management": {
                "storage": {"type": "inmemory", "config": {"base_dir": "/tmp/custom-jobs", "lock_timeout": 7}},
                "framework": {"type": "default"},
            }
        }
        config_path = tmp_path / "config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        factory = JobManagementFactory.create_default_factory()

        # store factories read these from the top level of self.config
        assert factory.config.get("base_dir") == "/tmp/custom-jobs"
        assert factory.config.get("lock_timeout") == 7
        assert "storage" not in factory.config


class TestGetDefaultFactoryJobManagement:
    """Tests for the module-level get_default_factory() singleton."""

    def test_returns_factory_instance(self, *, tmp_path, monkeypatch):
        """get_default_factory() returns a JobManagementFactory."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))
        monkeypatch.setattr(_factory_mod, "_default_factory", None)

        factory = get_default_factory()

        assert isinstance(factory, JobManagementFactory)

    def test_returns_same_instance_on_repeated_calls(self, *, tmp_path, monkeypatch):
        """get_default_factory() is a singleton — repeated calls return the same object."""
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(tmp_path / "absent.yaml"))
        monkeypatch.setattr(_factory_mod, "_default_factory", None)

        assert get_default_factory() is get_default_factory()


# =======
#     def test_from_environment_invalid_backend_raises_error(self):
#         """Test invalid storage backend raises ValueError."""
#         with patch.dict(os.environ, {"DOCPIPE_STORAGE_BACKEND": "invalid_backend"}):
#             with pytest.raises(ValueError, match="Invalid DOCPIPE_STORAGE_BACKEND"):
#                 JobManagementFactory.from_environment()


class TestJobManagementFactoryInitializeStorage:
    """Tests for initialize_storage() and resolve_worker_env() to boost coverage."""

    def test_initialize_storage_noop_for_non_postgresql(self):
        """initialize_storage does nothing for non-PostgreSQL backends."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
        # Should not raise — just returns immediately
        factory.initialize_storage()

    def test_initialize_storage_skips_when_already_initialized(self):
        """initialize_storage skips if STORAGE_INITIALIZED flag is set."""
        factory = JobManagementFactory(
            storage_backend=StorageBackend.POSTGRES,
            config={"storage_initialized": True},
        )
        factory.initialize_storage()  # should return without calling run_migrations

    @patch("docpipe.core.job_management.adapters.config.job_management_factory.run_migrations")
    @patch("docpipe.core.job_management.adapters.config.job_management_factory.get_postgres_connection_string")
    def test_initialize_storage_skips_migrations_when_no_connection_string(self, mock_conn_str, mock_migrations):
        """initialize_storage exits early when connection string is empty."""
        mock_conn_str.return_value = ""
        factory = JobManagementFactory(storage_backend=StorageBackend.POSTGRES)
        factory.initialize_storage()
        mock_migrations.assert_not_called()

    @patch("docpipe.core.job_management.adapters.config.job_management_factory.run_migrations")
    @patch("docpipe.core.job_management.adapters.config.job_management_factory.get_postgres_connection_string")
    def test_initialize_storage_skips_migrations_when_disabled(self, mock_conn_str, mock_migrations):
        """initialize_storage skips migrations when run_migrations=False."""
        mock_conn_str.return_value = "postgresql://user:pass@localhost/db"  # pragma: allowlist secret
        factory = JobManagementFactory(
            storage_backend=StorageBackend.POSTGRES,
            config={"run_migrations": False},
        )
        factory.initialize_storage()
        mock_migrations.assert_not_called()

    def test_resolve_worker_env_does_not_forward_storage_settings(self):
        """Storage backend and framework are read from the config file by workers, not from env vars."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
        with patch.dict(os.environ, {}, clear=True):
            env = factory.resolve_worker_env()
        assert env == {}

    def test_resolve_worker_env_forwards_enable_custom_operators_when_set(self):
        """The custom-operator switch is forwarded so workers agree with the API."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
        with patch.dict(os.environ, {"DOCPIPE_ENABLE_CUSTOM_OPERATORS": "true"}):
            env = factory.resolve_worker_env()
        assert env["DOCPIPE_ENABLE_CUSTOM_OPERATORS"] == "true"

    def test_resolve_worker_env_omits_enable_custom_operators_when_unset(self):
        """An unset switch is not forwarded, so workers keep the disabled default."""
        factory = JobManagementFactory(storage_backend=StorageBackend.IN_MEMORY)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DOCPIPE_ENABLE_CUSTOM_OPERATORS", None)
            env = factory.resolve_worker_env()
        assert "DOCPIPE_ENABLE_CUSTOM_OPERATORS" not in env


class TestJobManagementFactory:
    def test_resolve_worker_env_filesystem_does_not_forward_base_dir(self, tmp_path):
        """The base_dir stays in the config file; it is not forwarded as an environment variable."""
        factory = JobManagementFactory(
            storage_backend=StorageBackend.FILESYSTEM,
            config={"base_dir": str(tmp_path)},
        )
        with patch.dict(os.environ, {}, clear=True):
            env = factory.resolve_worker_env()
        assert env == {}

    def test_resolve_worker_env_postgres_does_not_forward_connection_settings(self):
        """PostgreSQL settings (including the password) are never copied into worker environment variables."""
        config = {
            "host": "company-db",
            "password": "example-password",  # pragma: allowlist secret
        }
        factory = JobManagementFactory(storage_backend=StorageBackend.POSTGRES, config=config)
        with patch.dict(os.environ, {"DOCPIPE_POSTGRES_HOST": "env-db"}, clear=True):
            env = factory.resolve_worker_env()
        assert env == {}

    def test_duckdb_store_creates_parent_directory(self, tmp_path):
        """The factory resolves database_path and creates its parent directory."""
        db_path = tmp_path / "custom_duckdb_dir" / "job_stats.duckdb"
        assert not db_path.parent.exists()

        factory = JobManagementFactory(
            storage_backend=StorageBackend.DUCKDB,
            config={"database_path": str(db_path)},
        )
        store = factory.create_job_stats_store()

        assert db_path.parent.exists()
        assert db_path.parent.is_dir()
        assert Path(store.database_path) == db_path

    def test_filesystem_store_creates_job_stats_subdirectory(self, tmp_path):
        """The factory appends 'job_stats' to the base_dir and creates that subdirectory."""
        base_dir = tmp_path / "my_custom_base"
        assert not base_dir.exists()

        factory = JobManagementFactory(
            storage_backend=StorageBackend.FILESYSTEM,
            config={"base_dir": str(base_dir)},
        )
        store = factory.create_job_stats_store()

        expected_dir = base_dir / "job_stats"
        assert expected_dir.exists()
        assert expected_dir.is_dir()
        assert store._base_dir == expected_dir

    def test_filesystem_store_ignores_base_dir_environment_variable(self, tmp_path):
        """DOCPIPE_JOB_STATS_BASE_DIR is not read; base_dir comes from the config only."""
        factory = JobManagementFactory(
            storage_backend=StorageBackend.FILESYSTEM,
            config={"base_dir": str(tmp_path / "from_config")},
        )
        with patch.dict(os.environ, {"DOCPIPE_JOB_STATS_BASE_DIR": str(tmp_path / "from_env")}):
            store = factory.create_job_stats_store()
        assert store._base_dir == tmp_path / "from_config" / "job_stats"
        assert not (tmp_path / "from_env").exists()

    @patch("docpipe.core.job_management.adapters.config.job_management_factory.run_migrations")
    @patch("docpipe.core.job_management.adapters.config.job_management_factory.get_postgres_connection_string")
    def test_initialize_storage_skips_migrations_when_disabled(self, mock_conn, mock_migrate):
        """initialize_storage logs skip when run_migrations=False."""
        mock_conn.return_value = "postgresql://user:pass@host/db"  # pragma: allowlist secret
        factory = JobManagementFactory(
            storage_backend=StorageBackend.POSTGRES,
            config={"run_migrations": False},
        )
        factory.initialize_storage()
        mock_migrate.assert_not_called()
        assert factory.config.get("storage_initialized") is True

    @pytest.mark.parametrize("storage_type", ["POSTGRES", "postgres"])
    def test_create_default_factory_accepts_any_case_for_postgres(self, tmp_path, monkeypatch, storage_type):
        config_path = tmp_path / "config.yaml"
        config_path.write_text(yaml.safe_dump({"job_management": {"storage": {"type": storage_type, "config": {}}}}))
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        DocpipeConfigLoader.reset()

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.POSTGRES
        assert factory.storage_backend.value == storage_type.lower()

    def test_create_default_factory_postgres_flat_config(self, tmp_path, monkeypatch):
        """job_management.storage.config uses flat connection settings."""
        config_path = tmp_path / "config.yaml"
        config_data = {
            "job_management": {
                "storage": {
                    "type": "postgres",
                    "config": {
                        "host": "db-host",
                        "database": "mydb",
                    },
                },
            }
        }
        config_path.write_text(yaml.safe_dump(config_data))
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        DocpipeConfigLoader.reset()

        factory = JobManagementFactory.create_default_factory()

        assert factory.storage_backend == StorageBackend.POSTGRES
        assert factory.config.get("host") == "db-host"
        assert factory.config.get("database") == "mydb"
