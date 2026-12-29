# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for DuckDBConnectionManager."""

import logging
import threading
import time
from unittest.mock import MagicMock, patch

import duckdb
import pytest

from docpipe.utils.duckdb.connection_manager import DuckDBConnectionManager, DuckDBLockTimeoutError

_LOGGER = "docpipe.utils.duckdb.connection_manager"
_PATCH = f"{_LOGGER}.duckdb.connect"


@pytest.fixture(autouse=True)
def reset_singleton():
    """Reset the singleton before and after each test for isolation."""
    DuckDBConnectionManager.reset_instance()
    yield
    DuckDBConnectionManager.reset_instance()


@pytest.fixture
def manager():
    """Return a clean singleton manager."""
    return DuckDBConnectionManager()


class TestPerPathLock:
    def test_same_path_returns_same_lock(self, tmp_path, manager):
        path = str(tmp_path / "a.duckdb")
        assert manager._get_file_lock(path) is manager._get_file_lock(path)

    def test_different_paths_return_different_locks(self, tmp_path, manager):
        assert manager._get_file_lock(str(tmp_path / "a.duckdb")) is not manager._get_file_lock(
            str(tmp_path / "b.duckdb")
        )

    def test_lock_released_after_normal_use(self, tmp_path, manager):
        path = str(tmp_path / "a.duckdb")
        with patch(_PATCH, return_value=MagicMock()):
            with manager.get_connection(path):
                pass
        lock = manager._get_file_lock(path)
        acquired = lock.acquire(blocking=False)
        assert acquired, "Lock not released after normal exit"
        lock.release()

    def test_lock_released_when_close_raises(self, tmp_path, manager):
        """Lines 81-82: conn.close() raises — lock must still be released."""
        mock_conn = MagicMock()
        mock_conn.close.side_effect = Exception("close failed")
        path = str(tmp_path / "a.duckdb")
        with patch(_PATCH, return_value=mock_conn):
            with manager.get_connection(path):
                pass
        lock = manager._get_file_lock(path)
        acquired = lock.acquire(blocking=False)
        assert acquired, "Lock not released after conn.close() error"
        lock.release()


class TestCloseAll:
    def test_closes_injected_connection_and_clears_connections(self, manager):
        """close_all closes every persistent connection and clears _connections.

        _file_locks is intentionally kept alive — clearing it while a thread
        holds a per-path lock would create a new lock for the same path and
        silently break serialization.
        """
        mock_conn = MagicMock()
        sentinel_key = "__test_close_all__"
        manager._connections[sentinel_key] = mock_conn

        manager.close_all()

        mock_conn.close.assert_called_once()
        assert sentinel_key not in manager._connections

    def test_close_error_does_not_propagate(self, manager):
        """Lines 92-93: exception in close() is swallowed."""
        mock_conn = MagicMock()
        mock_conn.close.side_effect = Exception("boom")
        manager._connections["__test_err__"] = mock_conn

        manager.close_all()  # must not raise


class TestLockTimeout:
    def test_waits_without_a_limit_by_default(self, tmp_path, manager):
        path = str(tmp_path / "a.duckdb")
        lock = manager._get_file_lock(path)
        entered = threading.Event()

        def _use_connection():
            with manager.get_connection(path):
                entered.set()

        lock.acquire()
        waiting = threading.Thread(target=_use_connection)
        waiting.start()
        try:
            assert not entered.wait(0.2)
        finally:
            lock.release()
        waiting.join(5)
        assert entered.is_set()

    def test_lock_that_becomes_free_in_time_is_used(self, tmp_path, manager):
        path = str(tmp_path / "a.duckdb")
        lock = manager._get_file_lock(path)
        lock.acquire()
        threading.Timer(0.1, lock.release).start()

        with manager.get_connection(path, lock_timeout_seconds=5) as connection:
            assert connection.execute("SELECT 1").fetchone() == (1,)

    def test_busy_lock_raises_and_stays_with_its_owner(self, tmp_path, manager):
        path = str(tmp_path / "secret-name.duckdb")
        with manager.get_connection(path):
            started = time.monotonic()
            with pytest.raises(DuckDBLockTimeoutError) as error:
                with manager.get_connection(path, lock_timeout_seconds=0.05):
                    pytest.fail("the lock is taken")
            assert time.monotonic() - started < 2
            assert manager._get_file_lock(path).locked()

        assert "secret-name" not in str(error.value)
        assert not manager._get_file_lock(path).locked()

    def test_relative_and_absolute_path_share_a_lock(self, tmp_path, manager, monkeypatch):
        monkeypatch.chdir(tmp_path)
        assert manager._get_file_lock("a.duckdb") is manager._get_file_lock(str(tmp_path / "a.duckdb"))


class TestQuiet:
    @staticmethod
    def _run_failing_query(manager, path, **options):
        with pytest.raises(duckdb.ConversionException, match="Acme"):
            with manager.get_connection(path, **options) as connection:
                connection.execute("SELECT 'Acme'::INT").fetchall()

    def test_logs_the_error_by_default(self, tmp_path, manager, caplog):
        path = str(tmp_path / "a.duckdb")
        with caplog.at_level(logging.DEBUG, logger=_LOGGER):
            self._run_failing_query(manager, path)

        assert f"Created DuckDB connection: {path}" in caplog.text
        assert f"Error with DuckDB connection {path}" in caplog.text
        assert "Acme" in caplog.text

    def test_quiet_logs_neither_the_path_nor_the_error(self, tmp_path, manager, caplog):
        path = str(tmp_path / "a.duckdb")
        with caplog.at_level(logging.DEBUG, logger=_LOGGER):
            self._run_failing_query(manager, path, quiet=True)

        assert caplog.records == []

    def test_quiet_hides_an_error_on_close(self, tmp_path, manager, caplog):
        connection = MagicMock()
        connection.close.side_effect = duckdb.IOException("Acme")
        with patch(_PATCH, return_value=connection), caplog.at_level(logging.DEBUG, logger=_LOGGER):
            with manager.get_connection(str(tmp_path / "a.duckdb"), quiet=True):
                pass

        assert caplog.records == []
