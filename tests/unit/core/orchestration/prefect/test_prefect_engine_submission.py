# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PrefectEngine task submission with Prefect's ``task`` replaced by a synchronous fake.

No Prefect server or task runner is involved: ``prefect_engine.task`` is replaced by a decorator whose ``submit`` runs
the function at once and returns a finished future. The engine's own logic (batch sub-flow task, DAG wiring of the
validation flow, fail-fast draining) runs unchanged.
"""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import create_autospec, patch

import pyarrow as pa
import pytest
from prefect.futures import PrefectFuture

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus, TaskType
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.orchestration.batch_manager import BatchInfo, BatchManager
from docpipe.core.orchestration.prefect import prefect_engine
from docpipe.core.orchestration.prefect.prefect_engine import BatchFuture, PrefectEngine


class _DoneFuture:
    """A future whose task already ran: ``result`` returns its value or raises its exception."""

    def __init__(self, *, fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        self._value: Any = None
        self._error: BaseException | None = None
        try:
            self._value = fn(*args, **kwargs)
        except Exception as exc:
            self._error = exc

    def result(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._value

    def wait(self, timeout: float | None = None) -> None:
        """Nothing to wait for."""


class _SyncTask:
    """What the fake ``task`` decorator returns: ``submit`` runs the function synchronously."""

    def __init__(self, *, fn: Callable[..., Any], options: dict[str, Any]) -> None:
        self.fn = fn
        self.options = options

    def with_options(self, **options: Any) -> "_SyncTask":
        return _SyncTask(fn=self.fn, options={**self.options, **options})

    def submit(self, *args: Any, **kwargs: Any) -> _DoneFuture:
        return _DoneFuture(fn=self.fn, args=args, kwargs=kwargs)


@pytest.fixture
def created_tasks(*, monkeypatch: pytest.MonkeyPatch) -> list[_SyncTask]:
    """Replace ``prefect_engine.task`` with the synchronous fake and collect the tasks it creates."""
    created: list[_SyncTask] = []

    def fake_task(**options: Any) -> Callable[[Callable[..., Any]], _SyncTask]:
        def apply(fn: Callable[..., Any]) -> _SyncTask:
            built = _SyncTask(fn=fn, options=options)
            created.append(built)
            return built

        return apply

    monkeypatch.setattr(prefect_engine, "task", fake_task)
    return created


class _UnpoppableTables(dict):
    """A non-recoverable-docs store whose clean-up fails."""

    def pop(self, *args: Any) -> Any:
        raise RuntimeError("store is gone")


def _engine(*, batch_manager: Any, non_recoverable_docs_tables: dict[str, Any] | None = None) -> PrefectEngine:
    orchestrator = SimpleNamespace(
        job_status=None,
        message="",
        _non_recoverable_docs_tables={} if non_recoverable_docs_tables is None else non_recoverable_docs_tables,
    )
    with patch.object(prefect_engine, "set_prefect_env_variables"):
        return PrefectEngine(
            orchestrator=orchestrator,
            batch_manager=batch_manager,
            job_id="job-1",
            job_run_id="run-1",
            job_log_path="unused.log",
        )


def _batch_manager_without_semaphore() -> Any:
    """A batch manager whose batch semaphore has already been reset (``get_batch_semaphore`` returns None)."""
    manager = create_autospec(BatchManager, instance=True)
    manager.get_batch_semaphore.return_value = None
    manager.create_batch_data_access.side_effect = lambda *, batch_table: SimpleNamespace(table=batch_table)
    return manager


class _RecordingInnerFlow:
    """Stands in for the built batch sub-flow; records the run name and arguments of every call."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def with_options(self, *, flow_run_name: str) -> Callable[..., str]:
        def run(**kwargs: Any) -> str:
            self.calls.append({"flow_run_name": flow_run_name, **kwargs})
            return f"done-{flow_run_name}"

        return run


def _run_batches(*, engine: PrefectEngine, global_config: dict[str, Any]) -> tuple[_RecordingInnerFlow, list[Any]]:
    inner_flow = _RecordingInnerFlow()
    batches = [BatchInfo(batch_id="b1", batch_num=1, table=pa.table({"text": ["a"]}))]
    with patch.object(engine, "_build_flow", return_value=inner_flow):
        futures = engine.batch_outer_flow_impl(op_flow=[{"id": "n1"}], batches=batches, global_config=global_config)
    return inner_flow, futures


class TestBatchSubflowTask:
    """The task ``batch_outer_flow_impl`` submits for each batch."""

    @pytest.mark.parametrize(
        ("micro_batching", "expected_extra"),
        [(True, {DocpipeConstants.BATCH_NUM: 1, DocpipeConstants.BATCH_ID: "b1"}), (False, {})],
    )
    def test_batch_number_and_id_are_added_only_with_micro_batching(
        self, *, created_tasks: list[_SyncTask], micro_batching: bool, expected_extra: dict[str, Any]
    ) -> None:
        """With micro-batching the sub-flow's config gains the batch number and id; without, it is the flow config.

        The batch semaphore has already been reset, so the batch runs unthrottled; the run is named after the flow.
        """
        del created_tasks
        global_config = {
            DocpipeConstants.FLOW_DEFINITION: {DocpipeConstants.FLOW_NAME: "my_flow"},
            DocpipeConstants.ENABLE_MICRO_BATCHING: micro_batching,
        }
        engine = _engine(batch_manager=_batch_manager_without_semaphore())

        inner_flow, futures = _run_batches(engine=engine, global_config=global_config)

        assert len(inner_flow.calls) == 1
        call = inner_flow.calls[0]
        assert call["flow_run_name"] == "my_flow_batch_1"
        assert call["global_config"] == {**global_config, **expected_extra}
        assert call["op_flow"] == [{"id": "n1"}]
        assert [future.released for future in futures] == [True]
        assert engine.orchestrator.job_status is None

    def test_failing_clean_up_of_non_recoverable_docs_does_not_fail_the_batch(
        self, *, created_tasks: list[_SyncTask]
    ) -> None:
        """An error while dropping the batch's non-recoverable-docs bucket is swallowed; the batch counts as done."""
        del created_tasks
        engine = _engine(
            batch_manager=_batch_manager_without_semaphore(), non_recoverable_docs_tables=_UnpoppableTables()
        )

        inner_flow, futures = _run_batches(engine=engine, global_config={})

        assert [call["flow_run_name"] for call in inner_flow.calls] == ["docpipe_flow_batch_1"]
        assert [future.released for future in futures] == [True]
        assert engine.orchestrator.job_status is None


class TestFailFastDrain:
    """Batches left over after fail-fast are drained, never cancelled."""

    def test_already_released_batch_is_skipped_by_the_drain(self) -> None:
        """A later batch that was already released is not touched; the first failure still fails the job."""
        engine = _engine(batch_manager=create_autospec(BatchManager, instance=True))
        failing_future = create_autospec(PrefectFuture, instance=True)
        failing_future.result.side_effect = RuntimeError("boom")
        failing = BatchFuture(batch_id="b1", batch_num=1, future=failing_future)
        released = BatchFuture(batch_id="b2", batch_num=2, future=create_autospec(PrefectFuture, instance=True))
        released.release()

        engine._wait_for_sub_flows(batch_futures=[failing, released], global_config={})

        assert engine.orchestrator.job_status == ExecutionStatus.FAILING
        assert engine.orchestrator.message == "Batch 1 (ID: b1) failed: RuntimeError: boom"
        assert (released.released, released.future) == (True, None)
        engine.batch_manager.reset_batch_semaphore.assert_called_once_with()


def _node(*, node_id: str, inputs: list[str], outputs: list[str], link_name: str | None = None) -> dict[str, Any]:
    return {
        OperatorConstants.Columns.ID: node_id,
        OperatorConstants.Columns.NAME: f"validate_{node_id}",
        OperatorConstants.Misc.LINK_NAME: link_name,
        "input_edges": [{"node_id_ref": ref} for ref in inputs],
        DocpipeConstants.OUTPUT_EDGES: [{"node_id_ref": ref} for ref in outputs],
    }


class _FinalResult:
    """The flow-level result object of a validation run; records what the flow reports as its final result."""

    def __init__(self) -> None:
        self.final_results: list[Any] = []

    def update_final_result(self, value: Any) -> None:
        self.final_results.append(value)


class TestNonExecuteFlowDag:
    """The validation flow wires each node's task to the futures of its upstream nodes."""

    @staticmethod
    def _inner_task(calls: list[tuple[str, Any, str | None]]) -> Callable[..., str]:
        def inner_task(task_name: str, op_def: dict[str, Any], prev_results: Any, link_name: str | None) -> str:
            del op_def
            if isinstance(prev_results, list):
                received: Any = [future.result() for future in prev_results]
            elif isinstance(prev_results, _DoneFuture):
                received = prev_results.result()
            else:
                received = prev_results
            calls.append((task_name, received, link_name))
            return f"{task_name}-out"

        return inner_task

    def test_single_upstream_passes_its_future_and_several_pass_a_list_in_edge_order(
        self, *, created_tasks: list[_SyncTask]
    ) -> None:
        """Root gets the flow input; ``b`` gets ``a``'s output and its link name; ``c`` gets ``[a, b]`` outputs."""
        del created_tasks
        engine = _engine(batch_manager=create_autospec(BatchManager, instance=True))
        op_flow = [
            _node(node_id="a", inputs=[], outputs=["b", "c"]),
            _node(node_id="b", inputs=["a"], outputs=["c"], link_name="main"),
            _node(node_id="c", inputs=["a", "b"], outputs=[]),
        ]
        calls: list[tuple[str, Any, str | None]] = []

        outcome = engine.build_non_execute_flow(flow_name="validate").fn(
            TaskType.VALIDATE_FLOW, self._inner_task(calls), op_flow, "flow-input"
        )

        assert outcome is None
        assert calls == [
            ("validate_a", "flow-input", None),
            ("validate_b", "validate_a-out", "main"),
            ("validate_c", ["validate_a-out", "validate_b-out"], None),
        ]

    def test_stop_node_ends_submission_and_records_its_result(self, *, created_tasks: list[_SyncTask]) -> None:
        """After the stop node no later node is submitted; its output becomes the final result and the flow
        returns an ``EarlyStopped`` completed state counting the submitted tasks."""
        del created_tasks
        engine = _engine(batch_manager=create_autospec(BatchManager, instance=True))
        op_flow = [
            _node(node_id="a", inputs=[], outputs=["b"]),
            _node(node_id="b", inputs=["a"], outputs=["c"]),
            _node(node_id="c", inputs=["b"], outputs=[]),
        ]
        local_result = _FinalResult()
        calls: list[tuple[str, Any, str | None]] = []

        outcome = engine.build_non_execute_flow(flow_name="validate").fn(
            TaskType.VALIDATE_FLOW, self._inner_task(calls), op_flow, local_result, stop_node_id="b"
        )

        assert [name for name, _, _ in calls] == ["validate_a", "validate_b"]
        assert local_result.final_results == ["validate_b-out"]
        assert outcome.is_completed()
        assert outcome.name == "EarlyStopped"
        assert outcome.message == "Flow stopped after node but allowed 2 tasks to complete"

    def test_task_run_is_named_after_its_task_name_argument(
        self, *, created_tasks: list[_SyncTask], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The validation task's ``task_run_name`` callable returns the run's ``task_name`` parameter."""
        engine = _engine(batch_manager=create_autospec(BatchManager, instance=True))
        engine.build_non_execute_flow(flow_name="validate").fn(
            TaskType.VALIDATE_FLOW, self._inner_task([]), [_node(node_id="a", inputs=[], outputs=[])], "flow-input"
        )
        monkeypatch.setattr(
            prefect_engine, "task_run", SimpleNamespace(parameters={"task_name": "validate_a", "op_def": {}})
        )

        assert [created.options["task_run_name"]() for created in created_tasks] == ["validate_a"]
