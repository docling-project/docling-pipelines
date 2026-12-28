# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DataCardService against real repositories."""

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_sets.application.services import data_card_service as module
from docpipe.core.assets.document_sets.application.services.data_card_service import (
    MAX_RUNS_PER_FLOW,
    DataCardRunRecord,
    DataCardService,
)
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardCurator,
    DataCardDerivativeStore,
    DataCardEntityTable,
    DataCardOperator,
    DataCardRun,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.models.actor_context import ActorContext
from docpipe.exceptions.docpipe_exceptions import DataCardAclLoweringException, DocpipeException
from docpipe.storage import StorageFactory

SET_ID = "set-1"


class _AuditCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.fixture
def audit_lines() -> Iterator[list[str]]:
    handler = _AuditCapture()
    audit_logger = logging.getLogger("docpipe.audit")
    previous_level, previous_propagate = audit_logger.level, audit_logger.propagate
    audit_logger.setLevel(logging.INFO)
    audit_logger.propagate = False
    audit_logger.addHandler(handler)
    yield handler.messages
    audit_logger.removeHandler(handler)
    audit_logger.setLevel(previous_level)
    audit_logger.propagate = previous_propagate


@pytest.fixture(params=["local", "duckdb"])
def repository(request: pytest.FixtureRequest, tmp_path: Path):
    if request.param == "local":
        repo = LocalAssetRepository(asset_type=DocumentSet, storage_path=str(tmp_path / "sets"))
    else:
        database_path = str(tmp_path / "test.db")
        storage = StorageFactory.create_key_value_storage(storage_type="duckdb", database_path=database_path)
        repo = DuckDBAssetRepository(asset_type=DocumentSet, key_value_storage=storage, database_path=database_path)
    repo.save(asset=DocumentSet(asset_id=SET_ID, name="Carded"))
    return repo


@pytest.fixture
def service(repository) -> DataCardService:
    return DataCardService(repository=repository)


def _record(
    *,
    flow_id: str = "flow-1",
    flow_name: str | None = "Ingest",
    job_id: str = "job-1",
    run_id: str = "run-1",
    executed_at: str = "2026-01-01T00:00:00Z",
    received: int = 5,
    stored: int = 5,
    language: str | None = None,
    acl: bool | None = False,
    operator_type: str = "ingest_source",
) -> DataCardRunRecord:
    return DataCardRunRecord(
        flow_id=flow_id,
        flow_name=flow_name,
        job_id=job_id,
        run=DataCardRun(
            id=run_id, executed_at=executed_at, duration=1, operators=[DataCardOperator(type=operator_type)]
        ),
        documents_received=received,
        documents_stored=stored,
        language=language,
        propagate_source_acls=acl,
    )


def _runs(*, card: DataCard, flow_index: int = 0) -> list[DataCardRun]:
    return [run for job in card.flows[flow_index].details.jobs for run in job.runs]


class TestRecordRun:
    def test_first_run_creates_flow_job_and_run(self, service: DataCardService) -> None:
        card = service.record_run(document_set_id=SET_ID, run=_record())

        flow = card.flows[0]
        assert (flow.type, flow.details.id, flow.details.name) == ("docpipe_flow", "flow-1", "Ingest")
        assert flow.details.jobs[0].id == "job-1"
        assert flow.details.jobs[0].name is None
        assert flow.details.jobs[0].runs[0].id == "run-1"

    def test_card_is_persisted(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record())

        assert len(service.get_card(document_set_id=SET_ID).flows) == 1

    def test_second_flow_is_appended(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record())
        card = service.record_run(document_set_id=SET_ID, run=_record(flow_id="flow-2", flow_name="Other"))

        assert [flow.details.id for flow in card.flows] == ["flow-1", "flow-2"]
        assert len(_runs(card=card, flow_index=0)) == 1

    def test_new_run_joins_existing_job(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record())
        card = service.record_run(document_set_id=SET_ID, run=_record(run_id="run-2"))

        assert len(card.flows[0].details.jobs) == 1
        assert [run.id for run in _runs(card=card)] == ["run-1", "run-2"]

    def test_same_run_is_replaced_and_keeps_executed_at(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(executed_at="2026-01-01T00:00:00Z"))
        service.record_run(document_set_id=SET_ID, run=_record(executed_at="2026-02-02T00:00:00Z"))
        card = service.record_run(
            document_set_id=SET_ID, run=_record(executed_at="2026-03-03T00:00:00Z", operator_type="chunker")
        )

        runs = _runs(card=card)
        assert len(runs) == 1
        assert runs[0].executed_at == "2026-01-01T00:00:00Z"
        assert runs[0].operators[0].type == "chunker"

    def test_inline_flow_is_keyed_by_name(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(flow_id="adhoc-docs", flow_name="adhoc-docs"))
        card = service.record_run(
            document_set_id=SET_ID, run=_record(flow_id="adhoc-docs", flow_name="adhoc-docs", run_id="run-2")
        )

        assert len(card.flows) == 1
        assert (card.flows[0].details.id, card.flows[0].details.name) == ("adhoc-docs", "adhoc-docs")
        assert len(_runs(card=card)) == 2

    def test_missing_flow_name_falls_back_to_id(self, service: DataCardService) -> None:
        card = service.record_run(document_set_id=SET_ID, run=_record(flow_id="abc", flow_name=None))

        assert card.flows[0].details.name == "abc"


class TestDocumentCounts:
    def test_micro_batches_of_one_run_are_summed(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(received=6, stored=6))
        card = service.record_run(document_set_id=SET_ID, run=_record(received=4, stored=3))

        documents = card.flows[0].details.jobs[0].documents
        assert documents is not None
        assert (documents.input_count, documents.processed_count) == (10, 9)
        assert (documents.input_size, documents.processed_size) == (None, None)
        assert len(_runs(card=card)) == 1

    def test_entity_tables_of_every_batch_are_kept(self, service: DataCardService) -> None:
        def batch(*tables: str) -> DataCardRunRecord:
            record = _record(operator_type="entity_store")
            record.run.operators[0].node_id = "store"
            record.run.operators[0].derivative_store = DataCardDerivativeStore(
                name="duckdb", entities=[DataCardEntityTable(name=table, path=table) for table in tables]
            )
            return record

        service.record_run(document_set_id=SET_ID, run=batch("entity_Invoice"))
        service.record_run(document_set_id=SET_ID, run=batch("entity_Contract", "entity_Invoice"))
        card = service.record_run(document_set_id=SET_ID, run=batch())

        store = _runs(card=card)[0].operators[0].derivative_store
        assert [entity.name for entity in store.entities] == ["entity_Contract", "entity_Invoice"]

    def test_sizes_of_an_imported_card_do_not_survive_a_recording(self, service: DataCardService, repository) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(received=2, stored=2))
        stored = repository.find_by_id(asset_id=SET_ID)
        documents = stored.data_card.flows[0].details.jobs[0].documents
        documents.input_size, documents.processed_size = 1000, 900
        repository.update(asset=stored)

        card = service.record_run(document_set_id=SET_ID, run=_record(received=3, stored=3))

        documents = card.flows[0].details.jobs[0].documents
        assert documents is not None
        assert (documents.input_count, documents.processed_count) == (5, 5)
        assert (documents.input_size, documents.processed_size) == (None, None)

    def test_new_run_replaces_the_counts(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(received=10, stored=10))
        card = service.record_run(document_set_id=SET_ID, run=_record(run_id="run-2", received=3, stored=3))

        documents = card.flows[0].details.jobs[0].documents
        assert documents is not None
        assert (documents.input_count, documents.processed_count) == (3, 3)


class TestRetention:
    def test_oldest_run_is_dropped_at_the_limit(self, service: DataCardService) -> None:
        for number in range(MAX_RUNS_PER_FLOW):
            service.record_run(
                document_set_id=SET_ID,
                run=_record(run_id=f"run-{number}", executed_at=f"2026-01-01T00:{number:02d}:00Z"),
            )

        card = service.record_run(
            document_set_id=SET_ID, run=_record(run_id="run-new", executed_at="2026-06-01T00:00:00Z")
        )

        ids = [run.id for run in _runs(card=card)]
        assert len(ids) == MAX_RUNS_PER_FLOW
        assert "run-new" in ids
        assert "run-0" not in ids
        assert "run-1" in ids

    def test_job_left_without_runs_is_removed(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 2)
        service.record_run(
            document_set_id=SET_ID, run=_record(job_id="job-a", run_id="a", executed_at="2026-01-01T00:00:00Z")
        )
        service.record_run(
            document_set_id=SET_ID, run=_record(job_id="job-b", run_id="b", executed_at="2026-02-01T00:00:00Z")
        )
        card = service.record_run(
            document_set_id=SET_ID, run=_record(job_id="job-b", run_id="c", executed_at="2026-03-01T00:00:00Z")
        )

        assert [job.id for job in card.flows[0].details.jobs] == ["job-b"]
        assert [run.id for run in _runs(card=card)] == ["b", "c"]

    def test_unparsable_executed_at_counts_as_oldest(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 2)
        service.record_run(document_set_id=SET_ID, run=_record(run_id="bad", executed_at="not a date"))
        service.record_run(document_set_id=SET_ID, run=_record(run_id="b", executed_at="2026-02-01T00:00:00Z"))
        card = service.record_run(document_set_id=SET_ID, run=_record(run_id="c", executed_at="2026-03-01T00:00:00Z"))

        assert [run.id for run in _runs(card=card)] == ["b", "c"]

    def test_retention_is_per_flow(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 1)
        service.record_run(
            document_set_id=SET_ID, run=_record(flow_id="f1", run_id="a", executed_at="2026-01-01T00:00:00Z")
        )
        card = service.record_run(
            document_set_id=SET_ID, run=_record(flow_id="f2", run_id="b", executed_at="2026-02-01T00:00:00Z")
        )

        assert len(_runs(card=card, flow_index=0)) == 1
        assert len(_runs(card=card, flow_index=1)) == 1

    def test_the_run_just_recorded_is_never_dropped(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 1)
        service.record_run(document_set_id=SET_ID, run=_record(run_id="a", executed_at="2026-01-01T00:00:00Z"))
        card = service.record_run(document_set_id=SET_ID, run=_record(run_id="b", executed_at="garbage"))

        assert [run.id for run in _runs(card=card)] == ["b"]

    def test_retention_orders_runs_across_time_zones(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 2)
        # 05:00+05:00 is 00:00Z, which is older than 01:00Z even though "05:00" sorts after "01:00".
        service.record_run(document_set_id=SET_ID, run=_record(run_id="older", executed_at="2026-01-01T05:00:00+05:00"))
        service.record_run(document_set_id=SET_ID, run=_record(run_id="newer", executed_at="2026-01-01T01:00:00Z"))
        card = service.record_run(document_set_id=SET_ID, run=_record(run_id="new", executed_at="2026-01-02T00:00:00Z"))

        assert [run.id for run in _runs(card=card)] == ["newer", "new"]

    def test_runs_equal_in_value_are_told_apart_by_identity(self, service: DataCardService, monkeypatch) -> None:
        monkeypatch.setattr(module, "MAX_RUNS_PER_FLOW", 2)
        for job_id in ("job-a", "job-b"):
            service.record_run(document_set_id=SET_ID, run=_record(job_id=job_id, run_id="same"))
        card = service.record_run(document_set_id=SET_ID, run=_record(job_id="job-c", run_id="same"))

        assert [job.id for job in card.flows[0].details.jobs] == ["job-b", "job-c"]


class TestRunReplacement:
    def test_missing_executed_at_is_filled_from_the_new_recording(self, service: DataCardService) -> None:
        first = _record()
        first.run.executed_at = None  # type: ignore[assignment]
        service.record_run(document_set_id=SET_ID, run=first)

        card = service.record_run(document_set_id=SET_ID, run=_record(executed_at="2026-05-05T00:00:00Z"))

        assert _runs(card=card)[0].executed_at == "2026-05-05T00:00:00Z"

    def test_replacement_does_not_alias_the_stored_documents(self, service: DataCardService) -> None:
        first = service.record_run(document_set_id=SET_ID, run=_record())
        first_documents = first.flows[0].details.jobs[0].documents

        service.record_run(document_set_id=SET_ID, run=_record())

        assert first_documents is not None
        assert first_documents.input_count == 5


class TestDerivedFields:
    def test_language_is_set_when_null(self, service: DataCardService) -> None:
        card = service.record_run(document_set_id=SET_ID, run=_record(language="en"))

        assert card.language == "en"

    def test_existing_language_is_kept(self, service: DataCardService) -> None:
        service.update_descriptive_fields(document_set_id=SET_ID, updates={"language": "de"}, actor=None)
        card = service.record_run(document_set_id=SET_ID, run=_record(language="en"))

        assert card.language == "de"

    @pytest.mark.parametrize(
        ("sequence", "expected"),
        [
            ([None], None),
            ([False], False),
            ([True], True),
            ([False, True], True),
            ([True, False], True),
            ([None, False], False),
            ([True, None, False], True),
        ],
    )
    def test_acl_flag_merge(self, service: DataCardService, sequence: list[bool | None], expected: bool | None) -> None:
        card = DataCard()
        for number, derived in enumerate(sequence):
            card = service.record_run(document_set_id=SET_ID, run=_record(run_id=f"run-{number}", acl=derived))

        assert card.propagate_source_acls is expected

    def test_user_fields_are_untouched_by_recording(self, service: DataCardService) -> None:
        service.update_descriptive_fields(
            document_set_id=SET_ID,
            updates={
                "purpose": "p",
                "summary": "s",
                "collection_criteria": "c",
                "curator": {"id": "alice", "type": "user"},
            },
            actor=None,
        )

        card = service.record_run(document_set_id=SET_ID, run=_record(language="en", acl=True))

        assert (card.purpose, card.summary, card.collection_criteria) == ("p", "s", "c")
        assert card.curator == DataCardCurator(id="alice", type="user")


class TestRaiseAclFlag:
    @pytest.mark.parametrize("stored", [None, False])
    def test_null_and_false_are_raised_to_true(self, service: DataCardService, stored: bool | None) -> None:
        if stored is not None:
            service.record_run(document_set_id=SET_ID, run=_record(acl=stored))

        card = service.raise_acl_flag(document_set_id=SET_ID)

        assert card.propagate_source_acls is True
        assert service.get_card(document_set_id=SET_ID).propagate_source_acls is True

    def test_true_is_left_unchanged(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(acl=True))

        card = service.raise_acl_flag(document_set_id=SET_ID)

        assert card.propagate_source_acls is True
        assert len(card.flows) == 1

    def test_card_is_created_for_a_set_without_one(self, service: DataCardService) -> None:
        card = service.raise_acl_flag(document_set_id=SET_ID)

        assert card == DataCard(propagate_source_acls=True)

    def test_other_card_fields_are_kept(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(acl=False, language="en"))

        card = service.raise_acl_flag(document_set_id=SET_ID)

        assert card.language == "en"
        assert len(_runs(card=card)) == 1

    def test_unknown_set_returns_404(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            service.raise_acl_flag(document_set_id="missing")

        assert excinfo.value.status_code == 404

    def test_repository_error_propagates_and_leaves_the_flag(
        self, service: DataCardService, repository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(acl=False))

        def _fail(**_: Any) -> None:
            raise RuntimeError("storage down")

        monkeypatch.setattr(repository, "update", _fail)
        with pytest.raises(RuntimeError):
            service.raise_acl_flag(document_set_id=SET_ID)
        monkeypatch.undo()

        assert service.get_card(document_set_id=SET_ID).propagate_source_acls is False


class TestUnknownSet:
    def test_record_run_returns_404(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            service.record_run(document_set_id="missing", run=_record())

        assert excinfo.value.status_code == 404

    def test_get_card_returns_404(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            service.get_card(document_set_id="missing")

        assert excinfo.value.status_code == 404

    def test_unknown_ids_leave_no_lock_behind(self, service: DataCardService) -> None:
        import gc

        from docpipe.core.assets.document_sets.application.services import document_set_locks

        before = len(document_set_locks._locks)
        for number in range(50):
            with pytest.raises(DocpipeException):
                service.record_run(document_set_id=f"missing-{number}", run=_record())
        gc.collect()

        assert len(document_set_locks._locks) <= before

    @pytest.mark.parametrize("document_set_id", ["", "   "])
    def test_empty_id_is_refused_before_a_lock_is_taken(
        self, service: DataCardService, document_set_id: str, monkeypatch
    ) -> None:
        def _no_lock(*, document_set_id: str) -> None:
            raise AssertionError("no lock for an empty id")

        monkeypatch.setattr(module, "document_set_lock", _no_lock)

        for call in (
            lambda: service.record_run(document_set_id=document_set_id, run=_record()),
            lambda: service.raise_acl_flag(document_set_id=document_set_id),
            lambda: service.update_descriptive_fields(document_set_id=document_set_id, updates={}, actor=None),
        ):
            with pytest.raises(DocpipeException) as excinfo:
                call()
            assert excinfo.value.status_code == 400

    def test_empty_id_returns_400(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            service.get_card(document_set_id=" ")

        assert excinfo.value.status_code == 400

    def test_get_card_of_a_set_without_card_is_empty(self, service: DataCardService) -> None:
        assert service.get_card(document_set_id=SET_ID) == DataCard()


class TestUpdateDescriptiveFields:
    @staticmethod
    def _update(service: DataCardService, **updates: Any) -> DataCard:
        return service.update_descriptive_fields(document_set_id=SET_ID, updates=updates, actor=None)

    def test_omitted_fields_are_left_unchanged(self, service: DataCardService) -> None:
        self._update(service, purpose="p", summary="s")

        card = self._update(service, purpose="new")

        assert (card.purpose, card.summary) == ("new", "s")

    @pytest.mark.parametrize("field", ["purpose", "summary", "language", "collection_criteria"])
    def test_null_clears_a_text_field(self, service: DataCardService, field: str) -> None:
        self._update(service, **{field: "value"})

        card = self._update(service, **{field: None})

        assert getattr(card, field) is None

    def test_null_clears_the_curator(self, service: DataCardService) -> None:
        self._update(service, curator={"id": "alice", "type": "user"})

        assert self._update(service, curator=None).curator is None

    def test_curator_is_set(self, service: DataCardService) -> None:
        card = self._update(service, curator={"id": "alice", "type": "user"})

        assert card.curator == DataCardCurator(id="alice", type="user")

    def test_card_is_created_on_first_update(self, service: DataCardService) -> None:
        card = self._update(service, purpose="p")

        assert card.purpose == "p"
        assert service.get_card(document_set_id=SET_ID).purpose == "p"

    def test_cleared_language_is_derived_again(self, service: DataCardService) -> None:
        self._update(service, language="de")
        self._update(service, language=None)

        assert service.record_run(document_set_id=SET_ID, run=_record(language="en")).language == "en"

    def test_flows_cannot_be_updated(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            self._update(service, purpose="p", flows=[])

        assert excinfo.value.status_code == 400
        assert service.get_card(document_set_id=SET_ID) == DataCard()

    def test_unknown_key_is_refused(self, service: DataCardService) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            self._update(service, owner="x")

        assert excinfo.value.status_code == 400

    @pytest.mark.parametrize(
        "updates",
        [
            {"purpose": 5},
            {"curator": "alice"},
            {"curator": {"id": 3}},
            {"curator": {"type": 123}},
            {"curator": {"id": "a", "role": "owner"}},
            {"propagate_source_acls": "yes"},
            {"propagate_source_acls": 1},
            {"propagate_source_acls": 0},
        ],
    )
    def test_wrong_types_are_refused(self, service: DataCardService, updates: dict[str, Any]) -> None:
        with pytest.raises(DocpipeException) as excinfo:
            self._update(service, **updates)

        assert excinfo.value.status_code == 400

    def test_a_refused_update_changes_nothing(self, service: DataCardService) -> None:
        self._update(service, purpose="p", propagate_source_acls=True)

        with pytest.raises(DataCardAclLoweringException):
            self._update(service, purpose="changed", propagate_source_acls=False)

        card = service.get_card(document_set_id=SET_ID)
        assert (card.purpose, card.propagate_source_acls) == ("p", True)


class TestAclFlagUpdate:
    @staticmethod
    def _update(service: DataCardService, value: Any) -> DataCard:
        return service.update_descriptive_fields(
            document_set_id=SET_ID, updates={"propagate_source_acls": value}, actor=None
        )

    def test_false_is_accepted_from_null(self, service: DataCardService) -> None:
        assert self._update(service, False).propagate_source_acls is False

    def test_false_is_accepted_from_false(self, service: DataCardService) -> None:
        self._update(service, False)

        assert self._update(service, False).propagate_source_acls is False

    @pytest.mark.parametrize("stored", [None, False, True])
    def test_true_is_always_accepted(self, service: DataCardService, stored: bool | None) -> None:
        if stored is not None:
            self._update(service, stored)

        assert self._update(service, True).propagate_source_acls is True

    def test_true_to_false_is_refused(self, service: DataCardService) -> None:
        self._update(service, True)

        with pytest.raises(DataCardAclLoweringException) as excinfo:
            self._update(service, False)

        assert excinfo.value.status_code == 409
        assert service.get_card(document_set_id=SET_ID).propagate_source_acls is True

    def test_null_is_refused(self, service: DataCardService) -> None:
        self._update(service, True)

        with pytest.raises(DocpipeException) as excinfo:
            self._update(service, None)

        assert excinfo.value.status_code == 400
        assert service.get_card(document_set_id=SET_ID).propagate_source_acls is True

    def test_recorded_true_cannot_be_lowered_by_update(self, service: DataCardService) -> None:
        service.record_run(document_set_id=SET_ID, run=_record(acl=True))

        with pytest.raises(DataCardAclLoweringException):
            self._update(service, False)


class TestAudit:
    ACTOR = ActorContext(username="alice", roles=frozenset({"editor"}))

    def test_success_is_audited_without_values(self, service: DataCardService, audit_lines: list[str]) -> None:
        service.update_descriptive_fields(
            document_set_id=SET_ID, updates={"purpose": "confidential note"}, actor=self.ACTOR
        )

        assert audit_lines == [
            f"AUDIT user=alice action=document_set.data_card.update target={SET_ID} outcome=success status=-"
        ]
        assert "confidential note" not in audit_lines[0]

    def test_unknown_set_is_audited_as_failed_404(self, service: DataCardService, audit_lines: list[str]) -> None:
        with pytest.raises(DocpipeException):
            service.update_descriptive_fields(document_set_id="missing", updates={"purpose": "x"}, actor=self.ACTOR)

        assert audit_lines == [
            "AUDIT user=alice action=document_set.data_card.update target=missing outcome=failed status=404"
        ]

    def test_lowering_is_audited_as_failed_409(self, service: DataCardService, audit_lines: list[str]) -> None:
        service.update_descriptive_fields(document_set_id=SET_ID, updates={"propagate_source_acls": True}, actor=None)
        audit_lines.clear()

        with pytest.raises(DataCardAclLoweringException):
            service.update_descriptive_fields(
                document_set_id=SET_ID, updates={"propagate_source_acls": False}, actor=self.ACTOR
            )

        assert audit_lines == [
            f"AUDIT user=alice action=document_set.data_card.update target={SET_ID} outcome=failed status=409"
        ]

    def test_recording_is_not_audited(self, service: DataCardService, audit_lines: list[str]) -> None:
        service.record_run(document_set_id=SET_ID, run=_record())

        assert audit_lines == []
