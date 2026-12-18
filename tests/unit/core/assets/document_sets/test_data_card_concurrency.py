# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Concurrency tests: writers of one document set never lose each other's change."""

import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pyarrow as pa
import pytest

from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_sets.application.services.data_card_service import (
    DataCardRunRecord,
    DataCardService,
)
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCardRun
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet

SET_ID = "set-1"
_JOIN_SECONDS = 60


class _FakeStorage:
    """Stands in for the data store: metrics only, with a small pause that widens the race window."""

    def exists(self, *, attachment_ref: object) -> bool:
        return True

    def get_metrics(self, *, attachment_ref: object) -> dict[str, int]:
        time.sleep(0.005)
        return {"total_documents": 1, "total_size_bytes": 1, "total_pages": 1}

    def store(self, *, doc_set_name: str, data: pa.Table) -> object:
        return object()


class _FakeAttachments:
    def get(self, *, asset_id: str) -> object:
        return object()

    def save(self, *, asset_id: str, data: object) -> None:
        return None


@pytest.fixture
def repository(tmp_path: Path) -> LocalAssetRepository:
    repo = LocalAssetRepository(asset_type=DocumentSet, storage_path=str(tmp_path / "sets"))
    repo.save(asset=DocumentSet(asset_id=SET_ID, name="Carded"))
    return repo


@pytest.fixture
def card_service(repository) -> DataCardService:
    return DataCardService(repository=repository)


@pytest.fixture
def set_service(repository) -> DocumentSetService:
    return DocumentSetService(
        metadata_repository=repository, data_store=_FakeStorage(), attachment_repository=_FakeAttachments()
    )


def _record(*, flow_id: str = "flow-1", run_id: str) -> DataCardRunRecord:
    return DataCardRunRecord(
        flow_id=flow_id,
        flow_name=flow_id,
        job_id="job-1",
        run=DataCardRun(id=run_id, executed_at="2026-01-01T00:00:00Z", duration=1),
        documents_received=1,
        documents_stored=1,
    )


def _run_together(*, targets: list[Callable[[], None]]) -> list[BaseException]:
    barrier = threading.Barrier(len(targets))
    failures: list[BaseException] = []

    def wrap(target: Callable[[], None]) -> Callable[[], None]:
        def run() -> None:
            try:
                barrier.wait(_JOIN_SECONDS)
                target()
            except BaseException as exc:
                failures.append(exc)

        return run

    threads = [threading.Thread(target=wrap(target)) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(_JOIN_SECONDS)
    assert not any(thread.is_alive() for thread in threads), "a writer did not finish"
    return failures


def test_twenty_threads_recording_different_runs_keep_all_runs(card_service: DataCardService) -> None:
    failures = _run_together(
        targets=[
            partial(card_service.record_run, document_set_id=SET_ID, run=_record(run_id=f"run-{number}"))
            for number in range(20)
        ]
    )

    card = card_service.get_card(document_set_id=SET_ID)
    assert failures == []
    assert sorted(run.id for run in card.flows[0].details.jobs[0].runs) == sorted(f"run-{n}" for n in range(20))


def test_two_flows_recording_in_parallel_keep_both(card_service: DataCardService) -> None:
    failures = _run_together(
        targets=[
            partial(card_service.record_run, document_set_id=SET_ID, run=_record(flow_id=flow, run_id=flow))
            for flow in ("flow-a", "flow-b")
        ]
    )

    card = card_service.get_card(document_set_id=SET_ID)
    assert failures == []
    assert sorted(flow.details.id for flow in card.flows) == ["flow-a", "flow-b"]


def test_micro_batches_of_one_run_leave_one_entry_with_summed_counts(card_service: DataCardService) -> None:
    failures = _run_together(
        targets=[lambda: card_service.record_run(document_set_id=SET_ID, run=_record(run_id="run-1"))] * 10
    )

    job = card_service.get_card(document_set_id=SET_ID).flows[0].details.jobs[0]
    assert failures == []
    assert len(job.runs) == 1
    assert job.documents is not None
    assert (job.documents.input_count, job.documents.processed_count) == (10, 10)


def test_metrics_refresh_racing_a_recording_keeps_the_run(
    card_service: DataCardService, set_service: DocumentSetService
) -> None:
    targets: list[Callable[[], None]] = []
    for number in range(10):
        targets.append(lambda: set_service.compute_and_update_metrics(document_set_id=SET_ID))
        targets.append(partial(card_service.record_run, document_set_id=SET_ID, run=_record(run_id=f"run-{number}")))

    failures = _run_together(targets=targets)

    card = card_service.get_card(document_set_id=SET_ID)
    assert failures == []
    assert len(card.flows[0].details.jobs[0].runs) == 10


def test_description_update_racing_a_recording_keeps_both(
    card_service: DataCardService, set_service: DocumentSetService
) -> None:
    targets: list[Callable[[], None]] = [
        lambda: set_service.update_document_set(document_set_id=SET_ID, description="updated")
    ]
    targets.extend(
        partial(card_service.record_run, document_set_id=SET_ID, run=_record(run_id=f"run-{number}"))
        for number in range(10)
    )

    failures = _run_together(targets=targets)

    stored = set_service.get_document_set(document_set_id=SET_ID)
    assert failures == []
    assert stored.description == "updated"
    assert stored.data_card is not None
    assert len(stored.data_card.flows[0].details.jobs[0].runs) == 10


def test_store_data_racing_a_recording_keeps_the_run(
    card_service: DataCardService, set_service: DocumentSetService
) -> None:
    table = pa.table({"id": ["a"]})
    targets: list[Callable[[], None]] = []
    for number in range(10):
        targets.append(partial(set_service.store_data, document_set_id=SET_ID, data=table))
        targets.append(partial(card_service.record_run, document_set_id=SET_ID, run=_record(run_id=f"run-{number}")))

    failures = _run_together(targets=targets)

    stored = set_service.get_document_set(document_set_id=SET_ID)
    assert failures == []
    assert stored.total_documents == 1
    assert stored.data_card is not None
    assert len(stored.data_card.flows[0].details.jobs[0].runs) == 10


def test_descriptive_update_racing_a_recording_keeps_both(card_service: DataCardService) -> None:
    targets: list[Callable[[], None]] = [
        partial(
            card_service.update_descriptive_fields,
            document_set_id=SET_ID,
            updates={"purpose": "Contracts", "propagate_source_acls": True},
            actor=None,
        )
    ]
    targets.extend(
        partial(card_service.record_run, document_set_id=SET_ID, run=_record(run_id=f"run-{number}"))
        for number in range(10)
    )

    failures = _run_together(targets=targets)

    card = card_service.get_card(document_set_id=SET_ID)
    assert failures == []
    assert card.purpose == "Contracts"
    assert card.propagate_source_acls is True
    assert len(card.flows[0].details.jobs[0].runs) == 10
