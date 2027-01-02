# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Concurrency test for get_shared_postgres_engine: an engine created while a caller waits is reused."""

import threading
from unittest.mock import create_autospec

import pytest
from sqlalchemy.engine import Engine

from docpipe.storage.postgres import connection

_POSTGRES = {"host": "db", "user": "docpipe", "password": "secret"}  # pragma: allowlist secret
_WAIT_TIMEOUT_SECONDS = 10


class _ObservedLock:
    """Real lock that signals when the second caller starts waiting for it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries = 0
        self.second_caller_waiting = threading.Event()

    def __enter__(self) -> "_ObservedLock":
        self._entries += 1
        if self._entries == 2:
            self.second_caller_waiting.set()
        self._lock.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()


@pytest.fixture(autouse=True)
def _reset_shared_engines():
    """Start with an empty engine cache and dispose the engines this test caches afterwards."""
    connection.dispose_shared_postgres_engines()
    yield
    connection.dispose_shared_postgres_engines()


def test_engine_created_while_waiting_for_the_lock_is_reused(monkeypatch):
    """A caller that missed the cache and waited for the lock returns the engine the other caller created.

    The first caller creates the engine only after the second caller has missed the
    cache and is waiting for the lock, so the engine is created once and both get it.
    """
    lock = _ObservedLock()
    monkeypatch.setattr(connection, "_shared_engines_lock", lock)
    engine = create_autospec(Engine, instance=True)
    second_result: list[Engine | None] = []
    second_caller = threading.Thread(
        target=lambda: second_result.append(connection.get_shared_postgres_engine(postgres=_POSTGRES, owner="second"))
    )
    created_engines: list[Engine] = []

    def create_while_second_caller_waits(**kwargs: object) -> Engine:
        second_caller.start()
        assert lock.second_caller_waiting.wait(timeout=_WAIT_TIMEOUT_SECONDS)
        created_engines.append(engine)
        return engine

    monkeypatch.setattr(connection, "create_postgres_engine", create_while_second_caller_waits)

    first_result = connection.get_shared_postgres_engine(postgres=_POSTGRES, owner="first")
    second_caller.join(timeout=_WAIT_TIMEOUT_SECONDS)

    assert not second_caller.is_alive()
    assert first_result is engine
    assert second_result == [engine]
    assert created_engines == [engine]
