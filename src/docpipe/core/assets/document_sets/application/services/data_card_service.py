# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service that reads and writes the data card of a document set.

The card lives inside the stored ``DocumentSet``. Every write here is a read-modify-write of that
record, so it runs under the per-document-set lock (see ``document_set_locks``) and goes through
``repository.update``, which validates the record and bumps ``updated_at``.

The service knows nothing about operators, flows as definitions, or pyarrow. The operator layer
builds a ``DataCardRunRecord`` and this service merges it into the card.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from docpipe.core.assets.common.domain.ports.asset_repository import AssetRepository
from docpipe.core.assets.document_sets.application.services.document_set_locks import document_set_lock
from docpipe.core.assets.document_sets.domain.models.data_card import (
    DataCard,
    DataCardCurator,
    DataCardDocuments,
    DataCardFlow,
    DataCardFlowDetails,
    DataCardJob,
    DataCardRun,
)
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.core.models.actor_context import ActorContext
from docpipe.exceptions.docpipe_exceptions import DataCardAclLoweringException, DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.exceptions.error_messages import ValidationCodeMessages
from docpipe.utils.infrastructure.audit import audited
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

MAX_RUNS_PER_FLOW = 50
FLOW_TYPE_DOCPIPE = "docpipe_flow"

_NULLABLE_TEXT_FIELDS = ("purpose", "summary", "language", "collection_criteria")
_ACL_FIELD = "propagate_source_acls"
_CURATOR_FIELD = "curator"
_CURATOR_KEYS = frozenset(("id", "type"))
_UPDATABLE_FIELDS = frozenset((*_NULLABLE_TEXT_FIELDS, _CURATOR_FIELD, _ACL_FIELD))


@dataclass(frozen=True)
class DataCardRunRecord:
    """One recording of a flow run, as built by the operator layer.

    Attributes:
        flow_id: Flow identifier, or the flow name for an inline flow without an ID
        flow_name: Name of the flow definition at run time
        job_id: Job identifier
        run: The run entry to record; its ``id`` is the job run identifier
        documents_received: Rows the ``document_set`` node received in this recording
        documents_stored: Rows the node stored in this recording
        language: Language derived from the stored rows, or None
        propagate_source_acls: Value derived from the flow definition, or None when it could not be derived
    """

    flow_id: str
    flow_name: str | None
    job_id: str
    run: DataCardRun
    documents_received: int = 0
    documents_stored: int = 0
    language: str | None = None
    propagate_source_acls: bool | None = None


class DataCardService:
    """Reads and updates the data card of a document set.

    Attributes:
        _repository: Repository port for ``DocumentSet`` records.
    """

    def __init__(self, *, repository: AssetRepository[DocumentSet]) -> None:
        """Initialize the service.

        Args:
            repository: Repository port for ``DocumentSet`` records.
        """
        self._repository = repository

    def get_card(self, *, document_set_id: str) -> DataCard:
        """Return the data card of a document set; an empty card when none has been written.

        Args:
            document_set_id: Identifier of the document set.

        Returns:
            The stored card, or a new empty card.

        Raises:
            DocpipeException: 400 for an empty ID, 404 when the document set does not exist.
        """
        document_set = self._load(document_set_id=document_set_id)
        return document_set.data_card or DataCard()

    def record_run(self, *, document_set_id: str, run: DataCardRunRecord) -> DataCard:
        """Merge one recording of a run into the card and save it.

        The flow, job and run are found by ID and created when missing. A run that is already present
        is replaced, keeping its ``executed_at`` and adding this recording's counts to the job's
        documents. A new run sets them. The counts belong to the job, not to a run: a late recording of an
        earlier run of the same job adds to whatever the job's latest run left there. Retention is applied to the flow, ``language`` is set only
        while null, and ``propagate_source_acls`` is merged so that true is never lowered. The user
        managed fields are not touched.

        Args:
            document_set_id: Identifier of the document set.
            run: The recording to merge.

        Returns:
            The saved card.

        Raises:
            DocpipeException: 400 for an empty ID, 404 when the document set does not exist.
        """
        self._require_id(document_set_id=document_set_id)
        with document_set_lock(document_set_id=document_set_id):
            document_set = self._load(document_set_id=document_set_id)
            card = document_set.data_card or DataCard()

            flow = self._find_or_create_flow(card=card, run=run)
            job = self._find_or_create_job(flow=flow, job_id=run.job_id)
            recorded = self._merge_run(job=job, run=run)
            self._apply_retention(flow=flow, keep=recorded)

            if card.language is None and run.language:
                card.language = run.language
            card.propagate_source_acls = self._merge_acl_flag(
                stored=card.propagate_source_acls, derived=run.propagate_source_acls
            )

            document_set.data_card = card
            updated = self._repository.update(asset=document_set)
        logger.info("Recorded data card run for document set %s", document_set_id)
        return updated.data_card or card

    def raise_acl_flag(self, *, document_set_id: str) -> DataCard:
        """Set ``propagate_source_acls`` to true and save it, creating the card when the set has none.

        A stored true is left unchanged. Unlike ``record_run`` this is not best effort: every error
        propagates, so a caller can refuse to write rows whose protection could not be recorded.

        Args:
            document_set_id: Identifier of the document set.

        Returns:
            The saved card.

        Raises:
            DocpipeException: 400 for an empty ID, 404 when the document set does not exist.
        """
        self._require_id(document_set_id=document_set_id)
        with document_set_lock(document_set_id=document_set_id):
            document_set = self._load(document_set_id=document_set_id)
            card = document_set.data_card or DataCard()
            if card.propagate_source_acls is True:
                return card

            card.propagate_source_acls = True
            document_set.data_card = card
            updated = self._repository.update(asset=document_set)
        logger.info("Raised the ACL flag of document set %s", document_set_id)
        return updated.data_card or card

    @audited(action="document_set.data_card.update", target=lambda a: str(a["document_set_id"]))
    def update_descriptive_fields(
        self, *, document_set_id: str, updates: dict[str, Any], actor: ActorContext | None
    ) -> DataCard:
        """Apply the keys of a caller's update to the card and save it.

        Only the keys present in ``updates`` are applied. A null clears ``purpose``, ``summary``,
        ``curator``, ``language`` or ``collection_criteria``. ``propagate_source_acls`` accepts true or
        false only: true is always accepted, false only while the stored value is null or false. Every
        key is checked before any is applied, so a refused update changes nothing.

        Args:
            document_set_id: Identifier of the document set.
            updates: The keys the caller sent.
            actor: The caller, for the audit record.

        Returns:
            The saved card.

        Raises:
            DocpipeException: 400 for an empty ID, an unknown key (such as ``flows``) or a value of the
                wrong type, including a null ``propagate_source_acls``; 404 when the document set does
                not exist.
            DataCardAclLoweringException: 409 when the update would lower a true flag to false.
        """
        self._validate_updates(updates=updates)
        self._require_id(document_set_id=document_set_id)

        with document_set_lock(document_set_id=document_set_id):
            document_set = self._load(document_set_id=document_set_id)
            card = document_set.data_card or DataCard()

            if updates.get(_ACL_FIELD) is False and card.propagate_source_acls is True:
                raise DataCardAclLoweringException

            for key in _NULLABLE_TEXT_FIELDS:
                if key in updates:
                    setattr(card, key, updates[key])
            if _CURATOR_FIELD in updates:
                card.curator = self._build_curator(value=updates[_CURATOR_FIELD])
            if _ACL_FIELD in updates:
                card.propagate_source_acls = updates[_ACL_FIELD]

            document_set.data_card = card
            updated = self._repository.update(asset=document_set)
        logger.info("Updated data card fields of document set %s", document_set_id)
        return updated.data_card or card

    @staticmethod
    def _validate_updates(*, updates: dict[str, Any]) -> None:
        """Refuse an update with an unknown key or a value of the wrong type, without echoing values."""
        unknown = sorted(set(updates) - _UPDATABLE_FIELDS)
        if unknown:
            raise DocpipeException(
                f"Fields cannot be updated: {', '.join(unknown)}",
                status_code=400,
                error_code=ErrorCode.DOCUMENT_SET_INVALID_DATA,
            )
        for key in _NULLABLE_TEXT_FIELDS:
            if key in updates and updates[key] is not None and not isinstance(updates[key], str):
                raise DocpipeException(
                    f"{key} must be a string or null", status_code=400, error_code=ErrorCode.DOCUMENT_SET_INVALID_DATA
                )
        if _CURATOR_FIELD in updates and updates[_CURATOR_FIELD] is not None:
            curator = updates[_CURATOR_FIELD]
            if (
                not isinstance(curator, dict)
                or set(curator) - _CURATOR_KEYS
                or any(
                    value is not None and not isinstance(value, str)
                    for value in (curator.get("id"), curator.get("type"))
                )
            ):
                raise DocpipeException(
                    "curator must be an object with string id and type, or null",
                    status_code=400,
                    error_code=ErrorCode.DOCUMENT_SET_INVALID_DATA,
                )
        if _ACL_FIELD in updates and not isinstance(updates[_ACL_FIELD], bool):
            raise DocpipeException(
                f"{_ACL_FIELD} must be true or false", status_code=400, error_code=ErrorCode.DOCUMENT_SET_INVALID_DATA
            )

    @staticmethod
    def _build_curator(*, value: Any) -> DataCardCurator | None:
        """Build a curator from an already validated value; None clears it."""
        return None if value is None else DataCardCurator.from_dict(data=value)

    @staticmethod
    def _merge_acl_flag(*, stored: bool | None, derived: bool | None) -> bool | None:
        """Merge the derived flag into the stored one: true replaces null and false, false replaces null."""
        if derived is None:
            return stored
        if stored is True or derived is True:
            return True
        return derived if stored is None else stored

    @staticmethod
    def _find_or_create_flow(*, card: DataCard, run: DataCardRunRecord) -> DataCardFlow:
        """Return the flow entry with the record's flow ID, adding one when missing."""
        for flow in card.flows:
            if flow.details.id == run.flow_id:
                return flow
        flow = DataCardFlow(
            type=FLOW_TYPE_DOCPIPE, details=DataCardFlowDetails(id=run.flow_id, name=run.flow_name or run.flow_id)
        )
        card.flows.append(flow)
        return flow

    @staticmethod
    def _find_or_create_job(*, flow: DataCardFlow, job_id: str) -> DataCardJob:
        """Return the job entry with the given ID, adding one when missing."""
        for job in flow.details.jobs:
            if job.id == job_id:
                return job
        job = DataCardJob(id=job_id)
        flow.details.jobs.append(job)
        return job

    @staticmethod
    def _merge_run(*, job: DataCardJob, run: DataCardRunRecord) -> DataCardRun:
        """Replace the run with the same ID, or append it, and update the job's document counts.

        Returns:
            The run entry as stored in the job.
        """
        for index, existing in enumerate(job.runs):
            if existing.id == run.run.id:
                replacement = replace(run.run, executed_at=existing.executed_at or run.run.executed_at)
                DataCardService._keep_entity_tables(existing=existing, replacement=replacement)
                job.runs[index] = replacement
                documents = job.documents or DataCardDocuments()
                job.documents = DataCardDocuments(
                    input_count=(documents.input_count or 0) + run.documents_received,
                    processed_count=(documents.processed_count or 0) + run.documents_stored,
                )
                return replacement
        job.runs.append(run.run)
        job.documents = DataCardDocuments(input_count=run.documents_received, processed_count=run.documents_stored)
        return run.run

    @staticmethod
    def _keep_entity_tables(*, existing: DataCardRun, replacement: DataCardRun) -> None:
        """Add the entity tables of earlier batches, because each batch only knows its own document types."""
        earlier = {
            operator.node_id: operator.derivative_store.entities
            for operator in existing.operators
            if operator.derivative_store and operator.derivative_store.entities
        }
        for operator in replacement.operators:
            store = operator.derivative_store
            if store is None or store.entities is None:
                continue
            missing = [table for table in earlier.get(operator.node_id, []) if table not in store.entities]
            store.entities = sorted(missing + store.entities, key=lambda table: table.path or "")

    @staticmethod
    def _apply_retention(*, flow: DataCardFlow, keep: DataCardRun) -> None:
        """Keep at most ``MAX_RUNS_PER_FLOW`` runs in the flow, dropping the oldest and then empty jobs.

        The run just recorded is never a candidate; it is matched by identity, not by value. A run whose
        ``executed_at`` cannot be parsed counts as the oldest, so bad data cannot pin the list.
        """
        total = sum(len(job.runs) for job in flow.details.jobs)
        excess = total - MAX_RUNS_PER_FLOW
        if excess <= 0:
            return
        entries = [
            (DataCardService._start_time(value=run.executed_at), job, run)
            for job in flow.details.jobs
            for run in job.runs
            if run is not keep
        ]
        entries.sort(key=lambda entry: entry[0])
        for _, job, run in entries[:excess]:
            job.runs = [candidate for candidate in job.runs if candidate is not run]
        flow.details.jobs = [job for job in flow.details.jobs if job.runs]

    @staticmethod
    def _start_time(*, value: str | None) -> datetime:
        """Parse an RFC 3339 timestamp, returning the earliest possible time when it cannot be parsed."""
        earliest = datetime.min.replace(tzinfo=UTC)
        if not value:
            return earliest
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return earliest
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @staticmethod
    def _require_id(*, document_set_id: str) -> None:
        """Raise 400 for an empty ID, before a lock is taken for it."""
        if not document_set_id or not document_set_id.strip():
            raise DocpipeException(
                "document_set_id cannot be empty", status_code=400, error_code=ErrorCode.DOCUMENT_SET_INVALID_DATA
            )

    def _load(self, *, document_set_id: str) -> DocumentSet:
        """Load the document set, raising 400 for an empty ID and 404 when it does not exist."""
        self._require_id(document_set_id=document_set_id)
        document_set = self._repository.find_by_id(asset_id=document_set_id)
        if document_set is None:
            raise DocpipeException(
                ValidationCodeMessages.DOCUMENT_SET_NOT_FOUND.format(document_set_id=document_set_id),
                status_code=404,
                error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
            )
        return document_set
