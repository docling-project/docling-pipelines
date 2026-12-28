# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Thread-safe DuckDB connection manager."""

import logging
import threading
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Generator

import duckdb

from docpipe.exceptions.docpipe_exceptions import DocpipeException

logger = logging.getLogger(__name__)


class DuckDBLockTimeoutError(DocpipeException):
    """Another thread kept the database file locked for too long. The message leaves out the path."""

    def __init__(self) -> None:
        super().__init__("Timed out waiting for the database file lock", status_code=503)


class DuckDBConnectionManager:
    """Manage DuckDB connections with shared in-memory support."""

    _instance: "DuckDBConnectionManager | None" = None
    _lock = threading.RLock()

    def __new__(cls) -> "DuckDBConnectionManager":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if hasattr(self, "_initialized"):
            return
        self._initialized = True
        self._connections: dict[str, duckdb.DuckDBPyConnection] = {}
        self._file_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        logger.debug("DuckDB connection manager initialized")

    def _get_file_lock(self, database_path: str) -> threading.Lock:
        """Return the per-path lock, creating it if needed.

        Serializes connection creation and access per database path. DuckDB
        does not allow concurrent connections to the same database file with
        different configurations, so all access to a given file is serialized.
        A relative and an absolute path to the same file share one lock.
        """
        if database_path != ":memory:":
            database_path = str(Path(database_path).resolve())
        with self._lock:
            return self._file_locks[database_path]

    @contextmanager
    def get_connection(
        self,
        database_path: str,
        read_only: bool = False,
        *,
        lock_timeout_seconds: float | None = None,
        quiet: bool = False,
    ) -> Generator[duckdb.DuckDBPyConnection, None, None]:
        """Yield a DuckDB connection.

        Args:
            database_path: Path to the database file, or ``:memory:``.
            read_only: Whether to open the file read-only.
            lock_timeout_seconds: How long to wait for the file lock; None waits until it is free.
            quiet: Log neither the path nor errors, because a DuckDB message can quote cell values.

        Raises:
            DuckDBLockTimeoutError: If the lock is not free within ``lock_timeout_seconds``.
        """
        if database_path == ":memory:":
            with self._lock:
                connection = self._connections.get(database_path)
                if connection is None:
                    connection = duckdb.connect(database_path)
                    self._connections[database_path] = connection
                    logger.debug("Created persistent in-memory DuckDB connection")
            yield connection
            return

        lock = self._get_file_lock(database_path)
        # -1 is how threading spells "no timeout".
        if not lock.acquire(timeout=-1 if lock_timeout_seconds is None else lock_timeout_seconds):
            raise DuckDBLockTimeoutError

        connection = None
        try:
            if not read_only:
                Path(database_path).parent.mkdir(parents=True, exist_ok=True)

            connection = duckdb.connect(database=database_path, read_only=read_only)
            if not quiet:
                logger.debug("Created DuckDB connection: %s (read_only=%s)", database_path, read_only)
            yield connection
        except Exception:
            if not quiet:
                logger.exception("Error with DuckDB connection %s", database_path)
            raise
        finally:
            if connection is not None:
                try:
                    connection.close()
                    if not quiet:
                        logger.debug("Closed DuckDB connection: %s", database_path)
                except Exception:
                    if not quiet:
                        logger.exception("Error closing connection %s", database_path)
            lock.release()

    def close_all(self) -> None:
        """Close all persistent connections."""
        with self._lock:
            for connection_key, connection in list(self._connections.items()):
                try:
                    connection.close()
                    logger.debug("Closed connection: %s", connection_key)
                except Exception:
                    logger.exception("Error closing connection %s", connection_key)
            self._connections.clear()

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance."""
        with cls._lock:
            if cls._instance is not None:
                cls._instance.close_all()
            cls._instance = None
