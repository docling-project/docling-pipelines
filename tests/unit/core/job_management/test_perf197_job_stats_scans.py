# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Regression tests for issue #197 (quadratic job-stats node-stats rescans).

Read counts are asserted with spy/fake stores instead of wall-clock timing,
so the tests prove the scoped/single-scan behaviour without being flaky.
"""

from copy import deepcopy
from unittest.mock import MagicMock

import pytest

RUN_ID = "run-197"
JOB_ID = "job-197"
NODE_1 = "node-1"
NODE_2 = "node-2"
BATCH_1 = "batch-1"
BATCH_2 = "batch-2"


def _node_stats(*, node_id, status="Completed", batch_id=None, failed=None, completed=None):
    from docpipe.core.job_management.domain.models import NodeStats

    return NodeStats(
        id=node_id,
        name=node_id,
        node_status=status,
        batch_id=batch_id,
        batch_num=0 if batch_id else None,
        failed_docs=failed or [],
        docs_completed=completed or [],
        docs_completed_count=len(completed or []),
        start_time=100,
        end_time=110,
        time_taken=10,
    )


def _sample_records():
    return [
        _node_stats(node_id=NODE_1, batch_id=BATCH_1, failed=["doc-1"], completed=["doc-1"]),
        _node_stats(node_id=NODE_1, batch_id=BATCH_2, failed=["doc-2"], completed=[]),
        _node_stats(node_id=NODE_2, batch_id=BATCH_1, failed=["doc-3"], completed=["doc-3"]),
        _node_stats(node_id=NODE_2, batch_id=BATCH_2, failed=[], completed=["doc-4"]),
    ]


def _expected_failed(records, *, batch_id):
    failed = []
    for record in records:
        if record.batch_id == batch_id:
            failed.extend(record.failed_docs)
    return failed


class _CountingStore:
    """Duck-typed store counting scans; derives batch view from the same records."""

    def __init__(self, records):
        self.records = records
        self.get_node_stats_calls = 0
        self.get_batch_node_stats_calls = 0

    def get_node_stats(self, *, job_run_id):
        self.get_node_stats_calls += 1
        return deepcopy(self.records)

    def get_batch_node_stats(self, *, job_run_id):
        self.get_batch_node_stats_calls += 1
        result: dict = {}
        for record in self.records:
            if record.batch_id is not None:
                result.setdefault(record.id, {})[record.batch_id] = deepcopy(record)
        return result


class TestJsonScopedReads:
    """JSON store: scoped reads must not open other nodes'/batches' files."""

    @pytest.fixture
    def json_store(self, tmp_path):
        from docpipe.core.job_management.adapters.stores.json.json_job_stats_store import JsonJobStatsStore

        return JsonJobStatsStore(base_dir=tmp_path)

    @pytest.fixture
    def populated_json_store(self, json_store):
        from docpipe.core.job_management.domain.models import JobStats

        json_store.store_job_stats(JobStats(job_id=JOB_ID, job_run_id=RUN_ID))
        for record in _sample_records():
            json_store.store_node_stats(job_run_id=RUN_ID, node_stats=record)
        return json_store

    def test_get_failed_docs_for_batch_reads_only_batch_files(self, populated_json_store, monkeypatch):
        """Only ``*_<batch>.json`` files are opened and get_node_stats is not called."""
        read_paths = []
        original_read = populated_json_store._read_json

        def _spy_read(*, path):
            read_paths.append(path.name)
            return original_read(path=path)

        monkeypatch.setattr(populated_json_store, "_read_json", _spy_read)
        monkeypatch.setattr(
            populated_json_store,
            "get_node_stats",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("full scan used")),
        )

        result = populated_json_store.get_failed_docs_for_batch(job_run_id=RUN_ID, batch_id=BATCH_1)

        assert sorted(result) == ["doc-1", "doc-3"]
        assert read_paths
        assert all(name.endswith(f"_{BATCH_1}.json") for name in read_paths)

    def test_get_node_stats_for_node_reads_only_node_files(self, populated_json_store, monkeypatch):
        """Only this node's files are opened; result equals filtering a full read."""
        expected = [r for r in populated_json_store.get_node_stats(job_run_id=RUN_ID) if r.id == NODE_1]

        read_paths = []
        original_read = populated_json_store._read_json

        def _spy_read(*, path):
            read_paths.append(path.name)
            return original_read(path=path)

        monkeypatch.setattr(populated_json_store, "_read_json", _spy_read)

        result = populated_json_store.get_node_stats_for_node(job_run_id=RUN_ID, node_id=NODE_1)

        assert {r.batch_id for r in result} == {r.batch_id for r in expected}
        assert all(name == f"{NODE_1}.json" or name.startswith(f"{NODE_1}_") for name in read_paths)


class TestDuckDbScopedReads:
    """DuckDB store: scoped reads must not fall back to a full get_node_stats scan."""

    @pytest.fixture
    def duckdb_store(self, tmp_path):
        from docpipe.core.job_management.adapters.stores.duckdb.duckdb_job_stats_store import DuckDBJobStatsStore

        return DuckDBJobStatsStore(config={"database_path": str(tmp_path / "jobs.duckdb")})

    @pytest.fixture
    def populated_duckdb_store(self, duckdb_store):
        from docpipe.core.job_management.domain.models import JobStats

        duckdb_store.store_job_stats(JobStats(job_id=JOB_ID, job_run_id=RUN_ID))
        for record in _sample_records():
            duckdb_store.store_node_stats(job_run_id=RUN_ID, node_stats=record)
        return duckdb_store

    def test_get_failed_docs_for_batch_is_sql_scoped(self, populated_duckdb_store, monkeypatch):
        """Failed docs come from the batch-scoped query, not a full scan."""
        expected = _expected_failed(_sample_records(), batch_id=BATCH_2)
        monkeypatch.setattr(
            populated_duckdb_store,
            "get_node_stats",
            lambda **kwargs: (_ for _ in ()).throw(AssertionError("full scan used")),
        )

        result = populated_duckdb_store.get_failed_docs_for_batch(job_run_id=RUN_ID, batch_id=BATCH_2)

        assert result == expected

    def test_get_node_stats_for_node_matches_filtered_full_read(self, populated_duckdb_store):
        """Scoped node read equals filtering get_node_stats to that node."""
        expected = [r for r in populated_duckdb_store.get_node_stats(job_run_id=RUN_ID) if r.id == NODE_2]
        result = populated_duckdb_store.get_node_stats_for_node(job_run_id=RUN_ID, node_id=NODE_2)

        assert [(r.id, r.batch_id, r.failed_docs) for r in result] == [
            (r.id, r.batch_id, r.failed_docs) for r in expected
        ]


class TestInMemoryScopedRead:
    """InMemory store scoped read returns only the requested node's records."""

    def test_get_node_stats_for_node(self):
        from docpipe.core.job_management.adapters.stores.inmemory.inmemory_job_stats_store import (
            InMemoryJobStatsStore,
        )

        store = InMemoryJobStatsStore()
        for record in _sample_records():
            store.store_node_stats(job_run_id=RUN_ID, node_stats=record)

        result = store.get_node_stats_for_node(job_run_id=RUN_ID, node_id=NODE_1)

        assert {r.id for r in result} == {NODE_1}
        assert {r.batch_id for r in result} == {BATCH_1, BATCH_2}


class TestAggregatorSingleScan:
    """Aggregator combined reads derive both views from one store scan."""

    def test_combined_read_scans_store_once_and_matches_separate_reads(self):
        from docpipe.core.job_management.application.services.node_stats_aggregator import NodeStatsAggregator

        store = _CountingStore(_sample_records())
        aggregator = NodeStatsAggregator(job_stats_store=store)

        aggregated, batch = aggregator.get_aggregated_and_batch_node_stats(job_id=JOB_ID, job_run_id=RUN_ID)

        assert store.get_node_stats_calls == 1
        assert store.get_batch_node_stats_calls == 0
        assert set(aggregated) == {NODE_1, NODE_2}
        assert set(batch) == {NODE_1, NODE_2}
        assert set(batch[NODE_1]) == {BATCH_1, BATCH_2}

        separate_store = _CountingStore(_sample_records())
        separate = NodeStatsAggregator(job_stats_store=separate_store)
        expected_aggregated = separate.get_aggregated_node_stats(job_id=JOB_ID, job_run_id=RUN_ID)
        expected_batch = separate.get_batch_node_stats(job_id=JOB_ID, job_run_id=RUN_ID)

        assert {k: (v.node_status, v.docs_completed_count) for k, v in aggregated.items()} == {
            k: (v.node_status, v.docs_completed_count) for k, v in expected_aggregated.items()
        }
        assert {n: sorted(b) for n, b in batch.items()} == {n: sorted(b) for n, b in expected_batch.items()}

    def test_get_job_with_both_flags_scans_once(self, tmp_path):
        """JobTrackerService.get_job(node+batch) uses one scan; output equals the filtered views."""
        from docpipe.core.job_management.adapters.services.job_tracker_service import JobTrackerService
        from docpipe.core.job_management.adapters.stores.json.json_job_stats_store import JsonJobStatsStore
        from docpipe.core.job_management.application.services.node_stats_aggregator import NodeStatsAggregator
        from docpipe.core.job_management.domain.models import JobStats

        store = JsonJobStatsStore(base_dir=tmp_path)
        store.store_job_stats(JobStats(job_id=JOB_ID, job_run_id=RUN_ID))
        for record in _sample_records():
            store.store_node_stats(job_run_id=RUN_ID, node_stats=record)
        service = JobTrackerService(
            job_stats_store=store, node_stats_aggregator=NodeStatsAggregator(job_stats_store=store)
        )

        job = service.get_job(job_run_id=RUN_ID, include_node_stats=True, include_batch_stats=True)

        assert set(job.node_stats) == {NODE_1, NODE_2}
        assert set(job.batch_node_stats) == {NODE_1, NODE_2}

        scoped = service.get_job_for_node(job_run_id=RUN_ID, node_id=NODE_1)
        assert set(scoped.node_stats) == {NODE_1}
        assert set(scoped.batch_node_stats) == {NODE_1}
        assert scoped.node_stats[NODE_1].docs_completed_count == job.node_stats[NODE_1].docs_completed_count
        assert set(scoped.batch_node_stats[NODE_1]) == set(job.batch_node_stats[NODE_1])


class TestPortDefaults:
    """Port default scoped methods preserve behaviour for stores/services without overrides."""

    def test_store_default_get_node_stats_for_node_filters_full_read(self):
        from docpipe.core.job_management.domain.ports import JobStatsStore

        class _Store(JobStatsStore):
            def __init__(self, records):
                self._records = records

            def get_node_stats(self, *, job_run_id):
                return deepcopy(self._records)

            def store_job_stats(self, job_stats):
                raise NotImplementedError

            def get_job_stats(self, job_run_id):
                raise NotImplementedError

            def store_node_stats(self, *, job_run_id, node_stats):
                raise NotImplementedError

            def get_batch_node_stats(self, *, job_run_id):
                raise NotImplementedError

            def get_failed_docs_for_batch(self, *, job_run_id, batch_id):
                raise NotImplementedError

            def bulk_store_node_stats(self, *, job_run_id, node_stats_list):
                raise NotImplementedError

            def atomic_increment_fields(self, job_run_id, increments, updates=None, jsonb_merges=None):
                raise NotImplementedError

            def get_node_stats_by_batch_and_node(self, job_run_id, node_id, batch_id=None):
                raise NotImplementedError

            def delete_job_stats(self, job_run_id):
                raise NotImplementedError

            def list_job_runs(self, job_id=None, job_ids=None, status=None, limit=100):
                raise NotImplementedError

            def count_job_runs(self, *, job_id=None, job_ids=None, status=None):
                raise NotImplementedError

        store = _Store(_sample_records())
        result = store.get_node_stats_for_node(job_run_id=RUN_ID, node_id=NODE_2)

        assert {r.id for r in result} == {NODE_2}
        assert len(result) == 2

    def test_job_run_manager_default_consumes_node_stats(self):
        from docpipe.core.job_management.domain.ports import JobRunManager

        class _Manager(JobRunManager):
            def create_job_run(self, *, job_id, job_config):
                return {}

            def get_job_run(self, *, job_id, job_run_id):
                return {}

            def update_job_run_status(self, *, job_run_id, status, job_run_stats=None):
                return None

            def cancel_job_run(self, *, job_run_id):
                return None

            def delete_job_run(self, *, job_run_id):
                return None

        assert _Manager().consumes_node_stats is True

    def test_default_job_run_manager_does_not_consume_node_stats(self):
        from docpipe.core.job_management.adapters.frameworks.default_job_run_manager import DefaultJobRunManager

        assert DefaultJobRunManager(job_stats_service=MagicMock()).consumes_node_stats is False


class _FakeManager:
    """Job run manager fake recording status updates."""

    def __init__(self, *, consumes):
        self.consumes_node_stats = consumes
        self.updates = []

    def update_job_run_status(self, *, job_run_id, status, job_run_stats=None):
        self.updates.append({"job_run_id": job_run_id, "status": status, "job_run_stats": job_run_stats})


class _FakeStatsService:
    """Job stats service fake counting full get_job reads."""

    def __init__(self):
        self.get_job_calls = 0
        self.get_job_for_node_calls = []
        self.update_doc_counts_calls = 0

    def get_job(self, *, job_run_id, include_node_stats=True, include_batch_stats=False):
        self.get_job_calls += 1
        job_stats = MagicMock()
        job_stats.model_dump.return_value = {"job_run_id": job_run_id, "node_stats": {"n1": {}}}
        job_stats.node_stats = {}
        job_stats.batch_node_stats = {}
        return job_stats

    def get_job_for_node(self, *, job_run_id, node_id):
        self.get_job_for_node_calls.append((job_run_id, node_id))
        job_stats = MagicMock()
        job_stats.node_stats = {}
        job_stats.batch_node_stats = {}
        return job_stats

    def update_doc_counts(self, **kwargs):
        self.update_doc_counts_calls += 1


class TestLazyFrameworkPayload:
    """Handler builds the node-stats payload only for consuming managers."""

    def _handler(self, *, service, manager):
        from docpipe.core.orchestration.flow_execution_event_handler import FlowExecutionEventHandler

        handler = FlowExecutionEventHandler(job_stats_service=service, job_run_manager=manager)
        handler.job_run_id = RUN_ID
        handler.common_log_arguments = {}
        return handler

    def test_no_manager_means_no_node_stats_read(self):
        service = _FakeStatsService()
        handler = self._handler(service=service, manager=None)

        handler._notify_framework_status(status="running", message="hello")

        assert service.get_job_calls == 0

    def test_non_consuming_manager_gets_message_only_no_read(self):
        service = _FakeStatsService()
        manager = _FakeManager(consumes=False)
        handler = self._handler(service=service, manager=manager)

        handler._notify_framework_status(status="failed", message="boom")

        assert service.get_job_calls == 0
        assert manager.updates == [{"job_run_id": RUN_ID, "status": "failed", "job_run_stats": {"message": "boom"}}]

    def test_consuming_manager_gets_full_payload(self):
        service = _FakeStatsService()
        manager = _FakeManager(consumes=True)
        handler = self._handler(service=service, manager=manager)

        handler._notify_framework_status(status="running")

        assert service.get_job_calls == 1
        assert manager.updates[0]["job_run_stats"]["node_stats"] == {"n1": {}}

    def test_after_step_without_manager_or_reporter_does_no_full_read(self):
        from docpipe.core.operators.abstract_operator import OperatorCategory

        service = _FakeStatsService()
        handler = self._handler(service=service, manager=None)

        handler.after_step_execution_complete(
            node_id=NODE_1,
            node_name="extract",
            operator_category=OperatorCategory.Extract,
            operator=MagicMock(),
            global_config={},
            is_last_step=False,
            metadata={},
            start_time=0,
            tables=None,
        )

        assert service.get_job_calls == 0
        assert service.update_doc_counts_calls == 1


class TestScopedOperatorSummary:
    """CLI summary reads only the current node's stats and prints identically."""

    def test_summary_uses_scoped_read_and_prints_node_stats(self):
        from docpipe.core.job_management.domain.models import JobStats, NodeStats
        from docpipe.core.operators.abstract_operator import OperatorCategory
        from docpipe.core.orchestration.flow_execution_event_handler import FlowExecutionEventHandler

        node_stats = NodeStats(id=NODE_1, name="extract", node_status="Completed", docs_completed_count=3)

        class _Service(_FakeStatsService):
            def get_job_for_node(self, *, job_run_id, node_id):
                self.get_job_for_node_calls.append((job_run_id, node_id))
                return JobStats(
                    job_id=JOB_ID,
                    job_run_id=job_run_id,
                    node_stats={node_id: node_stats},
                    batch_node_stats={},
                )

            def get_job(self, **kwargs):
                raise AssertionError("full scan used for CLI summary")

        class _Reporter:
            def __init__(self):
                self.summaries = []

            def print_operator_summary(self, *, step_name, node_stats, tables=None):
                self.summaries.append((step_name, node_stats))

        service = _Service()
        reporter = _Reporter()
        handler = FlowExecutionEventHandler(
            job_stats_service=service, job_run_manager=None, execution_reporter=reporter
        )
        handler.job_run_id = RUN_ID
        handler.common_log_arguments = {}

        handler.after_step_execution_complete(
            node_id=NODE_1,
            node_name="extract",
            operator_category=OperatorCategory.Extract,
            operator=MagicMock(),
            global_config={},
            is_last_step=False,
            metadata={},
            start_time=0,
            tables=None,
        )

        assert service.get_job_for_node_calls == [(RUN_ID, NODE_1)]
        assert reporter.summaries == [("extract", node_stats)]
