# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for no-op paths and parquet I/O failures of the filesystem incremental metadata store."""

import re
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from docpipe.core.incremental_metadata.adapters.stores.filesystem import FilesystemIncrementalMetadataStore
from docpipe.core.incremental_metadata.domain.models import IncrementalMetadataRecord
from docpipe.exceptions import FlowExecutionFailedException

JOB_ID = "job-1"


@pytest.fixture
def store(*, tmp_path):
    """Filesystem store rooted in a temporary directory."""
    return FilesystemIncrementalMetadataStore(config={"base_dir": str(tmp_path), "lock_timeout": 5.0})


@pytest.fixture
def parquet_path(*, tmp_path) -> Path:
    """Location of the parquet file of JOB_ID inside the store's base_dir."""
    return tmp_path / JOB_ID / "inc_update_metadata" / "inc_update_metadata.parquet"


@pytest.fixture
def populated_store(*, store):
    """Store holding doc-1 (active) and doc-2 (soft-deleted) for JOB_ID."""
    store.upsert_records(
        job_id=JOB_ID,
        job_run_id="run-1",
        records=[
            IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-1", modified_time=1000, job_run_id="run-1"),
            IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-2", modified_time=2000, job_run_id="run-1"),
        ],
    )
    assert store.mark_missing_docs_as_deleted(job_id=JOB_ID, doc_ids=["doc-1"]) == {"doc-2"}
    return store


def _state(store: FilesystemIncrementalMetadataStore) -> tuple[dict, set[str]]:
    """Return (processed docs, soft-deleted doc ids) of JOB_ID."""
    return store.get_processed_docs(job_id=JOB_ID), store.get_soft_deleted_doc_ids(job_id=JOB_ID)


class TestParquetIoErrors:
    """Read and write failures are reported as FlowExecutionFailedException."""

    def test_unreadable_parquet_file_raises_flow_exception(self, *, store, parquet_path):
        """A corrupt parquet file makes reads fail with FlowExecutionFailedException naming the job."""
        parquet_path.parent.mkdir(parents=True)
        parquet_path.write_bytes(b"this is not a parquet file")

        with pytest.raises(
            FlowExecutionFailedException, match=re.escape(f"Failed to read parquet file for job_id={JOB_ID}")
        ) as exc_info:
            store.get_processed_docs(job_id=JOB_ID)

        assert exc_info.value.__cause__ is not None

    def test_failed_write_removes_partial_temp_file_and_keeps_data(self, *, populated_store, parquet_path, monkeypatch):
        """A write that fails after creating the temp file removes it and leaves the stored data unchanged."""
        before = _state(populated_store)

        def _write_partial_then_fail(table, where, **kwargs):
            Path(where).write_bytes(b"partial")
            raise OSError("disk full")

        with monkeypatch.context() as patched:
            patched.setattr(pq, "write_table", _write_partial_then_fail)
            with pytest.raises(FlowExecutionFailedException, match="disk full"):
                populated_store.upsert_records(
                    job_id=JOB_ID,
                    job_run_id="run-2",
                    records=[IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-3", job_run_id="run-2")],
                )

        assert not parquet_path.with_suffix(".tmp").exists()
        assert _state(populated_store) == before


class TestNoOpWrites:
    """Write methods that have nothing to change leave the parquet file untouched."""

    @pytest.mark.parametrize(
        "doc_ids",
        [["doc-1", "doc-2"], ["doc-1"]],
        ids=["all-listed", "only-already-deleted-missing"],
    )
    def test_mark_missing_docs_returns_empty_set_when_nothing_to_delete(
        self, *, populated_store, parquet_path, doc_ids
    ):
        """When every unlisted doc is already soft-deleted, nothing is marked and the file is not rewritten."""
        before = _state(populated_store)
        inode = parquet_path.stat().st_ino

        assert populated_store.mark_missing_docs_as_deleted(job_id=JOB_ID, doc_ids=doc_ids) == set()

        assert parquet_path.stat().st_ino == inode
        assert _state(populated_store) == before

    @pytest.mark.parametrize(
        "doc_ids",
        [[], ["doc-1"], ["unknown-doc"]],
        ids=["empty-list", "not-soft-deleted", "unknown-doc"],
    )
    def test_unmark_without_matching_soft_deleted_docs_changes_nothing(self, *, populated_store, parquet_path, doc_ids):
        """An empty list or ids that are not soft-deleted unmark nothing and do not rewrite the file."""
        before = _state(populated_store)
        inode = parquet_path.stat().st_ino

        populated_store.unmark_soft_deleted_docs(job_id=JOB_ID, doc_ids=doc_ids)

        assert parquet_path.stat().st_ino == inode
        assert _state(populated_store) == before

    def test_unmark_all_without_soft_deleted_docs_changes_nothing(self, *, populated_store, parquet_path):
        """doc_ids=None on a job without soft-deleted docs does not rewrite the file."""
        populated_store.purge_soft_deleted_docs(job_id=JOB_ID)
        inode = parquet_path.stat().st_ino

        populated_store.unmark_soft_deleted_docs(job_id=JOB_ID)

        assert parquet_path.stat().st_ino == inode
        assert _state(populated_store) == ({"doc-1": {"modified_time": 1000, "job_run_id": "run-1"}}, set())

    def test_purge_without_soft_deleted_docs_does_not_rewrite_the_file(self, *, store, parquet_path):
        """Purging a job whose records are all active keeps the file and its records as they are."""
        store.upsert_records(
            job_id=JOB_ID,
            job_run_id="run-1",
            records=[IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-1", modified_time=1, job_run_id="run-1")],
        )
        inode = parquet_path.stat().st_ino

        store.purge_soft_deleted_docs(job_id=JOB_ID)

        assert parquet_path.stat().st_ino == inode
        assert _state(store) == ({"doc-1": {"modified_time": 1, "job_run_id": "run-1"}}, set())

    @pytest.mark.parametrize(
        ("method_name", "kwargs"),
        [
            ("unmark_soft_deleted_docs", {}),
            ("purge_soft_deleted_docs", {}),
            ("delete_docs", {"doc_ids": ["doc-1"]}),
        ],
    )
    def test_write_methods_on_job_without_data_create_no_parquet_file(
        self, *, store, parquet_path, method_name, kwargs
    ):
        """On a job that has no stored data these write methods return without creating a parquet file."""
        getattr(store, method_name)(job_id=JOB_ID, **kwargs)

        assert not parquet_path.exists()
        assert _state(store) == ({}, set())


class TestRemovingTheLastRecords:
    """Purge and clear when no records remain."""

    def test_purge_of_only_soft_deleted_records_removes_the_file(self, *, store, parquet_path):
        """When every record is soft-deleted, purge removes the parquet file and the job reads as empty."""
        store.upsert_records(
            job_id=JOB_ID,
            job_run_id="run-1",
            records=[IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-1", job_run_id="run-1")],
        )
        store.mark_missing_docs_as_deleted(job_id=JOB_ID, doc_ids=[])

        store.purge_soft_deleted_docs(job_id=JOB_ID)

        assert not parquet_path.exists()
        assert _state(store) == ({}, set())

    def test_clear_of_job_directory_without_parquet_file_succeeds(self, *, populated_store, parquet_path):
        """clear() on a job whose directory exists but whose parquet file is gone succeeds and leaves it empty."""
        populated_store.delete_docs(job_id=JOB_ID, doc_ids=["doc-1", "doc-2"])
        assert parquet_path.parent.is_dir()
        assert not parquet_path.exists()

        populated_store.clear(job_id=JOB_ID)

        assert not parquet_path.exists()
        assert _state(populated_store) == ({}, set())


class TestEmptyBaseDir:
    """An empty base_dir is treated like a missing one (regression test for #864)."""

    def test_empty_base_dir_writes_under_the_default_data_path(self, *, tmp_path, monkeypatch):
        """With base_dir "" the records land under DOCPIPE_DATA_PATH, not in the current working directory."""
        data_root = tmp_path / "data"
        working_dir = tmp_path / "cwd"
        working_dir.mkdir()
        monkeypatch.setenv("DOCPIPE_DATA_PATH", str(data_root))
        monkeypatch.chdir(working_dir)
        empty_store = FilesystemIncrementalMetadataStore(config={"base_dir": "", "lock_timeout": 5.0})

        empty_store.upsert_records(
            job_id=JOB_ID,
            job_run_id="run-1",
            records=[IncrementalMetadataRecord(job_id=JOB_ID, doc_id="doc-1", modified_time=1000, job_run_id="run-1")],
        )

        assert (data_root / JOB_ID / "inc_update_metadata" / "inc_update_metadata.parquet").is_file()
        assert not (working_dir / JOB_ID).exists()
