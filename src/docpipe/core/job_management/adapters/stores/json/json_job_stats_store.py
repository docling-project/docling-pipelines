# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
JsonJobStatsStore - Filesystem-based storage adapter

Production-grade filesystem persistence implementation of JobStatsStore port.
Process-safe and thread-safe with file-level locking for concurrent micro-batch execution.

File Layout:
    /data/job_stats/
        {job_run_id}/
            job_stats.json          # Job-level statistics (contains job_id)
            node_stats/
                <node_id>_<batch_id>.json  # Batch-scoped node stats (micro-batching)
                <node_id>.json             # Non-batch node stats (e.g., ingest operator)
            .locks/                 # Lock files directory
                job_stats.lock      # Lock for job_stats.json
                node_stats.lock     # Lock for node_stats operations
"""

import json
import shutil
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Any

import portalocker

from docpipe.core.constants.constants import ExecutionStatus
from docpipe.core.job_management.domain.models import JobStats, NodeStats
from docpipe.core.job_management.domain.ports import JobStatsStore
from docpipe.exceptions.docpipe_exceptions import (
    JobStatsStoreAtomicUpdateException,
    JobStatsStoreDeleteException,
    JobStatsStoreReadException,
    JobStatsStoreWriteException,
)
from docpipe.utils.infrastructure.filesystem import get_data_path
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Constants
JOB_STATS_DIR_NAME = "job_stats"
JOB_STATS_SUBDIR = f"/{JOB_STATS_DIR_NAME}"


class JsonJobStatsStore(JobStatsStore):
    """
    Process-safe and thread-safe JSON file-based storage for job statistics.

    Features:
    - File-level locking using portalocker library for concurrent access
    - Human-readable JSON files for inspection
    - Deterministic file layout per job_run_id
    - Atomic writes using temp files
    - No pickle dependencies
    - Supports concurrent micro-batch execution

    File Structure:
    - /data/job_stats/{job_run_id}/job_stats.json: Job-level statistics (contains job_id)
    - /data/job_stats/{job_run_id}/node_stats/<node_id>_<batch_id>.json: Batch-scoped node stats
    - /data/job_stats/{job_run_id}/node_stats/<node_id>.json: Non-batch node stats
    - /data/job_stats/{job_run_id}/.locks/: Lock files directory

    Concurrency Safety:
    - File-level locks prevent race conditions across processes/threads
    - Separate locks for job_stats and node_stats operations
    - Atomic writes prevent partial file corruption
    - Lock timeout prevents deadlocks
    """

    def __init__(self, *, base_dir: str | Path | None = None, lock_timeout: float = 30.0):
        """
        Initialize JSON storage with deterministic base path and lock timeout.

        If ``base_dir`` is provided, the store appends ``job_stats`` unless the path already
        ends with ``job_stats``. Otherwise falls back to
        [`get_data_path()`](src/docpipe_app/backend/common/util/infrastructure/filesystem.py:13)
        with the ``/job_stats`` sub-directory.

        Args:
            base_dir: Optional explicit storage root for job stats
            lock_timeout: Maximum time to wait for lock acquisition (seconds)
        """
        if base_dir is None:
            resolved_base_dir = Path(get_data_path(sub_dir=JOB_STATS_SUBDIR))
        else:
            resolved = Path(base_dir)
            if resolved.name == JOB_STATS_DIR_NAME:
                resolved_base_dir = resolved
                legacy_dir = resolved.parent
            else:
                resolved_base_dir = resolved / JOB_STATS_DIR_NAME
                legacy_dir = resolved
            self._warn_if_legacy_runs_exist(legacy_dir=legacy_dir, new_dir=resolved_base_dir)

        self._base_dir = resolved_base_dir
        self._lock_timeout = lock_timeout

        logger.info("JsonJobStatsStore initialized: base_dir=%s, lock_timeout=%ss", self._base_dir, lock_timeout)

    @staticmethod
    def _warn_if_legacy_runs_exist(*, legacy_dir: Path, new_dir: Path) -> None:
        """Warn when run directories from the old layout sit directly under ``legacy_dir``.

        Before the ``job_stats`` suffix rule, runs were written to ``<base_dir>/<job_run_id>/``. Those runs
        are no longer listed, so the operator must move them (see ADVANCED_CONFIGURATION.md, "Breaking
        Changes from Storage Normalization").

        Args:
            legacy_dir: The directory the old layout wrote run directories to.
            new_dir: The directory the store now reads run directories from.
        """
        try:
            legacy_runs = sum(
                1 for entry in legacy_dir.iterdir() if entry.is_dir() and (entry / "job_stats.json").is_file()
            )
        except OSError:
            return
        if legacy_runs:
            logger.warning(
                "Found %s job run director(ies) with job_stats.json directly under %s. Runs are now read from "
                "%s and these are not listed. Move them as described in docs/guides/ADVANCED_CONFIGURATION.md "
                "(Breaking Changes from Storage Normalization).",
                legacy_runs,
                legacy_dir,
                new_dir,
            )

    def _get_job_dir(self, *, job_run_id: str) -> Path:
        """Get directory path for a specific job run: /data/job_stats/{job_run_id}/"""
        return self._base_dir / job_run_id

    def _get_locks_dir(self, *, job_run_id: str) -> Path:
        """Get locks directory for a specific job run."""
        locks_dir = self._get_job_dir(job_run_id=job_run_id) / ".locks"
        locks_dir.mkdir(parents=True, exist_ok=True)
        return locks_dir

    def _get_node_stats_dir(self, *, job_run_id: str) -> Path:
        """Get node stats directory for a specific job run."""
        return self._get_job_dir(job_run_id=job_run_id) / "node_stats"

    def _get_job_stats_path(self, *, job_run_id: str) -> Path:
        """Get file path for job stats."""
        return self._get_job_dir(job_run_id=job_run_id) / "job_stats.json"

    def _get_job_stats_lock_path(self, *, job_run_id: str) -> Path:
        """Get lock file path for job stats."""
        return self._get_locks_dir(job_run_id=job_run_id) / "job_stats.lock"

    def _get_node_stats_lock_path(self, *, job_run_id: str) -> Path:
        """Get lock file path for node stats operations."""
        return self._get_locks_dir(job_run_id=job_run_id) / "node_stats.lock"

    def _get_node_stats_path(self, *, job_run_id: str, node_id: str, batch_id: str | None = None) -> Path:
        """Get file path for node stats."""
        node_stats_dir = self._get_node_stats_dir(job_run_id=job_run_id)

        if batch_id is not None:
            filename = f"{node_id}_{batch_id}.json"
        else:
            filename = f"{node_id}.json"

        return node_stats_dir / filename

    def _atomic_write_json(self, *, path: Path, data: dict[str, Any]) -> None:
        """
        Atomically write JSON data to file.

        Uses temp file + rename for atomic operation.

        Args:
            path: Target file path
            data: Data to write as JSON
        """
        path.parent.mkdir(parents=True, exist_ok=True)

        temp_path = path.with_suffix(".tmp")
        try:
            with Path(temp_path).open("w", encoding="utf-8") as f:
                json.dump(
                    data,
                    f,
                    indent=2,
                    ensure_ascii=False,
                    default=lambda obj: obj.value if isinstance(obj, Enum) else str(obj),
                )

            # Atomic rename
            temp_path.replace(path)
        except Exception as e:
            if temp_path.exists():
                temp_path.unlink()
            raise JobStatsStoreWriteException(
                message=f"Failed to write JSON file {path}: {e}", job_run_id=None, operation="atomic_write"
            ) from e

    def _read_json(self, *, path: Path) -> dict[str, Any] | None:
        """
        Read JSON data from file.

        Args:
            path: File path to read

        Returns:
            Parsed JSON data or None if file doesn't exist
        """
        if not path.exists():
            return None

        try:
            with Path(path).open(encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error("Failed to read JSON file %s: %s", path, e)
            raise JobStatsStoreReadException(
                message=f"Failed to read JSON file {path}: {e}", job_run_id=None, operation="read_json"
            ) from e

    def _read_job_stats_unlocked(self, *, job_run_id: str) -> "JobStats | None":
        """Read job stats from disk without acquiring the file lock.

        Must only be called from within a block that already holds the job-stats
        file lock for ``job_run_id``.
        """
        path = self._get_job_stats_path(job_run_id=job_run_id)
        data = self._read_json(path=path)
        if data is None:
            return None
        try:
            return JobStats(**data)
        except Exception as e:
            logger.error("Failed to parse job stats from %s: %s", path, e)
            raise JobStatsStoreReadException(
                message=f"Failed to parse job stats: {e}", job_run_id=job_run_id, operation="get_job_stats"
            ) from e

    def _write_job_stats_unlocked(self, *, job_stats: "JobStats") -> None:
        """Write job stats to disk without acquiring the file lock.

        Must only be called from within a block that already holds the job-stats
        file lock for ``job_stats.job_run_id``.
        """
        path = self._get_job_stats_path(job_run_id=job_stats.job_run_id)
        data = job_stats.model_dump(exclude={"node_stats", "batch_node_stats"})
        self._atomic_write_json(path=path, data=data)

    def store_job_stats(self, job_stats: JobStats) -> None:
        """
        Store job-level statistics with file-level locking.

        Stores JobStats as JSON, excluding nested node_stats to avoid duplication.

        Args:
            job_stats: Job statistics to store

        Raises:
            IOError: If storage operation fails
            TimeoutError: If lock cannot be acquired
        """
        job_run_id = job_stats.job_run_id
        lock_path = self._get_job_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                self._write_job_stats_unlocked(job_stats=job_stats)
                logger.debug("Stored job stats: job_run_id=%s", job_run_id)
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreWriteException(
                message=f"Failed to acquire lock for job stats write: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="store_job_stats",
            ) from e
        except Exception as e:
            logger.error("Failed to store job stats: %s", e)
            raise JobStatsStoreWriteException(
                message=f"Failed to store job stats: {e}", job_run_id=job_run_id, operation="store_job_stats"
            ) from e

    def get_job_stats(self, job_run_id: str) -> JobStats | None:
        """
        Retrieve job-level statistics with file-level locking.

        Args:
            job_run_id: Job run identifier

        Returns:
            JobStats if found, None otherwise
        """
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to read or protect; do not create the run directory and lock files on a read.
            return None

        lock_path = self._get_job_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                return self._read_job_stats_unlocked(job_run_id=job_run_id)
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreReadException(
                message=f"Failed to acquire lock for job stats read: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="get_job_stats",
            ) from e

    def store_node_stats(self, *, job_run_id: str, node_stats: NodeStats) -> None:
        """
        Store node-level statistics with file-level locking.

        Args:
            job_run_id: Job run identifier (globally unique)
            node_stats: Node statistics to store

        Raises:
            IOError: If storage operation fails
            TimeoutError: If lock cannot be acquired
        """
        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                node_id = node_stats.id
                batch_id = getattr(node_stats, "batch_id", None)

                path = self._get_node_stats_path(job_run_id=job_run_id, node_id=node_id, batch_id=batch_id)
                data = node_stats.model_dump(by_alias=True)

                self._atomic_write_json(path=path, data=data)

                logger.debug("Stored node stats: job_run_id=%s, node_id=%s, batch_id=%s", job_run_id, node_id, batch_id)
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreWriteException(
                message=f"Failed to acquire lock for node stats write: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="store_node_stats",
            ) from e
        except Exception as e:
            logger.error("Failed to store node stats: %s", e)
            raise JobStatsStoreWriteException(
                message=f"Failed to store node stats: {e}", job_run_id=job_run_id, operation="store_node_stats"
            ) from e

    def get_node_stats(self, *, job_run_id: str) -> list[NodeStats]:
        """
        Retrieve ALL node statistics records (NO AGGREGATION) with file-level locking.

        Returns a flat list of all node stats (batch and non-batch).
        Aggregation is handled by NodeStatsAggregator service layer.

        Args:
            job_run_id: Job run identifier (globally unique)

        Returns:
            List of ALL NodeStats records
        """
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to read or protect; do not create the run directory and lock files on a read.
            return []

        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                result: list[NodeStats] = []
                node_stats_dir = self._get_node_stats_dir(job_run_id=job_run_id)

                if not node_stats_dir.exists():
                    return result

                try:
                    # Read all JSON files in node_stats directory
                    for json_file in node_stats_dir.glob("*.json"):
                        data = self._read_json(path=json_file)
                        if data:
                            node_stats = NodeStats(**data)
                            result.append(node_stats)

                    logger.debug("Retrieved %s node stats records: job_run_id=%s", len(result), job_run_id)
                    return result
                except Exception as e:
                    logger.error("Failed to read node stats: %s", e)
                    raise JobStatsStoreReadException(
                        message=f"Failed to read node stats: {e}", job_run_id=job_run_id, operation="get_node_stats"
                    ) from e
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreReadException(
                message=f"Failed to acquire lock for node stats read: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="get_node_stats",
            ) from e

    def get_node_stats_for_node(self, *, job_run_id: str, node_id: str) -> list[NodeStats]:
        """
        Retrieve node statistics records scoped to a single node.

        Only files for this node are read: the non-batch file
        ``<node_id>.json`` and batch files ``<node_id>_<batch_id>.json``.
        Directory entries are listed to find them, but no other node's
        files are opened or validated.

        Args:
            job_run_id: Job run identifier (globally unique)
            node_id: Node identifier to scope the read to

        Returns:
            List of NodeStats records for that node

        Raises:
            JobStatsStoreReadException: If read operation fails
        """

        def _matches(filename: str) -> bool:
            return filename == f"{node_id}.json" or filename.startswith(f"{node_id}_")

        records = self._read_scoped_node_stats(
            job_run_id=job_run_id, operation="get_node_stats_for_node", matcher=_matches
        )
        return [record for record in records if record.id == node_id]

    def _read_scoped_node_stats(
        self, *, job_run_id: str, operation: str, matcher: Callable[[str], bool]
    ) -> list[NodeStats]:
        """Read and validate only the node-stats files whose names match ``matcher``."""
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to read or protect; do not create the run directory and lock files on a read.
            return []

        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                result: list[NodeStats] = []
                node_stats_dir = self._get_node_stats_dir(job_run_id=job_run_id)

                if not node_stats_dir.exists():
                    return result

                try:
                    for json_file in sorted(node_stats_dir.glob("*.json")):
                        if not matcher(json_file.name):
                            continue
                        data = self._read_json(path=json_file)
                        if data:
                            result.append(NodeStats(**data))

                    logger.debug(
                        "Retrieved %s scoped node stats records: job_run_id=%s, operation=%s",
                        len(result),
                        job_run_id,
                        operation,
                    )
                    return result
                except Exception as e:
                    logger.error("Failed to read scoped node stats: %s", e)
                    raise JobStatsStoreReadException(
                        message=f"Failed to read scoped node stats: {e}",
                        job_run_id=job_run_id,
                        operation=operation,
                    ) from e
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreReadException(
                message=f"Failed to acquire lock for scoped node stats read: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation=operation,
            ) from e

    def get_batch_node_stats(self, *, job_run_id: str) -> dict[str, dict[str, NodeStats]]:
        """
        Retrieve batch-level node statistics for micro-batching with file-level locking.

        Returns nested dictionary grouped by node_id, then batch_id.
        Used for detailed batch-level progress tracking.

        Args:
            job_run_id: Job run identifier (globally unique)

        Returns:
            Nested dict: {node_id: {batch_id: NodeStats}}
        """
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to read or protect; do not create the run directory and lock files on a read.
            return {}

        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                result: dict[str, dict[str, NodeStats]] = {}
                node_stats_dir = self._get_node_stats_dir(job_run_id=job_run_id)

                if not node_stats_dir.exists():
                    return result

                try:
                    # Read all JSON files with batch_id pattern
                    for json_file in node_stats_dir.glob("*_*.json"):
                        data = self._read_json(path=json_file)
                        if data:
                            node_stats = NodeStats(**data)
                            batch_id = getattr(node_stats, "batch_id", None)

                            if batch_id is not None:
                                node_id = node_stats.id
                                if node_id not in result:
                                    result[node_id] = {}
                                result[node_id][batch_id] = node_stats

                    logger.debug("Retrieved batch node stats: job_run_id=%s, nodes=%s", job_run_id, len(result))
                    return result
                except Exception as e:
                    logger.error("Failed to read batch node stats: %s", e)
                    raise JobStatsStoreReadException(
                        message=f"Failed to read batch node stats: {e}",
                        job_run_id=job_run_id,
                        operation="get_batch_node_stats",
                    ) from e
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreReadException(
                message=f"Failed to acquire lock for batch node stats read: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="get_batch_node_stats",
            ) from e

    def get_failed_docs_for_batch(self, *, job_run_id: str, batch_id: str) -> list[str]:
        """
        Retrieve failed document IDs for all nodes in a single batch.

        Only files for this batch (``<node_id>_<batch_id>.json``) are read,
        honouring the port's "scoped to one batch" contract; other batches'
        files are not opened.
        """
        try:
            suffix = f"_{batch_id}.json"
            records = self._read_scoped_node_stats(
                job_run_id=job_run_id,
                operation="get_failed_docs_for_batch",
                matcher=lambda filename: filename.endswith(suffix),
            )
            failed_doc_ids: list[str] = []
            for record in records:
                if getattr(record, "batch_id", None) != batch_id:
                    continue
                failed_docs = getattr(record, "failed_docs", None)
                if failed_docs:
                    failed_doc_ids.extend(failed_docs)
            return failed_doc_ids
        except JobStatsStoreReadException:
            raise
        except Exception as e:
            raise JobStatsStoreReadException(
                message=f"Failed to get failed docs for batch: {e}",
                job_run_id=job_run_id,
                operation="get_failed_docs_for_batch",
            ) from e

    def try_store_node_stats(self, *, job_run_id: str, node_stats: NodeStats, lock_timeout: float) -> bool:
        """Store node statistics with a caller-supplied lock timeout.

        Unlike ``store_node_stats``, this method returns ``False`` instead of
        raising when the lock cannot be acquired within ``lock_timeout`` seconds.
        Intended for best-effort intermediate progress writes that must not
        block the caller (e.g. periodic live-progress updates from inside a
        running operator).

        Args:
            job_run_id: Job run identifier
            node_stats: Node statistics to store
            lock_timeout: Maximum seconds to wait for the lock. Pass a small
                value (e.g. 0.5) to make the call non-blocking in practice.

        Returns:
            ``True`` if the write succeeded, ``False`` if the lock was busy.

        Raises:
            JobStatsStoreWriteException: On any error other than a lock timeout.
        """
        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=lock_timeout
            ):
                node_id = node_stats.id
                batch_id = getattr(node_stats, "batch_id", None)
                path = self._get_node_stats_path(job_run_id=job_run_id, node_id=node_id, batch_id=batch_id)
                self._atomic_write_json(path=path, data=node_stats.model_dump(by_alias=True))
                logger.debug("try_store_node_stats: wrote node_id=%s job_run_id=%s", node_id, job_run_id)
                return True
        except portalocker.exceptions.LockException:
            return False
        except Exception as e:
            logger.error("try_store_node_stats failed: %s", e)
            raise JobStatsStoreWriteException(
                message=f"Failed to store node stats: {e}",
                job_run_id=job_run_id,
                operation="try_store_node_stats",
            ) from e

    def bulk_store_node_stats(self, *, job_run_id: str, node_stats_list: list[NodeStats]) -> None:
        """
        Bulk store multiple node statistics (micro-batching) with file-level locking.

        Used to create pending node stats for all batches at once.

        Args:
            job_run_id: Job run identifier (globally unique)
            node_stats_list: List of node statistics to store

        Raises:
            IOError: If bulk operation fails
            TimeoutError: If lock cannot be acquired
        """
        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                for node_stats in node_stats_list:
                    node_id = node_stats.id
                    batch_id = getattr(node_stats, "batch_id", None)

                    path = self._get_node_stats_path(job_run_id=job_run_id, node_id=node_id, batch_id=batch_id)
                    data = node_stats.model_dump(by_alias=True)

                    self._atomic_write_json(path=path, data=data)

                logger.debug("Bulk stored %s node stats: job_run_id=%s", len(node_stats_list), job_run_id)
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreWriteException(
                message=f"Failed to acquire lock for bulk node stats write: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="bulk_store_node_stats",
            ) from e
        except Exception as e:
            logger.error("Failed to bulk store node stats: %s", e)
            raise JobStatsStoreWriteException(
                message=f"Failed to bulk store node stats: {e}",
                job_run_id=job_run_id,
                operation="bulk_store_node_stats",
            ) from e

    def atomic_increment_fields(
        self,
        job_run_id: str,
        increments: dict[str, int],
        updates: dict[str, Any] | None = None,
        jsonb_merges: dict[str, dict] | None = None,
    ) -> None:
        """
        Atomically increment numeric fields and update others with file-level locking.

        File-level lock ensures atomicity across processes/threads.

        Args:
            job_run_id: Job run identifier
            increments: Fields to increment {field_name: increment_value}
            updates: Fields to update {field_name: new_value}
            jsonb_merges: JSONB fields to merge (treated as dict merge)

        Example:
            atomic_increment_fields(
                job_run_id="job_123",
                increments={DocpipeConstants.PROCESSED_DOCS: 10, DocpipeConstants.FAILED_DOCS: 2},
                updates={DocpipeConstants.STATUS: ExecutionStatus.RUNNING.value, "heartbeat_timestamp": 1704067260}
            )
        """
        lock_path = self._get_job_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                # Use unlocked helpers — the lock is already held by this frame.
                job_stats = self._read_job_stats_unlocked(job_run_id=job_run_id)
                if not job_stats:
                    logger.warning("Job stats not found for atomic update: %s", job_run_id)
                    return

                # Apply increments
                for field_name, increment_value in increments.items():
                    current_value = getattr(job_stats, field_name, 0)
                    setattr(job_stats, field_name, current_value + increment_value)

                # Apply updates
                if updates:
                    for field_name, new_value in updates.items():
                        setattr(job_stats, field_name, new_value)

                # Apply JSONB merges (dict merge)
                if jsonb_merges:
                    for field_name, merge_dict in jsonb_merges.items():
                        current_dict = getattr(job_stats, field_name, {})
                        if isinstance(current_dict, dict):
                            current_dict.update(merge_dict)
                            setattr(job_stats, field_name, current_dict)

                # Write back atomically — still inside the lock.
                self._write_job_stats_unlocked(job_stats=job_stats)
                logger.debug("Atomic update applied: job_run_id=%s", job_run_id)
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreAtomicUpdateException(
                message=f"Failed to acquire lock for atomic update: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
            ) from e

    def get_node_stats_by_batch_and_node(
        self, job_run_id: str, node_id: str, batch_id: str | None = None
    ) -> NodeStats | None:
        """
        Get specific node stats for batch and node combination with file-level locking.

        Args:
            job_run_id: Job run identifier
            node_id: Node identifier
            batch_id: Batch identifier (None for aggregated stats)

        Returns:
            NodeStats if found, None otherwise
        """
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to read or protect; do not create the run directory and lock files on a read.
            return None

        lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                path = self._get_node_stats_path(job_run_id=job_run_id, node_id=node_id, batch_id=batch_id)
                data = self._read_json(path=path)

                if data is None:
                    return None

                try:
                    return NodeStats(**data)
                except Exception as e:
                    logger.error("Failed to parse node stats from %s: %s", path, e)
                    raise JobStatsStoreReadException(
                        message=f"Failed to parse node stats: {e}",
                        job_run_id=job_run_id,
                        operation="get_node_stats_by_batch_and_node",
                    ) from e
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreReadException(
                message=f"Failed to acquire lock for node stats read: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
                operation="get_node_stats_by_batch_and_node",
            ) from e

    def delete_job_stats(self, job_run_id: str) -> None:
        """
        Delete job statistics and all associated node statistics with file-level locking.

        Deletion is expected to run on a quiescent run (no concurrent readers or writers
        for the same ``job_run_id``). Lock files are removed only when nothing else
        remains in the run directory.

        Args:
            job_run_id: Job run identifier

        Raises:
            ValueError: If job_run_id not found
        """
        if not self._get_job_dir(job_run_id=job_run_id).exists():
            # Nothing to delete; do not create (and then remove) the lock directory.
            logger.debug("No job stats to delete: job_run_id=%s", job_run_id)
            return

        # Acquire both locks to ensure no concurrent operations
        job_lock_path = self._get_job_stats_lock_path(job_run_id=job_run_id)
        node_lock_path = self._get_node_stats_lock_path(job_run_id=job_run_id)

        try:
            with (
                portalocker.Lock(
                    str(job_lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
                ),
                portalocker.Lock(
                    str(node_lock_path), flags=portalocker.LOCK_EX | portalocker.LOCK_NB, timeout=self._lock_timeout
                ),
            ):
                try:
                    job_stats_path = self._get_job_stats_path(job_run_id=job_run_id)
                    if job_stats_path.exists():
                        job_stats_path.unlink()

                    node_stats_dir = self._get_node_stats_dir(job_run_id=job_run_id)
                    if node_stats_dir.exists():
                        shutil.rmtree(node_stats_dir)

                    logger.info("Deleted job stats: job_run_id=%s", job_run_id)
                except Exception as e:
                    logger.error("Failed to delete job stats: %s", e)
                    raise JobStatsStoreDeleteException(
                        message=f"Failed to delete job stats: {e}", job_run_id=job_run_id
                    ) from e
        except portalocker.exceptions.LockException as e:
            raise JobStatsStoreDeleteException(
                message=f"Failed to acquire lock for job stats deletion: timeout={self._lock_timeout}s",
                job_run_id=job_run_id,
            ) from e

        self._remove_empty_run_dir(job_run_id=job_run_id)

    def _remove_empty_run_dir(self, *, job_run_id: str) -> None:
        """Remove the run's lock files and directory once all locks are released.

        The ``.locks`` directory and the run directory are removed only if nothing other
        than ``.locks`` remains in the run directory, so data written by a concurrent
        operation (and the lock files it may be holding) is never deleted.
        """
        job_dir = self._get_job_dir(job_run_id=job_run_id)
        try:
            if any(entry.name != ".locks" for entry in job_dir.iterdir()):
                logger.debug("Run directory not removed (not empty): %s", job_dir)
                return
        except FileNotFoundError:
            return
        shutil.rmtree(job_dir / ".locks", ignore_errors=True)
        try:
            job_dir.rmdir()
        except OSError:
            logger.debug("Run directory not removed (missing or not empty): %s", job_dir)

    def get_all_job_run_ids(self) -> list[str]:
        """
        Get all job run IDs (useful for testing and debugging).

        Not part of JobStatsStore interface.

        Returns:
            List of all job_run_ids
        """
        if not self._base_dir.exists():
            return []

        return [d.name for d in self._base_dir.iterdir() if d.is_dir() and (d / "job_stats.json").exists()]

    def _read_job_stats_if_match(
        self,
        *,
        job_dir: Path,
        job_id: str | None,
        job_ids_set: set[str] | None,
        status: ExecutionStatus | str | None,
    ) -> JobStats | None:
        """
        Read, parse, and filter a single job run directory under a file lock.
        Returns the JobStats if the entry exists and passes all filters, None otherwise.
        """
        job_stats_path = job_dir / "job_stats.json"
        if not job_stats_path.exists():
            return None

        job_run_id = job_dir.name
        lock_path = self._get_job_stats_lock_path(job_run_id=job_run_id)

        try:
            with portalocker.Lock(
                str(lock_path), flags=portalocker.LOCK_SH | portalocker.LOCK_NB, timeout=self._lock_timeout
            ):
                data = self._read_json(path=job_stats_path)
                if not data:
                    return None

                try:
                    job_stats = JobStats(**data)

                    # Apply filters
                    if job_id and job_stats.job_id != job_id:
                        return None
                    if job_ids_set and job_stats.job_id not in job_ids_set:
                        return None
                    if status and job_stats.status != status:
                        return None

                    return job_stats
                except Exception as e:
                    logger.warning("Failed to parse job stats from %s: %s", job_stats_path, e)
                    return None
        except portalocker.exceptions.LockException:
            logger.warning("Timeout acquiring lock for job stats read: %s", job_run_id)
            return None

    def _iter_matching_job_stats(
        self,
        *,
        job_id: str | None,
        job_ids: list[str] | None,
        status: ExecutionStatus | str | None,
    ):
        if not self._base_dir.exists():
            return
        job_ids_set = set(job_ids) if job_ids else None
        for job_dir in self._base_dir.iterdir():
            if not job_dir.is_dir():
                continue
            job_stats = self._read_job_stats_if_match(
                job_dir=job_dir,
                job_id=job_id,
                job_ids_set=job_ids_set,
                status=status,
            )
            if job_stats is not None:
                yield job_stats

    def list_job_runs(
        self,
        job_id: str | None = None,
        job_ids: list[str] | None = None,
        status: ExecutionStatus | str | None = None,
        limit: int = 100,
    ) -> list[JobStats]:
        """
        List job runs with optional filters.

        Args:
            job_id: Optional filter by a single job_id
            job_ids: Optional filter by a set of job_ids (evaluated as set membership during iteration)
            status: Optional filter by status
            limit: Maximum number of results

        Returns:
            List of JobStats matching filters (sorted by start_time desc)
        """
        try:
            result = list(self._iter_matching_job_stats(job_id=job_id, job_ids=job_ids, status=status))
            result.sort(key=lambda x: x.start_time or 0, reverse=True)
            return result[:limit]
        except Exception as e:
            logger.error("Failed to list jobs: %s", e)
            raise JobStatsStoreReadException(
                message=f"Failed to list jobs: {e}", job_run_id=None, operation="list_job_runs"
            ) from e

    def count_job_runs(
        self,
        *,
        job_id: str | None = None,
        job_ids: list[str] | None = None,
        status: ExecutionStatus | str | None = None,
    ) -> int:
        """
        Count job runs using the same filters as list_job_runs.

        Args:
            job_id: Optional filter by a single job_id
            job_ids: Optional filter by a set of job_ids
            status: Optional filter by status

        Returns:
            Number of matching job runs, with no result limit

        Raises:
            JobStatsStoreReadException: If the count operation fails
        """
        try:
            return sum(1 for _ in self._iter_matching_job_stats(job_id=job_id, job_ids=job_ids, status=status))
        except Exception as e:
            logger.error("Failed to count jobs: %s", e)
            raise JobStatsStoreReadException(
                message=f"Failed to count jobs: {e}", job_run_id=None, operation="count_job_runs"
            ) from e
