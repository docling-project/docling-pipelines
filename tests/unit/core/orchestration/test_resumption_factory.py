# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ResumptionFactory and registration decorators."""

from pathlib import Path

import pytest
import yaml

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.models.session_info import create_session_info, session_info_var
from docpipe.core.orchestration.adapters.resumption_factory import (
    ResumptionFactory,
    create_resumption_service,
    register_resumption_record_repository,
    register_resumption_table_repository,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.storage.duck_db.duckdb_key_value_storage import DuckDBKeyValueStorage
from docpipe.storage.file_system.key_value_file_system_storage import KeyValueFileSystemStorage
from docpipe.storage.file_system.table_file_system_storage import TableFileSystemStorage
from docpipe.storage.interfaces.key_value_storage_port import KeyValueStoragePort
from docpipe.storage.interfaces.table_storage_port import TableStoragePort
from docpipe.utils.infrastructure.config_utils import DocpipeConfigLoader


@pytest.fixture(autouse=True)
def restore_registries():
    """Restore ResumptionFactory registries and reset DocpipeConfigLoader after each test."""
    DocpipeConfigLoader.reset()
    orig_records = dict(ResumptionFactory._record_repositories)
    orig_tables = dict(ResumptionFactory._table_repositories)
    yield
    session_info_var.set(None)
    DocpipeConfigLoader.reset()
    ResumptionFactory._record_repositories.clear()
    ResumptionFactory._record_repositories.update(orig_records)
    ResumptionFactory._table_repositories.clear()
    ResumptionFactory._table_repositories.update(orig_tables)


class _MockKeyValueStore(KeyValueStoragePort):
    STORE_BACKEND = "mock_kv"

    def __init__(self, *, base_dir: str = ""):
        self.base_dir = base_dir

    def save_record(self, *, collection: str, key: str, data: dict):
        pass

    def get_record(self, *, collection: str, key: str):
        return None

    def list_records(self, *, collection: str, filters: dict | None = None):
        return []

    def delete_record(self, *, collection: str, key: str):
        return True

    def collection_exists(self, *, collection: str) -> bool:
        return False

    def record_exists(self, *, collection: str, key: str):
        return False


class _MockTableStore(TableStoragePort):
    STORE_BACKEND = "mock_table"

    def __init__(self, *, base_dir: str = ""):
        self.base_dir = base_dir

    def create_table(self, *, table_name: str, schema):
        pass

    def upsert_data(self, *, table_name: str, data):
        pass

    def read_data(self, *, table_name: str, limit=None, offset=None):
        raise KeyError(table_name)

    def delete_table(self, *, table_name: str):
        return True

    def table_exists(self, *, table_name: str):
        return False

    def get_row_count(self, *, table_name: str):
        return 0

    def execute_query(self, *, query: str, params=None):
        return None


class TestResumptionFactoryRegistration:
    def test_default_file_based_repositories_registered(self):
        """KeyValueFileSystemStorage, DuckDBKeyValueStorage, and TableFileSystemStorage are registered by default."""
        assert "filesystem" in ResumptionFactory.list_record_repositories()
        assert "duckdb" in ResumptionFactory.list_record_repositories()
        assert "filesystem" in ResumptionFactory.list_table_repositories()
        assert ResumptionFactory._record_repositories["filesystem"] is KeyValueFileSystemStorage
        assert ResumptionFactory._record_repositories["duckdb"] is DuckDBKeyValueStorage
        assert ResumptionFactory._table_repositories["filesystem"] is TableFileSystemStorage

    def test_register_record_repository(self):
        ResumptionFactory.register_resumption_record_repository(_MockKeyValueStore)
        assert "mock_kv" in ResumptionFactory.list_record_repositories()
        assert ResumptionFactory._record_repositories["mock_kv"] is _MockKeyValueStore

    def test_register_table_repository(self):
        ResumptionFactory.register_resumption_table_repository(_MockTableStore)
        assert "mock_table" in ResumptionFactory.list_table_repositories()
        assert ResumptionFactory._table_repositories["mock_table"] is _MockTableStore

    def test_decorator_register_record_repository(self):
        @register_resumption_record_repository
        class CustomKV(KeyValueStoragePort):
            STORE_BACKEND = "custom_kv"

            def __init__(self, *, base_dir: str = ""):
                self.base_dir = base_dir

            def save_record(self, *, collection: str, key: str, data: dict):
                pass

            def get_record(self, *, collection: str, key: str):
                return None

            def list_records(self, *, collection: str, filters: dict | None = None):
                return []

            def delete_record(self, *, collection: str, key: str):
                return True

            def collection_exists(self, *, collection: str) -> bool:
                return False

            def record_exists(self, *, collection: str, key: str):
                return False

        assert "custom_kv" in ResumptionFactory.list_record_repositories()

    def test_decorator_register_table_repository(self):
        @register_resumption_table_repository
        class CustomTable(TableStoragePort):
            STORE_BACKEND = "custom_tbl"

            def __init__(self, *, base_dir: str = ""):
                self.base_dir = base_dir

            def create_table(self, *, table_name: str, schema):
                pass

            def upsert_data(self, *, table_name: str, data):
                pass

            def read_data(self, *, table_name: str, limit=None, offset=None):
                raise KeyError(table_name)

            def delete_table(self, *, table_name: str):
                return True

            def table_exists(self, *, table_name: str):
                return False

            def get_row_count(self, *, table_name: str):
                return 0

            def execute_query(self, *, query: str, params=None):
                return None

        assert "custom_tbl" in ResumptionFactory.list_table_repositories()

    def test_register_record_repository_missing_backend_raises_type_error(self):
        class NoBackendKV:
            pass

        with pytest.raises(TypeError, match="must define STORE_BACKEND or STORAGE_BACKEND"):
            ResumptionFactory.register_resumption_record_repository(NoBackendKV)  # type: ignore

    def test_register_table_repository_missing_backend_raises_type_error(self):
        class NoBackendTable:
            pass

        with pytest.raises(TypeError, match="must define STORE_BACKEND or STORAGE_BACKEND"):
            ResumptionFactory.register_resumption_table_repository(NoBackendTable)  # type: ignore


class TestResumptionFactoryCreate:
    def test_create_record_repository_default(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        config_path.write_text("resumption:\n  record_repository:\n    type: filesystem\n    config: {}\n")
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        repo = ResumptionFactory.create_record_repository()
        assert isinstance(repo, KeyValueFileSystemStorage)
        assert repo.base_dir == tmp_path

    def test_create_table_repository_default(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        config_path.write_text("resumption:\n  table_repository:\n    type: filesystem\n    config: {}\n")
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        repo = ResumptionFactory.create_table_repository()
        assert isinstance(repo, TableFileSystemStorage)
        assert repo.base_dir == tmp_path

    def test_create_table_repository_with_base_dir_raises(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(
                {"resumption": {"table_repository": {"type": "filesystem", "config": {"base_dir": str(tmp_path)}}}}, f
            )
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(DocpipeException, match="base_dir is not supported"):
            ResumptionFactory.create_table_repository()

    def test_create_resumption_service_with_table_base_dir_raises(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(
                {"resumption": {"table_repository": {"type": "filesystem", "config": {"base_dir": str(tmp_path)}}}}, f
            )
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(DocpipeException, match="base_dir is not supported"):
            create_resumption_service(
                config={
                    DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION: True,
                    DocpipeConstants.DATA_STORAGE_TYPE: "local",
                }
            )

    def test_create_table_repository_unknown_type_raises(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump({"resumption": {"table_repository": {"type": "unknown_table"}}}, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(DocpipeException, match="Unknown resumption table repository type"):
            ResumptionFactory.create_table_repository()

    def test_create_record_repository_unknown_type_raises(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump({"resumption": {"record_repository": {"type": "unknown_record"}}}, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))

        with pytest.raises(DocpipeException, match="Unknown resumption record repository type"):
            ResumptionFactory.create_record_repository()

    def test_create_repositories_from_config_yaml(self, tmp_path, monkeypatch):
        config_data = {
            "resumption": {
                "record_repository": {
                    "type": "mock_kv",
                    "config": {"base_dir": str(tmp_path / "rec_dir")},
                },
                "table_repository": {"type": "mock_table", "config": {}},
            }
        }
        config_path = tmp_path / "docling-pipelines-config.yaml"
        with Path(config_path).open("w") as f:
            yaml.dump(config_data, f)
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))

        ResumptionFactory.register_resumption_record_repository(_MockKeyValueStore)
        ResumptionFactory.register_resumption_table_repository(_MockTableStore)

        rec_repo = ResumptionFactory.create_record_repository()
        tbl_repo = ResumptionFactory.create_table_repository()

        assert isinstance(rec_repo, _MockKeyValueStore)
        assert rec_repo.base_dir == str(tmp_path / "rec_dir")
        assert isinstance(tbl_repo, _MockTableStore)
        assert tbl_repo.base_dir == str(tmp_path / "data")

    def test_create_resumption_service_with_factory(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        create_session_info(job_id="job_id1")
        service = create_resumption_service(
            config={DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION: True, DocpipeConstants.DATA_STORAGE_TYPE: "local"}
        )
        assert service is not None
        assert isinstance(service._record_storage, KeyValueFileSystemStorage)
        assert isinstance(service._table_storage, TableFileSystemStorage)

    def test_create_record_repository_duckdb_default_path(self, tmp_path, monkeypatch):
        config_path = tmp_path / "docling-pipelines-config.yaml"
        config_path.write_text("resumption:\n  record_repository:\n    type: duckdb\n    config: {}\n")
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        repo = ResumptionFactory.create_record_repository()
        assert isinstance(repo, DuckDBKeyValueStorage)
        assert repo.database_path == str(tmp_path / "duckdb" / "resumption.duckdb")

    def test_create_record_repository_duckdb_custom_path(self, tmp_path, monkeypatch):
        custom_db = tmp_path / "custom_resumption.duckdb"
        config_path = tmp_path / "docling-pipelines-config.yaml"
        config_path.write_text(
            f"resumption:\n  record_repository:\n    type: duckdb\n    config:\n      database_path: {custom_db}\n"
        )
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        repo = ResumptionFactory.create_record_repository()
        assert isinstance(repo, DuckDBKeyValueStorage)
        assert repo.database_path == str(custom_db)

    def test_create_resumption_service_duckdb_batched_read_write(self, tmp_path, monkeypatch):
        import pyarrow as pa

        from docpipe.core.orchestration.application.services.resumption_service import ResumptionDecision

        custom_db = tmp_path / "test_resumption.duckdb"
        config_path = tmp_path / "docling-pipelines-config.yaml"
        config_path.write_text(
            f"resumption:\n  record_repository:\n    type: duckdb\n    config:\n      database_path: {custom_db}\n"
        )
        monkeypatch.setenv("DOCPIPE_CONFIG_PATH", str(config_path))
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        create_session_info(job_id="job_duckdb_test", job_run_id="run_1")

        service = create_resumption_service(
            config={
                DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION: True,
                DocpipeConstants.DATA_STORAGE_TYPE: "local",
                DocpipeConstants.MAX_RETRY_ATTEMPTS: 3,
            }
        )
        assert service is not None
        assert isinstance(service._record_storage, DuckDBKeyValueStorage)

        # Batch write failures
        input_table = pa.table(
            {
                "id": ["d1", "d2", "d3"],
                "name": ["d1.pdf", "d2.pdf", "d3.pdf"],
                "modified_time": pa.array([100, 100, 100], type=pa.int64()),
                "content": ["c1", "c2", "c3"],
            }
        )
        records = service.record_failures(
            node_id="chunker_node",
            node_name="chunker",
            input_table=input_table,
            failures=[
                {"doc_id": "d1", "doc_name": "d1.pdf", "reason": "err1"},
                {"doc_id": "d2", "doc_name": "d2.pdf", "reason": "err2"},
            ],
            batch_num=1,
        )
        assert len(records) == 2

        # Batch read and classify
        decisions = service.classify_batch(
            items=[
                {"doc_id": "d1", "modified_time": 100},
                {"doc_id": "d2", "modified_time": 100},
                {"doc_id": "d3", "modified_time": 100},
            ]
        )
        assert decisions[0][0] == ResumptionDecision.DEFER
        assert decisions[1][0] == ResumptionDecision.DEFER
        assert decisions[2][0] == ResumptionDecision.FRESH

        # Verify batched _get_records
        fetched = service._get_records(doc_ids=["d1", "d2", "d3"])
        assert "d1" in fetched and fetched["d1"].failed_nodes[0].error_message == "err1"
        assert "d2" in fetched and fetched["d2"].failed_nodes[0].error_message == "err2"
        assert "d3" not in fetched


class TestSaveAndReadBack:
    """Node outputs saved through the executor are read back through the service the factory creates."""

    @staticmethod
    def _save_through_executor(*, params: dict, node_name: str, doc_ids: list[str]) -> None:
        # Imported here: the executor module imports the factory module at load time
        from unittest.mock import Mock

        import pyarrow as pa

        from docpipe.core.orchestration.abstract_operator_executor import AbstractOperatorExecutor

        class _Executor(AbstractOperatorExecutor):
            def get_operator(self):
                return Mock()

        executor = _Executor(name=node_name, operator="chunker", params=params, job_stats_service=None)
        executor.create_data_accesses([pa.table({"id": doc_ids, "name": [f"{d}.pdf" for d in doc_ids]})])

    @staticmethod
    def _read_back(*, config: dict, doc_ids: list[str], batch_num: int | None):
        service = create_resumption_service(config=config)
        assert service is not None
        entry = {"job_run_id": "run-failed", "source_node_name": "chunker", "source_output_index": 0}
        entries = [{**entry, "doc_id": d, "batch_num": batch_num} for d in doc_ids]
        merged, injected, unavailable = service.inject_saved_rows(table=None, entries=entries)
        return merged, injected, unavailable

    @pytest.mark.parametrize("batch_num", [None, 2])
    def test_default_output_folder(self, tmp_path, monkeypatch, batch_num):
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path))
        create_session_info(job_id="job-1")
        params = {
            DocpipeConstants.JOB_ID: "job-1",
            DocpipeConstants.JOB_RUN_ID: "run-failed",
            DocpipeConstants.DATA_STORAGE_TYPE: "local",
            DocpipeConstants.BATCH_NUM: batch_num,
        }
        self._save_through_executor(params=params, node_name="chunker", doc_ids=["d1", "d2"])

        merged, injected, unavailable = self._read_back(
            config={
                DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION: True,
                DocpipeConstants.DATA_STORAGE_TYPE: "local",
                DocpipeConstants.JOB_ID: "job-1",
                DocpipeConstants.JOB_RUN_ID: "run-current",
            },
            doc_ids=["d1"],
            batch_num=batch_num,
        )

        assert (sorted(merged.column("id").to_pylist()), injected, unavailable) == (["d1"], ["d1"], [])

    def test_custom_output_folder(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))
        create_session_info(job_id="job-1")
        output_folder = tmp_path / "mnt_out"
        local_config = {"output_folder": str(output_folder)}
        params = {
            DocpipeConstants.JOB_ID: "job-1",
            DocpipeConstants.JOB_RUN_ID: "run-failed",
            DocpipeConstants.DATA_STORAGE_TYPE: "local",
            "data_local_config": dict(local_config),
        }
        self._save_through_executor(params=params, node_name="chunker", doc_ids=["d1"])

        merged, injected, unavailable = self._read_back(
            config={
                DocpipeConstants.ENABLE_FAILED_DOC_RESUMPTION: True,
                DocpipeConstants.DATA_STORAGE_TYPE: "local",
                DocpipeConstants.JOB_ID: "job-1",
                DocpipeConstants.JOB_RUN_ID: "run-current",
                "data_local_config": dict(local_config),
            },
            doc_ids=["d1"],
            batch_num=None,
        )

        assert (merged.column("id").to_pylist(), injected, unavailable) == (["d1"], ["d1"], [])
