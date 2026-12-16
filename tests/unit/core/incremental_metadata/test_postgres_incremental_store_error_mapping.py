# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for exception mapping and no-op paths of the PostgreSQL incremental metadata store.

CI has no PostgreSQL server, so the store runs against an autospec'd SQLAlchemy engine and connection.
"""

import logging
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, create_autospec, patch

import psycopg2.errors
import pytest
import sqlalchemy.exc
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection, CursorResult, Engine
from sqlalchemy.sql.dml import Update

from docpipe.core.incremental_metadata.adapters.stores.postgres.postgres_incremental_store import (
    PostgresIncrementalMetadataStore,
)
from docpipe.core.incremental_metadata.domain.models import IncrementalMetadataRecord
from docpipe.exceptions import FlowExecutionFailedException, JobStatsStoreInitializationException, LockTimeoutError

_MODULE = "docpipe.core.incremental_metadata.adapters.stores.postgres.postgres_incremental_store"
_CONNECTION_STRING = "postgresql+psycopg2://user:secret@db/docpipe"  # pragma: allowlist secret


@pytest.fixture
def connection() -> MagicMock:
    """Connection double handed out by the engine's begin() and connect() context managers."""
    return create_autospec(Connection, instance=True)


@pytest.fixture
def engine(*, connection) -> MagicMock:
    """Engine double whose transactions yield ``connection``."""
    engine = create_autospec(Engine, instance=True)
    engine.begin.return_value.__enter__.return_value = connection
    engine.begin.return_value.__exit__.return_value = False
    engine.connect.return_value.__enter__.return_value = connection
    engine.connect.return_value.__exit__.return_value = False
    return engine


@pytest.fixture
def store(*, engine, connection) -> PostgresIncrementalMetadataStore:
    """Store built on the engine double, with the bootstrap calls of __init__ cleared afterwards."""
    with (
        patch(f"{_MODULE}.get_postgres_connection_string", return_value=_CONNECTION_STRING),
        patch(f"{_MODULE}.create_postgres_engine", return_value=engine),
        patch(f"{_MODULE}.create_session_factory", return_value=MagicMock()),
    ):
        store = PostgresIncrementalMetadataStore(config={"password": "secret"})  # pragma: allowlist secret
    engine.reset_mock()
    connection.reset_mock()
    return store


@pytest.fixture
def no_sleep(mocker) -> MagicMock:
    """Make the retry decorator's back-off sleeps instant and observable."""
    return mocker.patch("time.sleep")


def _record(doc_id: str) -> IncrementalMetadataRecord:
    """Build a minimal record for job-1."""
    return IncrementalMetadataRecord(job_id="job-1", doc_id=doc_id, job_run_id="run-1")


class TestInitErrorPassthrough:
    """__init__ does not re-wrap an initialization error raised by its collaborators."""

    def test_initialization_exception_from_engine_helper_propagates_unchanged(self):
        """A JobStatsStoreInitializationException from engine creation reaches the caller as the same object."""
        original = JobStatsStoreInitializationException(message="pool settings rejected", store_type="postgres")

        with (
            patch(f"{_MODULE}.get_postgres_connection_string", return_value=_CONNECTION_STRING),
            patch(f"{_MODULE}.create_postgres_engine", side_effect=original),
        ):
            with pytest.raises(JobStatsStoreInitializationException) as exc_info:
                PostgresIncrementalMetadataStore(config={"password": "secret"})  # pragma: allowlist secret

        assert exc_info.value is original
        assert "PostgreSQL initialization failed" not in str(exc_info.value)


class TestWriteErrorMapping:
    """Errors inside a write transaction that are not lock timeouts."""

    @pytest.mark.parametrize(
        "orig",
        [
            None,
            SimpleNamespace(pgcode="40P01"),
            psycopg2.errors.DeadlockDetected("deadlock detected"),
        ],
        ids=["no-driver-error", "other-pgcode", "other-psycopg2-error"],
    )
    def test_operational_error_that_is_not_a_lock_timeout_is_not_retried(
        self, *, store, engine, connection, no_sleep, orig
    ):
        """An OperationalError without SQLSTATE 55P03 becomes FlowExecutionFailedException on the first attempt."""
        op_err = sqlalchemy.exc.OperationalError("UPDATE ...", {}, orig)
        connection.execute.side_effect = op_err

        with pytest.raises(
            FlowExecutionFailedException, match=re.escape("Failed to upsert records for job_id=job-1")
        ) as exc_info:
            store.upsert_records(job_id="job-1", job_run_id="run-1", records=[_record("doc-1")])

        assert not isinstance(exc_info.value, LockTimeoutError)
        assert exc_info.value.__cause__ is op_err
        assert engine.begin.call_count == 1
        no_sleep.assert_not_called()

    def test_flow_exception_inside_the_transaction_is_not_wrapped_again(self, *, store, connection):
        """A FlowExecutionFailedException raised inside the transaction reaches the caller as the same object."""
        original = FlowExecutionFailedException("already reported")
        connection.execute.side_effect = original

        with pytest.raises(FlowExecutionFailedException) as exc_info:
            store.clear(job_id="job-1")

        assert exc_info.value is original


class TestUnmarkSoftDeletedDocs:
    """No-op and logging behaviour of unmark_soft_deleted_docs()."""

    def test_empty_doc_id_list_does_not_open_a_transaction(self, *, store, engine):
        """doc_ids=[] returns without touching the database."""
        store.unmark_soft_deleted_docs(job_id="job-1", doc_ids=[])

        engine.begin.assert_not_called()
        engine.connect.assert_not_called()

    @pytest.mark.parametrize(
        ("rowcount", "expected_messages"),
        [(0, []), (1, ["Unmarked 1 soft-deleted docs for job_id=job-1"])],
        ids=["nothing-unmarked", "one-unmarked"],
    )
    def test_logs_only_when_rows_were_unmarked(self, *, store, connection, caplog, rowcount, expected_messages):
        """One UPDATE clears deleted for the given ids of the job; "Unmarked" is logged only if it changed rows."""
        result = create_autospec(CursorResult, instance=True)
        result.rowcount = rowcount
        connection.execute.return_value = result

        with caplog.at_level(logging.INFO, logger="INCREMENTAL_METADATA_POSTGRES"):
            store.unmark_soft_deleted_docs(job_id="job-1", doc_ids=["doc-1"])

        updates = [c for c in connection.execute.call_args_list if isinstance(c.args[0], Update)]
        assert len(updates) == 1
        compiled = updates[0].args[0].compile(dialect=postgresql.dialect())
        assert compiled.params["deleted"] is False
        assert "job-1" in compiled.params.values()
        assert updates[0].args[1] == {"doc_ids": ["doc-1"]}
        messages = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Unmarked")]
        assert messages == expected_messages
