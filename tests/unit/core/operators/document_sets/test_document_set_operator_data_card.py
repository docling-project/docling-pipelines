# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Data card recording inside DocumentSetOperator.transform().

Each test uses its own DuckDB file under tmp_path and reads the card back through the same
repository the operator wrote to.
"""

from typing import Any

import pyarrow as pa
import pytest

from docpipe.core.assets.common.factories.asset_repository_factory import AssetRepositoryFactory
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.constants.constants import ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.document_sets.document_set_operator import DocumentSetOperator
from docpipe.exceptions.docpipe_exceptions import FlowExecutionFailedException
from docpipe.utils.infrastructure import DocpipeConfigLoader

STATUS_KEY = OperatorConstants.DocumentSet.META_DATA_CARD_STATUS
ERROR_KEY = OperatorConstants.DocumentSet.META_DATA_CARD_ERROR
NODE_ID = "node_store"
_FACTORY_PATH = "docpipe.core.job_management.adapters.config.job_management_factory.get_default_factory"


@pytest.fixture(autouse=True)
def reset_config_loader():
    DocpipeConfigLoader.reset()
    yield
    DocpipeConfigLoader.reset()


class _NoStatsService:
    @staticmethod
    def get_job_run_stats(*, job_run_id):
        return None


class _FactoryStub:
    def __init__(self, service) -> None:
        self._service = service

    def create_job_stats_service(self):
        return self._service


@pytest.fixture(autouse=True)
def no_job_stats(monkeypatch):
    """Keep the tests away from the real job stats store."""
    monkeypatch.setattr(_FACTORY_PATH, lambda: _FactoryStub(_NoStatsService()))


@pytest.fixture
def database_path(tmp_path) -> str:
    return str(tmp_path / "sets.duckdb")


@pytest.fixture
def table() -> pa.Table:
    return pa.table(
        {
            "id": ["doc1", "doc2", "doc3"],
            "name": ["Document 1", "Document 2", "Document 3"],
            "content": ["Content 1", "Content 2", "Content 3"],
            "size": [100, 200, 300],
            "pages_processed": [1, 2, 3],
        }
    )


def _flow_definition() -> dict[str, Any]:
    return {
        "name": "card-flow",
        "dag": [
            {
                "id": "node_ingest",
                "name": "Ingest",
                "operator": "ingest_source",
                "config": {"provider": "filesystem", "provider_config": {"paths": ["./docs"]}},
                "input_edges": [],
            },
            {
                "id": "node_chunk",
                "name": "Chunk",
                "operator": "chunker",
                "config": {"chunk_size": 512},
                "input_edges": [{"node_id_ref": "node_ingest"}],
            },
            {
                "id": NODE_ID,
                "name": "Store",
                "operator": "document_set",
                "config": {},
                "input_edges": [{"node_id_ref": "node_chunk"}],
            },
        ],
    }


def _config(database_path: str, **overrides: Any) -> dict[str, Any]:
    config: dict[str, Any] = {
        "document_set_name": "Card Set",
        "database_path": database_path,
        "id": NODE_ID,
        "job_id": "job-1",
        "job_run_id": "run-1",
        "flow_id": "flow-1",
        "flow_definition": _flow_definition(),
    }
    config.update(overrides)
    return config


def _repository(database_path: str):
    return AssetRepositoryFactory.create_repository(
        asset_type=DocumentSet,
        config_override={OperatorConstants.DocumentSet.DATABASE_PATH: database_path},
    )


def _card(database_path: str, document_set_id: str) -> DataCard:
    return DataCardService(repository=_repository(database_path)).get_card(document_set_id=document_set_id)


def _runs(card: DataCard) -> list:
    return [run for flow in card.flows for job in flow.details.jobs for run in job.runs]


class TestRecording:
    def test_first_run_records_one_flow_job_run(self, database_path, table):
        _, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        assert metadata[STATUS_KEY] == "recorded"
        assert ERROR_KEY not in metadata
        card = _card(database_path, metadata["document_set_id"])
        assert len(card.flows) == 1
        flow = card.flows[0]
        assert flow.details.id == "flow-1"
        assert flow.details.name == "card-flow"
        assert [job.id for job in flow.details.jobs] == ["job-1"]
        runs = flow.details.jobs[0].runs
        assert [run.id for run in runs] == ["run-1"]
        assert [op.type for op in runs[0].operators] == ["ingest_source", "chunker"]
        assert flow.details.jobs[0].documents is not None
        assert flow.details.jobs[0].documents.input_count == 3
        assert flow.details.jobs[0].documents.processed_count == 3

    def test_update_by_document_set_id_records(self, database_path, table):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]

        config = _config(database_path, document_set_id=document_set_id, job_id="job-2", job_run_id="run-2")
        _, second = DocumentSetOperator(config).transform(table)

        assert second[STATUS_KEY] == "recorded"
        card = _card(database_path, document_set_id)
        assert len(card.flows) == 1
        assert [job.id for job in card.flows[0].details.jobs] == ["job-1", "job-2"]

    def test_second_run_in_the_same_job_adds_a_run(self, database_path, table):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)

        DocumentSetOperator(_config(database_path, job_run_id="run-2")).transform(table)

        card = _card(database_path, first["document_set_id"])
        assert [run.id for run in _runs(card)] == ["run-1", "run-2"]

    def test_micro_batches_of_one_run_leave_one_run_with_summed_counts(self, database_path, table):
        for index in range(3):
            batch = pa.table({"id": [f"b{index}-{n}" for n in range(2)], "size": [10, 20], "pages_processed": [1, 1]})
            _, metadata = DocumentSetOperator(_config(database_path)).transform(batch)

        card = _card(database_path, metadata["document_set_id"])
        runs = _runs(card)
        assert [run.id for run in runs] == ["run-1"]
        documents = card.flows[0].details.jobs[0].documents
        assert documents is not None
        assert documents.input_count == 6
        assert documents.processed_count == 6

    def test_user_set_purpose_survives_a_new_run(self, database_path, table):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]
        DataCardService(repository=_repository(database_path)).update_descriptive_fields(
            document_set_id=document_set_id, updates={"purpose": "Contracts"}, actor=None
        )

        DocumentSetOperator(_config(database_path, job_run_id="run-2")).transform(table)

        assert _card(database_path, document_set_id).purpose == "Contracts"

    def test_table_and_earlier_metadata_are_untouched(self, database_path, table):
        result_tables, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        assert result_tables == [table]
        assert result_tables[0].equals(table)
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value
        assert metadata["document_set_name"] == "Card Set"
        assert metadata["stored_documents"] == 3
        assert metadata["total_size_bytes"] == 600
        assert metadata["total_pages"] == 6
        assert metadata["table_name"]

    def test_flow_without_a_definition_still_records_a_run(self, database_path, table):
        config = _config(database_path)
        del config["flow_definition"]

        _, metadata = DocumentSetOperator(config).transform(table)

        assert metadata[STATUS_KEY] == "recorded"


class TestSessionFallback:
    def test_ids_come_from_the_session_when_the_config_has_none(self, database_path, table):
        from docpipe.core.models.session_info import create_session_info

        create_session_info(job_id="session-job", job_run_id="session-run")
        config = _config(database_path)
        del config["job_id"], config["job_run_id"]

        _, metadata = DocumentSetOperator(config).transform(table)

        card = _card(database_path, metadata["document_set_id"])
        (job,) = card.flows[0].details.jobs
        assert job.id == "session-job"
        assert [run.id for run in job.runs] == ["session-run"]


class TestNotRecorded:
    def test_empty_table_leaves_the_card_unchanged(self, database_path):
        empty = pa.table({"id": pa.array([], type=pa.string())})

        _, metadata = DocumentSetOperator(_config(database_path)).transform(empty)

        assert STATUS_KEY not in metadata
        assert "document_set_id" not in metadata

    def test_missing_id_column_leaves_the_card_unchanged(self, database_path):
        _, metadata = DocumentSetOperator(_config(database_path)).transform(pa.table({"name": ["a"]}))

        assert STATUS_KEY not in metadata
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.FAILED.value

    def test_failing_store_leaves_the_card_unchanged(self, database_path, table, monkeypatch):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]

        def _store_data(self, *, document_set_id, data):
            raise RuntimeError("disk full")

        monkeypatch.setattr(DocumentSetService, "store_data", _store_data)

        with pytest.raises(FlowExecutionFailedException):
            DocumentSetOperator(_config(database_path, job_run_id="run-2")).transform(table)

        assert [run.id for run in _runs(_card(database_path, document_set_id))] == ["run-1"]


class TestFailureIsolation:
    def test_failing_card_save_passes_the_table_through(self, database_path, table, monkeypatch):
        def _record_run(self, *, document_set_id, run):
            raise RuntimeError("/secret/path/value")

        monkeypatch.setattr(DataCardService, "record_run", _record_run)

        result_tables, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        assert result_tables[0].equals(table)
        assert metadata[Metrics.External.NODE_STATUS] == ExecutionStatus.COMPLETED.value
        assert metadata[STATUS_KEY] == "failed"
        assert metadata[ERROR_KEY] == "RuntimeError"
        assert "secret" not in str(metadata)
        assert metadata["stored_documents"] == 3

    def test_failing_builder_is_isolated(self, database_path, table, monkeypatch):
        def _build(*, config, table, start_time):
            raise ValueError("bad definition")

        monkeypatch.setattr(
            "docpipe.core.operators.document_sets.document_set_operator.DataCardRunBuilder.build", _build
        )

        _, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        assert metadata[STATUS_KEY] == "failed"
        assert metadata[ERROR_KEY] == "ValueError"

    def test_failure_log_carries_the_class_name_only(self, database_path, table, monkeypatch, caplog):
        def _record_run(self, *, document_set_id, run):
            raise RuntimeError("/secret/path/value")

        monkeypatch.setattr(DataCardService, "record_run", _record_run)

        with caplog.at_level("WARNING"):
            DocumentSetOperator(_config(database_path)).transform(table)

        assert "RuntimeError" in caplog.text
        assert "/secret/path/value" not in caplog.text


def _acl_flow_definition() -> dict[str, Any]:
    definition = _flow_definition()
    definition["dag"].insert(
        1,
        {
            "id": "node_acl",
            "name": "Acl",
            "operator": "acl_operator",
            "config": {},
            "input_edges": [{"node_id_ref": "node_ingest"}],
        },
    )
    return definition


class TestAclFlagBeforeWrite:
    @staticmethod
    def _flag(database_path: str, document_set_id: str) -> bool | None:
        return _card(database_path, document_set_id).propagate_source_acls

    def test_flag_is_true_before_the_rows_are_written(self, database_path, table, monkeypatch):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]
        assert self._flag(database_path, document_set_id) is False

        seen: list[bool | None] = []
        original = DocumentSetService.store_data

        def _store_data(self, *, document_set_id, data):
            seen.append(TestAclFlagBeforeWrite._flag(database_path, document_set_id))
            return original(self, document_set_id=document_set_id, data=data)

        monkeypatch.setattr(DocumentSetService, "store_data", _store_data)

        config = _config(
            database_path,
            document_set_id=document_set_id,
            job_run_id="run-2",
            flow_definition=_acl_flow_definition(),
        )
        DocumentSetOperator(config).transform(table)

        assert seen == [True]
        assert self._flag(database_path, document_set_id) is True

    def test_failing_raise_fails_the_node_and_writes_no_rows(self, database_path, table, monkeypatch):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]

        def _raise_acl_flag(self, *, document_set_id):
            raise RuntimeError("storage down")

        def _store_data(self, *, document_set_id, data):
            raise AssertionError("rows must not be written when the flag could not be raised")

        monkeypatch.setattr(DataCardService, "raise_acl_flag", _raise_acl_flag)
        monkeypatch.setattr(DocumentSetService, "store_data", _store_data)

        config = _config(
            database_path,
            document_set_id=document_set_id,
            job_run_id="run-2",
            flow_definition=_acl_flow_definition(),
        )
        with pytest.raises(FlowExecutionFailedException):
            DocumentSetOperator(config).transform(table)

        assert self._flag(database_path, document_set_id) is False

    def test_failing_record_after_the_raise_leaves_the_flag_true(self, database_path, table, monkeypatch):
        _, first = DocumentSetOperator(_config(database_path)).transform(table)
        document_set_id = first["document_set_id"]

        def _record_run(self, *, document_set_id, run):
            raise RuntimeError("storage down")

        monkeypatch.setattr(DataCardService, "record_run", _record_run)

        config = _config(
            database_path,
            document_set_id=document_set_id,
            job_run_id="run-2",
            flow_definition=_acl_flow_definition(),
        )
        _, metadata = DocumentSetOperator(config).transform(table)

        assert metadata[STATUS_KEY] == "failed"
        assert self._flag(database_path, document_set_id) is True

    def test_new_set_is_raised_before_its_rows_are_written(self, database_path, table, monkeypatch):
        def _record_run(self, *, document_set_id, run):
            raise RuntimeError("storage down")

        monkeypatch.setattr(DataCardService, "record_run", _record_run)

        _, metadata = DocumentSetOperator(_config(database_path, flow_definition=_acl_flow_definition())).transform(
            table
        )

        assert metadata[STATUS_KEY] == "failed"
        assert self._flag(database_path, metadata["document_set_id"]) is True

    def test_flow_without_an_acl_operator_does_not_raise(self, database_path, table, monkeypatch):
        def _raise_acl_flag(self, *, document_set_id):
            raise AssertionError("the flag must not be raised without an acl_operator")

        monkeypatch.setattr(DataCardService, "raise_acl_flag", _raise_acl_flag)

        _, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        assert metadata[STATUS_KEY] == "recorded"
        assert self._flag(database_path, metadata["document_set_id"]) is False

    def test_flow_without_a_definition_does_not_raise(self, database_path, table, monkeypatch):
        def _raise_acl_flag(self, *, document_set_id):
            raise AssertionError("the flag must not be raised without a definition")

        monkeypatch.setattr(DataCardService, "raise_acl_flag", _raise_acl_flag)

        _, metadata = DocumentSetOperator(_config(database_path, flow_definition=None)).transform(table)

        assert metadata[STATUS_KEY] == "recorded"


class TestJobStartTime:
    @staticmethod
    def _patch_service(monkeypatch, service) -> None:
        monkeypatch.setattr(_FACTORY_PATH, lambda: _FactoryStub(service))

    def test_start_time_comes_from_job_stats(self, database_path, monkeypatch):
        class _Stats:
            start_time = 1_700_000_000

        class _Service:
            @staticmethod
            def get_job_run_stats(*, job_run_id):
                assert job_run_id == "run-1"
                return _Stats()

        self._patch_service(monkeypatch, _Service())

        assert DocumentSetOperator(_config(database_path))._read_job_start_time() == 1_700_000_000

    def test_unknown_run_gives_none(self, database_path):
        assert DocumentSetOperator(_config(database_path))._read_job_start_time() is None

    def test_failing_lookup_gives_none(self, database_path, monkeypatch):
        class _Service:
            @staticmethod
            def get_job_run_stats(*, job_run_id):
                raise RuntimeError("store unavailable")

        self._patch_service(monkeypatch, _Service())

        assert DocumentSetOperator(_config(database_path))._read_job_start_time() is None

    def test_failing_factory_gives_none(self, database_path, monkeypatch):
        def _factory():
            raise RuntimeError("config missing")

        monkeypatch.setattr(_FACTORY_PATH, _factory)

        assert DocumentSetOperator(_config(database_path))._read_job_start_time() is None

    def test_missing_job_run_id_skips_the_lookup(self, database_path, monkeypatch):
        def _unexpected():
            raise AssertionError("lookup must not happen")

        monkeypatch.setattr(_FACTORY_PATH, _unexpected)
        operator = DocumentSetOperator(_config(database_path))
        operator.job_run_id = ""

        assert operator._read_job_start_time() is None

    def test_start_time_reaches_the_card(self, database_path, table, monkeypatch):
        class _Stats:
            start_time = 1_700_000_000

        class _Service:
            @staticmethod
            def get_job_run_stats(*, job_run_id):
                return _Stats()

        self._patch_service(monkeypatch, _Service())

        _, metadata = DocumentSetOperator(_config(database_path)).transform(table)

        run = _runs(_card(database_path, metadata["document_set_id"]))[0]
        assert run.executed_at == "2023-11-14T22:13:20Z"
