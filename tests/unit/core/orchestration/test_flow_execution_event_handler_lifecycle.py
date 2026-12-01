# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for FlowExecutionEventHandler driven through its public event methods.

The background job report is exercised end to end: after_flow_execution_complete() submits it to a real
single-worker thread pool that replaces the module-level executor.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, create_autospec, patch

import pytest

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus
from docpipe.core.job_management.domain.models.job_stats import JobStats
from docpipe.core.job_management.domain.models.node_stats import NodeStats
from docpipe.core.job_management.domain.ports import JobRunManager, JobStatsService
from docpipe.core.models.session_info import SessionInfo
from docpipe.core.operators.abstract_operator import OperatorCategory
from docpipe.core.orchestration.flow_execution_event_handler import FlowExecutionEventHandler
from docpipe.utils.infrastructure.flow_execution_reporter import FlowExecutionReporter

JOB_ID = "job-1"
JOB_RUN_ID = "run-1"
MODULE = "docpipe.core.orchestration.flow_execution_event_handler"
NODE_METADATA = {"failed_docs": [{"id": "d1", "reason": "boom"}]}
BATCH_NODE_STATS = {"n1": {"batch-0": NodeStats(id="n1", name="chunker")}}
OP_FLOW = [{"id": "n0", "name": "ingest"}, {"id": "n1", "name": "chunker"}]


def _job_stats(*, with_details: bool = True) -> JobStats:
    """Job stats with one node; ``with_details`` adds node metadata and per-batch stats."""
    node = NodeStats(id="n1", name="chunker", node_metadata=NODE_METADATA if with_details else None)
    return JobStats(
        job_id=JOB_ID,
        job_run_id=JOB_RUN_ID,
        status=ExecutionStatus.FAILED,
        node_stats={"n1": node},
        batch_node_stats=BATCH_NODE_STATS if with_details else {},
    )


@pytest.fixture
def docpipe_caplog(caplog, monkeypatch):
    """caplog that also sees docpipe records when setup_logging() disabled their propagation."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)
    caplog.set_level(logging.INFO, logger="docpipe")
    return caplog


@pytest.fixture
def stats_service():
    service = create_autospec(JobStatsService, instance=True)
    service.cancel_job_run_if_cancelling.return_value = False
    return service


@pytest.fixture
def reporter():
    return create_autospec(FlowExecutionReporter, instance=True)


@pytest.fixture
def handler(stats_service, reporter):
    handler = FlowExecutionEventHandler(job_stats_service=stats_service, execution_reporter=reporter)
    handler.job_id = JOB_ID
    handler.job_run_id = JOB_RUN_ID
    handler.job_log_path = "logs/job_stats.json"
    handler.common_log_arguments = {}
    return handler


@pytest.fixture
def report_worker(monkeypatch):
    """Replace the shared executor with a single worker thread; call it to wait for the submitted report."""
    worker = ThreadPoolExecutor(max_workers=1)
    monkeypatch.setattr(f"{MODULE}.thread_pool_executor", worker)
    yield lambda: worker.shutdown(wait=True)
    worker.shutdown(wait=True)


@pytest.fixture
def report_generator():
    """JobReportGenerator replaced by an autospec class; parquet output is reported as available."""
    from docpipe.core.job_management.application.services.report_generator import JobReportGenerator

    generator_cls = create_autospec(JobReportGenerator)
    with (
        patch("docpipe.core.job_management.application.services.report_generator.JobReportGenerator", generator_cls),
        patch(
            "docpipe.core.job_management.application.services.report_utils.check_parquet_availability",
            return_value=(True, ""),
        ),
        patch("docpipe.utils.infrastructure.performance.reclaim_memory"),
        patch("docpipe.core.models.session_info.get_session_info", return_value=SessionInfo(job_run_id=JOB_RUN_ID)),
    ):
        yield generator_cls


def _get_job(*, in_flow: JobStats | None, fresh: JobStats | None, current: JobStats | None):
    """get_job() answering the flow thread with ``in_flow`` and the report thread with ``fresh``/``current``."""
    main = threading.current_thread()

    def get_job(*, job_run_id, include_node_stats=True, include_batch_stats=False):
        if threading.current_thread() is main:
            return in_flow
        return fresh if include_node_stats else current

    return get_job


def _report_statuses(stats_service) -> list:
    return [
        (call.kwargs.get("job_run_stats") or {}).get("report_status") for call in stats_service.end_job.call_args_list
    ]


class TestFlowCompletionWithoutStats:
    """Completing a flow whose stats vanished does not produce a report or a summary."""

    def test_missing_job_stats_skip_logs_report_and_summary(self, handler, stats_service, reporter, report_worker):
        """end_job records FAILED; no job log, no report submission and no flow summary follow."""
        stats_service.get_job.return_value = None

        handler.after_flow_execution_complete(
            op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="failed"
        )
        report_worker()

        assert stats_service.end_job.call_args_list[0].kwargs == {
            "job_run_id": JOB_RUN_ID,
            "status": ExecutionStatus.FAILED.value,
            "job_run_stats": {"message": "failed"},
        }
        assert stats_service.end_job.call_count == 1
        stats_service.write_job_logs.assert_not_called()
        reporter.print_flow_summary.assert_not_called()


class TestBackgroundReport:
    """The job report generated in the background after a flow reached a terminal status."""

    def test_report_is_generated_from_fresh_stats_and_completed(
        self, handler, stats_service, report_worker, report_generator
    ):
        """The fresh stats get the pre-fetched batch stats; GENERATING then COMPLETED is recorded."""
        stats_service.get_job.side_effect = _get_job(
            in_flow=_job_stats(), fresh=_job_stats(with_details=False), current=_job_stats()
        )

        handler.after_flow_execution_complete(op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="")
        report_worker()

        report_generator.assert_called_once()
        kwargs = report_generator.call_args.kwargs
        assert kwargs["job_stats"].batch_node_stats == BATCH_NODE_STATS
        assert kwargs["dag_nodes"] == OP_FLOW
        assert kwargs["node_metadata_list"] == [NODE_METADATA]
        report_generator.return_value.save_report_to_file.assert_called_once_with()
        assert _report_statuses(stats_service) == [None, "GENERATING", "COMPLETED"]

    def test_report_without_details_completes_when_job_disappears(
        self, handler, stats_service, report_worker, report_generator, docpipe_caplog
    ):
        """Without node metadata a generic report is generated; a vanished job gets no status update."""
        stats_service.get_job.side_effect = _get_job(
            in_flow=_job_stats(with_details=False), fresh=_job_stats(with_details=False), current=None
        )

        handler.after_flow_execution_complete(op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="")
        report_worker()

        assert report_generator.call_args.kwargs["node_metadata_list"] == []
        assert report_generator.call_args.kwargs["job_stats"].batch_node_stats == {}
        report_generator.return_value.save_report_to_file.assert_called_once_with()
        assert _report_statuses(stats_service) == [None]
        assert any("generic failure/skip messages" in r.getMessage() for r in docpipe_caplog.records)

    def test_missing_fresh_stats_mark_report_failed(self, handler, stats_service, report_worker, report_generator):
        """When the report thread cannot read the job stats the report is marked FAILED and not generated."""
        stats_service.get_job.side_effect = _get_job(in_flow=_job_stats(), fresh=None, current=_job_stats())

        handler.after_flow_execution_complete(op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="")
        report_worker()

        report_generator.assert_not_called()
        assert _report_statuses(stats_service) == [None, "GENERATING", "FAILED"]

    def test_generation_error_is_logged_when_job_disappears(
        self, handler, stats_service, report_worker, report_generator, docpipe_caplog
    ):
        """A failing generator is logged; with the job gone no FAILED status can be recorded."""
        stats_service.get_job.side_effect = _get_job(in_flow=_job_stats(), fresh=_job_stats(), current=None)
        report_generator.return_value.save_report_to_file.side_effect = OSError("disk full")

        handler.after_flow_execution_complete(op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="")
        report_worker()

        assert _report_statuses(stats_service) == [None]
        errors = [r.getMessage() for r in docpipe_caplog.records if r.levelno == logging.ERROR]
        assert any("Report generation failed" in m and "disk full" in m for m in errors)

    def test_submission_error_does_not_fail_flow_completion(
        self, handler, stats_service, reporter, monkeypatch, docpipe_caplog
    ):
        """If the executor refuses the report the flow still completes and prints its summary."""
        refusing = MagicMock(spec=ThreadPoolExecutor)
        refusing.submit.side_effect = RuntimeError("cannot schedule new futures after shutdown")
        monkeypatch.setattr(f"{MODULE}.thread_pool_executor", refusing)
        job_stats = _job_stats()
        stats_service.get_job.return_value = job_stats

        handler.after_flow_execution_complete(op_flow=OP_FLOW, present_job_status=ExecutionStatus.FAILING, message="")

        refusing.submit.assert_called_once()
        reporter.print_flow_summary.assert_called_once_with(job_stats=job_stats, dag_nodes=OP_FLOW)
        warnings = [r.getMessage() for r in docpipe_caplog.records if r.levelno == logging.WARNING]
        assert any("Failed to submit background report generation" in m for m in warnings)


class TestStepEvents:
    """Step-level events with missing services or incomplete batch progress."""

    def test_step_completion_without_stats_service_reports_running(self, reporter):
        """Without a job stats service only the framework gets a RUNNING update, without stats."""
        manager = create_autospec(JobRunManager, instance=True)
        handler = FlowExecutionEventHandler(job_run_manager=manager, execution_reporter=reporter)
        handler.job_run_id = JOB_RUN_ID

        handler.after_step_execution_complete(
            node_id="n1",
            node_name="chunker",
            operator_category=OperatorCategory.Functional,
            operator="chunker",
            global_config={},
            is_last_step=False,
            metadata={},
            start_time=time.time(),
        )

        manager.update_job_run_status.assert_called_once_with(
            job_run_id=JOB_RUN_ID, status=ExecutionStatus.RUNNING.value, job_run_stats=None
        )
        reporter.print_operator_summary.assert_not_called()

    def test_operator_summary_waits_for_all_batches(self, handler, stats_service, reporter):
        """In a micro-batch without finished batch records the operator summary is not printed yet."""
        stats_service.get_job.return_value = JobStats(
            job_id=JOB_ID, job_run_id=JOB_RUN_ID, node_stats={"n1": NodeStats(id="n1", name="chunker")}
        )

        handler.after_step_execution_complete(
            node_id="n1",
            node_name="chunker",
            operator_category=OperatorCategory.Functional,
            operator="chunker",
            global_config={DocpipeConstants.BATCH_ID: "batch-0"},
            is_last_step=False,
            metadata={},
            start_time=time.time(),
        )

        stats_service.update_doc_counts.assert_called_once_with(
            job_run_id=JOB_RUN_ID, metadata={}, operator_category="Functional"
        )
        reporter.print_operator_summary.assert_not_called()

    def test_node_skipped_without_stats_service_only_logs(self, docpipe_caplog):
        """Without a job stats service a skipped node is only logged."""
        handler = FlowExecutionEventHandler()

        handler.after_node_skipped(
            node_id="n1",
            node_name="chunker",
            operator_type="chunker",
            global_config={},
            start_time=0,
            end_time=0,
            column_names=[],
        )

        assert any("Skipped execution for Step Name: chunker" in r.getMessage() for r in docpipe_caplog.records)

    def test_batches_without_downstream_nodes_create_no_pending_stats(self, handler, stats_service):
        """A flow with only the ingest node has no downstream batch stats to initialise."""
        batch = MagicMock(batch_id="batch-0", batch_num=0)

        handler.after_batches_prepared(
            batches=[batch], op_flow=OP_FLOW[:1], global_config={DocpipeConstants.ENABLE_MICRO_BATCHING: True}
        )

        stats_service.create_pending_batch_node_stats.assert_not_called()
