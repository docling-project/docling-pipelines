# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for resumption handling in AbstractOperatorExecutor (injection, deferred accounting, failure capture)."""

import hashlib
import logging
import re
from typing import Any
from unittest.mock import Mock, create_autospec

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from data_processing.data_access import DataAccess

from docpipe.core.constants.constants import DocpipeConstants, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.orchestration.abstract_operator_executor import AbstractOperatorExecutor
from docpipe.core.orchestration.application.services.resumption_service import ResumptionService
from docpipe.core.orchestration.models.resumption_plan import ResumptionRecord
from docpipe.storage.file_system.key_value_file_system_storage import KeyValueFileSystemStorage
from docpipe.storage.file_system.table_file_system_storage import TableFileSystemStorage

JOB_ID = "job-exec"
RUN_ID = "run-1"
NODE_ID = "node-4"
BATCH_ID = "batch-1"
SOURCE_NODE = "extract"


class _Executor(AbstractOperatorExecutor):
    """Minimal concrete executor; the operator itself is not needed for these tests."""

    def get_operator(self):
        return Mock()


class _SavedOutputs:
    """Writes node outputs where the executors save them: <base>/<job>/<run>/data/<node>_<idx>."""

    def __init__(self, base_dir) -> None:
        self.base_dir = base_dir

    def save(
        self, *, job_run_id: str, node_name: str, output_index: int, table: pa.Table, batch_num: int | None = None
    ) -> None:
        target = self.base_dir / JOB_ID / job_run_id / "data" / f"{node_name}_{output_index}"
        if batch_num is not None:
            target = target / str(batch_num)
        target.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, target / "output.parquet")

    @staticmethod
    def table_name(*, job_run_id: str, node_name: str, output_index: int, batch_num: int | None) -> str:
        folder = f"{JOB_ID}/{job_run_id}/data/{node_name}_{output_index}"
        return folder if batch_num is None else f"{folder}/{batch_num}"


def _table(*doc_ids: str) -> pa.Table:
    return pa.table(
        {
            "id": list(doc_ids),
            "name": [f"{d}.pdf" for d in doc_ids],
            "modified_time": pa.array([100] * len(doc_ids), type=pa.int64()),
        }
    )


@pytest.fixture
def reader(tmp_path):
    return _SavedOutputs(tmp_path)


@pytest.fixture
def store(tmp_path, monkeypatch, reader):
    record_storage = KeyValueFileSystemStorage(base_dir=str(tmp_path))
    table_storage = TableFileSystemStorage(base_dir=str(tmp_path))
    monkeypatch.setattr(
        "docpipe.core.orchestration.abstract_operator_executor.create_resumption_service",
        lambda *, config: ResumptionService(
            record_storage=record_storage,
            max_retry_attempts=3,
            table_storage=table_storage,
            output_table_name=reader.table_name,
        ),
    )
    return record_storage


def _stored(store, doc_id: str) -> ResumptionRecord | None:
    """Read the record of a document straight from the key-value storage."""
    data = store.get_record(collection=f"{JOB_ID}/resumption", key=hashlib.sha256(doc_id.encode()).hexdigest())
    return ResumptionRecord.model_validate(data) if data is not None else None


def _existing(store, doc_id: str) -> ResumptionRecord:
    """Like ``_stored`` but fails the test when the record is absent."""
    record = _stored(store, doc_id)
    assert record is not None
    return record


def _executor(*, node_id: str = NODE_ID, plan: dict | None = None, job_stats=None, name: str = "chunker") -> _Executor:
    params = {
        OperatorConstants.Columns.ID: node_id,
        DocpipeConstants.JOB_ID: JOB_ID,
        DocpipeConstants.JOB_RUN_ID: "run-2",
        DocpipeConstants.BATCH_ID: BATCH_ID,
        DocpipeConstants.RESUMPTION_PLAN: plan,
        DocpipeConstants.DATA_STORAGE_TYPE: "local",
    }
    return _Executor(name=name, operator="chunker", params=params, job_stats_service=job_stats)


def _entry(
    doc_id: str = "d1",
    *,
    target: str = NODE_ID,
    pending: tuple[str, ...] = ("node-2", "node-3"),
    run: str = RUN_ID,
    error: str = "original failure",
) -> dict:
    return {
        "doc_id": doc_id,
        "doc_name": f"{doc_id}.pdf",
        "target_node_id": target,
        "job_run_id": run,
        "error_message": error,
        "source_node_name": SOURCE_NODE,
        "source_output_index": 0,
        "pending_node_ids": list(pending),
    }


def _plan(*entries: dict) -> dict:
    return {BATCH_ID: list(entries or [_entry()])}


class TestInjection:
    def test_target_node_receives_saved_rows(self, store, reader):
        reader.save(job_run_id=RUN_ID, node_name=SOURCE_NODE, output_index=0, table=_table("d1"))
        executor = _executor(plan=_plan())

        merged = executor._inject_resumed_documents(tables=_table("fresh"))

        assert merged.column("id").to_pylist() == ["fresh", "d1"]
        assert executor.resumption_injection_pending() is True

    def test_target_node_with_empty_input_still_gets_documents(self, store, reader):
        reader.save(job_run_id=RUN_ID, node_name=SOURCE_NODE, output_index=0, table=_table("d1"))
        executor = _executor(plan=_plan())

        merged = executor._inject_resumed_documents(tables=_table())

        assert merged.column("id").to_pylist() == ["d1"]

    def test_upstream_node_carries_but_does_not_inject(self, store):
        executor = _executor(node_id="node-2", plan=_plan())
        base = _table("fresh")

        merged = executor._inject_resumed_documents(tables=base)

        assert merged is base
        assert executor._carried_deferred_ids == ["d1"]
        assert executor.resumption_injection_pending() is False

    def test_node_after_target_is_unaffected(self, store):
        executor = _executor(node_id="node-5", plan=_plan())
        base = _table("fresh")

        assert executor._inject_resumed_documents(tables=base) is base
        assert executor._carried_deferred_ids == []

    def test_no_plan_is_a_noop(self, store):
        executor = _executor(plan=None)
        base = _table("fresh")

        assert executor._inject_resumed_documents(tables=base) is base
        assert executor.resumption_injection_pending() is False

    def test_missing_saved_output_is_reported_unavailable(self, store):
        executor = _executor(plan=_plan())

        executor._inject_resumed_documents(tables=_table("fresh"))

        assert [e["doc_id"] for e in executor._unavailable_resumed_entries] == ["d1"]

    def test_document_failed_in_two_branches_is_injected_at_each_target(self, store, reader):
        reader.save(job_run_id=RUN_ID, node_name=SOURCE_NODE, output_index=0, table=_table("d1"))
        plan = _plan(_entry(target="branch-a", pending=()), _entry(target="branch-b", pending=()))

        node_a = _executor(node_id="branch-a", plan=plan)
        node_b = _executor(node_id="branch-b", plan=plan)

        assert node_a._inject_resumed_documents(tables=_table()).column("id").to_pylist() == ["d1"]
        assert node_b._inject_resumed_documents(tables=_table()).column("id").to_pylist() == ["d1"]


class TestDeferredAccounting:
    def test_upstream_node_reports_deferred_and_scope(self, store):
        executor = _executor(node_id="node-2", plan=_plan())
        executor._inject_resumed_documents(tables=_table("f1", "f2"))
        metadata = {Metrics.External.TOTAL_DOCS: 2}

        executor._apply_resumption_to_metadata(metadata=metadata)

        assert metadata[Metrics.External.TOTAL_DOCS] == 3
        assert metadata[Metrics.External.DEFERRED_EXECUTION_DOCS] == ["d1"]
        assert metadata[Metrics.External.DEFERRED_EXECUTION_DOCS_COUNT] == 1

    def test_total_docs_in_scope_includes_carried_documents(self, store):
        executor = _executor(node_id="node-2", plan=_plan())
        executor._inject_resumed_documents(tables=_table("f1"))

        assert executor._total_docs_in_scope(tables=_table("f1")) == ["f1", "d1"]

    def test_target_node_has_no_deferred_documents(self, store, reader):
        reader.save(job_run_id=RUN_ID, node_name=SOURCE_NODE, output_index=0, table=_table("d1"))
        executor = _executor(plan=_plan())
        executor._inject_resumed_documents(tables=_table("f1"))
        metadata = {Metrics.External.TOTAL_DOCS: 2}

        executor._apply_resumption_to_metadata(metadata=metadata)

        assert Metrics.External.DEFERRED_EXECUTION_DOCS not in metadata
        assert metadata[Metrics.External.TOTAL_DOCS] == 2

    def test_unavailable_saved_output_becomes_failed_document_with_original_error(self, store, monkeypatch):
        record_failed = Mock()
        monkeypatch.setattr(
            "docpipe.core.orchestration.abstract_operator_executor.AbstractOperator.record_failed_document",
            record_failed,
        )
        executor = _executor(plan=_plan())
        executor._inject_resumed_documents(tables=_table("f1"))
        metadata = {Metrics.External.TOTAL_DOCS: 1, Metrics.External.FAILED_DOCS_COUNT: 0}

        executor._apply_resumption_to_metadata(metadata=metadata)

        record_failed.assert_called_once()
        assert record_failed.call_args.kwargs["doc_id"] == "d1"
        reason = record_failed.call_args.kwargs["reason"]
        assert RUN_ID in reason
        assert "original failure" in reason
        assert metadata[Metrics.External.TOTAL_DOCS] == 2

    def test_final_stats_pass_deferred_docs_to_job_stats_service(self, store):
        job_stats = Mock()
        executor = _executor(node_id="node-2", plan=_plan(), job_stats=job_stats)
        executor._inject_resumed_documents(tables=_table("f1"))
        metadata = {
            Metrics.External.TOTAL_DOCS: 1,
            Metrics.External.NODE_STATUS: "Completed",
            Metrics.External.FAILED_DOCS: [],
            Metrics.External.SKIPPED_DOCS: [],
        }

        executor.update_final_node_stats(tables=[_table("f1")], metadata=metadata)

        kwargs = job_stats.complete_node_execution.call_args.kwargs
        assert kwargs["deferred_execution_docs"] == ["d1"]
        assert kwargs["docs_completed"] == ["f1"]
        assert Metrics.Internal.DEFERRED_ENTRIES not in kwargs["node_metadata"]


class TestResumedSuccess:
    def _resumed(self, store, reader) -> _Executor:
        reader.save(job_run_id=RUN_ID, node_name=SOURCE_NODE, output_index=0, table=_table("d1"))
        executor = _executor(plan=_plan())
        executor._inject_resumed_documents(tables=_table("f1"))
        return executor

    @staticmethod
    def _record_failures(store, *node_ids: str) -> None:
        service = ResumptionService(record_storage=store, max_retry_attempts=3)
        for node_id in node_ids:
            service.record_failure(
                job_id=JOB_ID,
                job_run_id=RUN_ID,
                node_id=node_id,
                node_name=node_id,
                input_table=_table("d1"),
                doc_id="d1",
                doc_name="d1.pdf",
                reason="original failure",
            )

    def test_success_at_target_clears_only_this_nodes_failure(self, store, reader):
        self._record_failures(store, NODE_ID, "other-branch")
        executor = self._resumed(store, reader)

        executor._apply_resumption_to_metadata(metadata={Metrics.External.TOTAL_DOCS: 2})

        record = _existing(store, "d1")
        assert [n.node_id for n in record.failed_nodes] == ["other-branch"]

    def test_success_at_only_failed_node_deletes_record(self, store, reader):
        self._record_failures(store, NODE_ID)
        executor = self._resumed(store, reader)

        executor._apply_resumption_to_metadata(metadata={Metrics.External.TOTAL_DOCS: 2})

        assert _stored(store, "d1") is None

    def test_repeated_failure_is_counted_not_cleared(self, store, reader):
        self._record_failures(store, NODE_ID)
        executor = self._resumed(store, reader)
        executor._resumption_input = _table("f1", "d1")
        metadata = {
            Metrics.External.TOTAL_DOCS: 2,
            Metrics.External.FAILED_DOCS: [{"id": "d1", "name": "d1.pdf", "reason": "again"}],
        }

        executor._apply_resumption_to_metadata(metadata=metadata)

        node = _existing(store, "d1").failed_node(node_id=NODE_ID)
        assert node is not None
        assert node.failure_count == 2
        assert node.job_run_id == RUN_ID
        assert node.error_message == "again"


class TestFailureCapture:
    @staticmethod
    def _executor_with_input(store, *docs: str) -> _Executor:
        executor = _executor(plan=None)
        executor._resumption_input = _table(*docs)
        return executor

    def test_failed_documents_are_recorded_with_run_and_error(self, store):
        executor = self._executor_with_input(store, "d1", "d2")
        metadata = {Metrics.External.FAILED_DOCS: [{"id": "d1", "name": "d1.pdf", "reason": "oops"}]}

        executor._record_failures_from_metadata(metadata=metadata)

        node = _existing(store, "d1").failed_node(node_id=NODE_ID)
        assert node is not None
        assert node.failure_count == 1
        assert node.job_run_id == "run-2"
        assert node.error_message == "oops"
        assert _stored(store, "d2") is None

    def test_non_recoverable_documents_are_not_recorded(self, store):
        executor = self._executor_with_input(store, "d1")
        metadata = {
            Metrics.External.FAILED_DOCS: [{"id": "d1", "name": "d1.pdf", "reason": "corrupt"}],
            Metrics.Internal.NON_RECOVERABLE_DOCS_TABLE: _table("d1"),
        }

        executor._record_failures_from_metadata(metadata=metadata)

        assert _stored(store, "d1") is None

    def test_exhausted_reason_contains_original_error_and_is_persisted_non_recoverable(self, store, monkeypatch):
        saved = Mock()
        monkeypatch.setattr(
            "docpipe.core.incremental_metadata.get_incremental_update_service",
            lambda: Mock(save_metadata_for_incremental_update=saved),
        )
        executor = self._executor_with_input(store, "d1")
        failed = {"id": "d1", "name": "d1.pdf", "reason": "oops"}
        for _ in range(4):
            failed["reason"] = "oops"
            executor._record_failures_from_metadata(metadata={Metrics.External.FAILED_DOCS: [failed]})

        assert failed["reason"].startswith("Maximum retries exhausted")
        assert "oops" in failed["reason"]
        assert saved.call_count == 1
        persisted = saved.call_args.kwargs["tables"][0]
        assert persisted.column("id").to_pylist() == ["d1"]
        assert _existing(store, "d1").exhausted is True

    def test_node_exception_records_every_input_document(self, store):
        executor = self._executor_with_input(store, "d1", "d2")

        executor._record_failure_for_all_docs(exc=RuntimeError("node down"))

        node = _existing(store, "d1").failed_node(node_id=NODE_ID)
        assert node is not None
        assert node.error_message.startswith("RuntimeError")
        assert _stored(store, "d2") is not None

    def test_failures_at_two_nodes_are_both_kept(self, store):
        first = self._executor_with_input(store, "d1")
        second = _executor(node_id="node-9", plan=None, name="embeddings")
        second._resumption_input = _table("d1")

        first._record_failures_from_metadata(metadata={Metrics.External.FAILED_DOCS: [{"id": "d1", "reason": "a"}]})
        second._record_failures_from_metadata(metadata={Metrics.External.FAILED_DOCS: [{"id": "d1", "reason": "b"}]})

        record = _existing(store, "d1")
        assert {n.node_id: n.error_message for n in record.failed_nodes} == {NODE_ID: "a", "node-9": "b"}

    def test_failure_capture_is_inactive_without_resumption(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "docpipe.core.orchestration.abstract_operator_executor.create_resumption_service", lambda *, config: None
        )
        executor = _executor(plan=None)
        executor._resumption_input = _table("d1")

        executor._record_failures_from_metadata(metadata={Metrics.External.FAILED_DOCS: [{"id": "d1"}]})
        executor._record_failure_for_all_docs(exc=RuntimeError("x"))


class _ScriptedExecutor(_Executor):
    """Executor whose operator step returns a fixed result or raises, and remembers the input it received."""

    def __init__(self, *, result=None, error: Exception | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.result = result
        self.error = error
        self.received: Any = None

    def _execute_impl(self, tables):
        self.received = tables
        if self.error is not None:
            raise self.error
        return self.result


def _scripted(*, job_id: str = JOB_ID, plan: dict | None = None, job_stats=None, **kwargs) -> _ScriptedExecutor:
    params = {
        OperatorConstants.Columns.ID: NODE_ID,
        DocpipeConstants.JOB_ID: job_id,
        DocpipeConstants.JOB_RUN_ID: "run-2",
        DocpipeConstants.BATCH_ID: BATCH_ID,
        DocpipeConstants.RESUMPTION_PLAN: plan,
        DocpipeConstants.DATA_STORAGE_TYPE: "local",
    }
    return _ScriptedExecutor(name="chunker", operator="chunker", params=params, job_stats_service=job_stats, **kwargs)


def _access(table: pa.Table) -> DataAccess:
    """A data access that serves ``table`` as the saved output of an upstream node."""
    access = create_autospec(DataAccess, instance=True)
    access.get_output_folder.return_value = "upstream"
    access.get_table.return_value = (table, 0)
    return access


def _failed_metadata(*doc_ids: str) -> dict:
    return {
        Metrics.External.TOTAL_DOCS: len(doc_ids),
        Metrics.External.FAILED_DOCS_COUNT: len(doc_ids),
        Metrics.External.FAILED_DOCS: [{"id": d, "name": f"{d}.pdf", "reason": "oops"} for d in doc_ids],
        Metrics.External.SKIPPED_DOCS: [],
    }


@pytest.fixture
def data_path(tmp_path, monkeypatch):
    """Executors save their outputs below the data path; keep them in the test's directory."""
    monkeypatch.setenv("DOCPIPE_DATA_PATH", str(tmp_path / "data"))


@pytest.fixture
def docpipe_caplog(caplog, monkeypatch):
    """caplog that also sees docpipe records when setup_logging() disabled their propagation."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)
    caplog.set_level(logging.WARNING, logger="docpipe")
    return caplog


@pytest.mark.usefixtures("data_path")
class TestExecutionLifecycle:
    """execute() followed by update_final_node_stats(), as the orchestrators drive an executor."""

    def test_without_deleted_rows_queue_outputs_are_still_saved(self, store):
        """With deleted_rows_list=None the node output is saved and returned with the operator metadata."""
        executor = _scripted(result=([_table("d1")], {"k": "v"}))

        accesses, metadata = executor.execute(data_access=_access(_table("d1", "d2")), deleted_rows_list=None)

        assert metadata == {"k": "v"}
        assert len(accesses) == 1
        assert executor.received.column("id").to_pylist() == ["d1", "d2"]

    def test_target_node_with_several_inputs_reports_deferred_documents_as_failed(self, store):
        """Saved rows cannot be injected into a multi-input node: the input stays as is and the document fails."""
        job_stats = Mock()
        executor = _scripted(plan=_plan(_entry()), job_stats=job_stats, result=([_table("f1")], {}))
        inputs = {"left": _access(_table("f1")), "right": None}

        executor.execute(data_access=inputs, deleted_rows_list=None)
        metadata = _failed_metadata()
        executor.update_final_node_stats(tables=[_table("f1")], metadata=metadata)

        assert list(executor.received) == ["left"]
        assert executor.received["left"].column("id").to_pylist() == ["f1"]
        failed = metadata[Metrics.External.FAILED_DOCS]
        assert [doc["id"] for doc in failed] == ["d1"]
        assert RUN_ID in failed[0]["reason"]
        assert "original failure" in failed[0]["reason"]
        assert metadata[Metrics.External.TOTAL_DOCS] == 1
        assert job_stats.complete_node_execution.call_args.kwargs["failed_docs"] == ["d1"]

    def test_unavailable_document_is_counted_but_not_failed_without_failure_metrics(self, store):
        """Without a failed-docs counter in the metadata the unavailable document only raises total_docs."""
        executor = _scripted(plan=_plan(_entry()), result=([_table("f1")], {}))

        executor.execute(data_access={"left": _access(_table("f1"))}, deleted_rows_list=None)
        metadata = {Metrics.External.TOTAL_DOCS: 1}
        executor.update_final_node_stats(tables=[_table("f1")], metadata=metadata)

        assert metadata == {Metrics.External.TOTAL_DOCS: 2}

    def test_resumption_accounting_error_does_not_fail_the_node(self, store, docpipe_caplog):
        """A job id unusable for resumption records is logged; node stats are still reported."""
        job_stats = Mock()
        executor = _scripted(job_id="bad/job", job_stats=job_stats, result=([_table("d2")], _failed_metadata("d1")))

        executor.execute(data_access=_access(_table("d1", "d2")), deleted_rows_list=None)
        executor.update_final_node_stats(tables=[_table("d2")], metadata=_failed_metadata("d1"))

        assert _stored_ids(store, "bad/job") == set()
        assert job_stats.complete_node_execution.call_args.kwargs["failed_docs"] == ["d1"]
        warnings = [r.getMessage() for r in docpipe_caplog.records if r.levelno == logging.WARNING]
        assert any("Failed to apply resumption accounting" in m and "ValueError" in m for m in warnings)

    def test_node_raising_past_the_retry_budget_persists_documents_as_non_recoverable(self, store, monkeypatch):
        """The failure that exhausts the retries of every input document persists them all as non-recoverable."""
        saved = Mock()
        monkeypatch.setattr(
            "docpipe.core.incremental_metadata.get_incremental_update_service",
            lambda: Mock(save_metadata_for_incremental_update=saved),
        )

        for attempt in range(4):
            executor = _scripted(error=RuntimeError(f"node down {attempt}"))
            with pytest.raises(RuntimeError, match=re.escape(f"node down {attempt}")):
                executor.execute(data_access=_access(_table("d1", "d2")), deleted_rows_list=None)

        assert saved.call_count == 1
        persisted = saved.call_args.kwargs["tables"][0]
        assert sorted(persisted.column("id").to_pylist()) == ["d1", "d2"]
        assert _existing(store, "d1").exhausted is True

    def test_node_failure_that_cannot_be_recorded_still_raises_original_error(self, store, docpipe_caplog):
        """When the failure cannot be recorded a warning is logged and the operator's exception propagates."""
        executor = _scripted(job_id="bad/job", error=RuntimeError("node down"))

        with pytest.raises(RuntimeError, match=re.escape("node down")):
            executor.execute(data_access=_access(_table("d1")), deleted_rows_list=None)

        assert _stored_ids(store, "bad/job") == set()
        warnings = [r.getMessage() for r in docpipe_caplog.records if r.levelno == logging.WARNING]
        assert any("Failed to record node failure for resumption" in m and "ValueError" in m for m in warnings)


def _stored_ids(store, job_id: str) -> set[str]:
    """Ids of the documents with a resumption record; a job id that cannot hold records has none."""
    try:
        return {data["doc_id"] for data in store.list_records(collection=f"{job_id}/resumption")}
    except ValueError:
        return set()
