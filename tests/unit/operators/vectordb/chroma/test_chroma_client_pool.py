# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for client sharing and the limit on concurrent requests."""

import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException

from .conftest import Store, chunks
from .fakes import ChromaAuthError, FakeServer

_LIMIT = "DOCPIPE_CHROMA_MAX_CONNECTIONS"


class ManualTimer:
    """A timer that fires when the test says so, also after it was cancelled."""

    created: list["ManualTimer"]

    def __init__(self, seconds: float, action: Callable[..., None], args: tuple[Any, ...]) -> None:
        self.seconds, self.action, self.args = seconds, action, args
        self.daemon = False
        self.cancelled = False
        self.created.append(self)

    def start(self) -> None:
        """Do nothing: the test fires the timer."""
        assert self.daemon

    def cancel(self) -> None:
        """Remember the call."""
        self.cancelled = True

    def fire(self) -> None:
        """Run the action, as a timer does that had already expired."""
        self.action(*self.args)


@pytest.fixture
def timers() -> list[ManualTimer]:
    ManualTimer.created = []
    return ManualTimer.created


@pytest.fixture
def pool(server: FakeServer, timers: list[ManualTimer]) -> Any:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaClientPool

    return ChromaClientPool(timer=ManualTimer)


def _config(**values: Any) -> ChromaConfig:
    return ChromaConfig.model_validate({"collection_name": "docs", **values})


def _token(key: str, **values: Any) -> ChromaConfig:
    return _config(auth_type="token", api_key=key, **values)


# --- Sharing ---


def test_concurrent_first_uses_share_one_client(server: FakeServer, pool: Any) -> None:
    barrier = threading.Barrier(10)
    server.request_seconds = 0.02

    def acquire(_: int) -> Any:
        barrier.wait(5)
        return pool.acquire(config=_config()).client

    with ThreadPoolExecutor(10) as threads:
        clients = set(threads.map(acquire, range(10)))
    assert clients == set(server.clients)
    assert len(clients) == 1


@pytest.mark.parametrize(
    "other",
    [
        {"host": "127.0.0.1"},
        {"port": 8001},
        {"secure": True},
        {"tenant": "t"},
        {"database": "d"},
        {"timeout": 5},
        {"api_key": "other"},  # pragma: allowlist secret
        {"auth_header": "x-chroma-token"},
        {"auth_type": "none"},
        {"mask_host": True},
    ],
)
def test_different_settings_do_not_share(server: FakeServer, pool: Any, other: dict[str, Any]) -> None:
    base = {"auth_type": "token", "api_key": "key"}  # pragma: allowlist secret
    first, second = pool.acquire(config=_config(**base)), pool.acquire(config=_config(**{**base, **other}))
    assert first.client is not second.client


def test_equal_settings_share(server: FakeServer, pool: Any) -> None:
    first = pool.acquire(config=_config(host="LocalHost", api_key="unused", collection_name="one"))
    second = pool.acquire(config=_config(tenant="default_tenant", batch_size=5, collection_name="two"))
    assert first.client is second.client


def test_pool_does_not_hold_the_key(server: FakeServer, pool: Any) -> None:
    lease = pool.acquire(config=_token("s3cret"))
    assert "s3cret" not in repr(pool._entries)
    assert "s3cret" not in repr(lease._settings)
    assert lease.secrets == ["s3cret"]


# --- Lifetime ---


def test_client_stays_open_while_one_adapter_uses_it(server: FakeServer, pool: Any, timers: list[ManualTimer]) -> None:
    first, second = pool.acquire(config=_config()), pool.acquire(config=_config())
    first.close()
    first.close()  # counts once
    assert timers == []
    assert not second.client.closed


def test_idle_client_is_reused_then_closed(server: FakeServer, pool: Any, timers: list[ManualTimer]) -> None:
    pool.acquire(config=_config()).close()
    assert timers[0].seconds == 60
    lease = pool.acquire(config=_config())
    assert timers[0].cancelled
    timers[0].fire()  # expired at the moment of the acquire
    assert not lease.client.closed

    lease.close()
    timers[0].fire()  # belongs to an earlier idle period
    assert not server.clients[0].closed
    timers[1].fire()
    assert server.clients[0].closed
    assert pool.acquire(config=_config()).client is server.clients[1]


def test_client_is_closed_at_once_when_no_timer_can_start(server: FakeServer, pool: Any) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        def start() -> None:
            raise RuntimeError("can't create new thread at interpreter shutdown")

        return SimpleNamespace(start=start, cancel=lambda: None)

    pool._timer = refuse
    pool.acquire(config=_config()).close()
    assert server.clients[0].closed


def test_failed_connection_reaches_every_waiter_and_is_not_kept(server: FakeServer, pool: Any) -> None:
    connecting, release = threading.Event(), threading.Event()

    def refuse() -> None:
        connecting.set()
        release.wait(5)
        raise httpx.ConnectError("refused")

    server.on_connect = refuse

    def acquire() -> DocpipeException:
        with pytest.raises(DocpipeException) as error:
            pool.acquire(config=_config())
        return error.value

    with ThreadPoolExecutor(3) as threads:
        first = threads.submit(acquire)
        assert connecting.wait(5)
        others = [threads.submit(acquire) for _ in range(2)]
        while next(iter(pool._entries.values())).users < 3:
            pass
        release.set()
        errors = [future.result(5) for future in (first, *others)]
    assert {error.status_code for error in errors} == {503}
    assert len(set(map(id, errors))) == 3
    assert len(server.clients) == 1

    server.on_connect = lambda: None
    assert pool.acquire(config=_config()).client is server.clients[1]


def test_interrupted_connection_does_not_block_later_ones(server: FakeServer, pool: Any) -> None:
    def interrupt() -> None:
        raise KeyboardInterrupt

    server.on_connect = interrupt
    with pytest.raises(KeyboardInterrupt):
        pool.acquire(config=_config())
    server.on_connect = lambda: None
    pool.acquire(config=_config())


def _proxy_refusal() -> Exception:
    """Return what the SDK raises for a 401 whose body is not JSON."""
    request = httpx.Request("GET", "http://x")
    error = Exception("<html>login</html>")
    error.__context__ = httpx.HTTPStatusError("x", request=request, response=httpx.Response(401, request=request))
    return error


@pytest.mark.parametrize("error", [ChromaAuthError("no"), _proxy_refusal()])
def test_refused_client_is_retired(server: FakeServer, pool: Any, error: Exception) -> None:
    def fail() -> None:
        raise error

    first, second = pool.acquire(config=_config()), pool.acquire(config=_config())
    with pytest.raises(type(error)):
        first.run(fail)
    third = pool.acquire(config=_config())
    assert third.client is not first.client
    first.close()
    assert not second.client.closed
    second.close()
    assert second.client.closed
    assert not third.client.closed


def test_exit_closes_every_client(server: FakeServer, pool: Any, timers: list[ManualTimer]) -> None:
    used = pool.acquire(config=_config())
    pool.acquire(config=_token("k")).close()
    refused = pool.acquire(config=_token("old"))
    pool.retire(refused._entry)
    pool.close_all()
    assert [client.closed for client in server.clients] == [True, True, True]
    assert timers[0].cancelled
    used.close()


def test_child_process_starts_empty(server: FakeServer, pool: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    inherited = pool.acquire(config=_config())
    pool._lock.acquire()  # held by a thread that does not exist in the child
    parent = os.getpid()
    monkeypatch.setattr(os, "getpid", lambda: parent + 1)
    pool.reset_after_fork()

    assert pool.acquire(config=_config()).client is server.clients[1]
    with pytest.raises(DocpipeException, match="forked process"):
        inherited.run(lambda: None)
    inherited.close()
    pool.close_all()
    assert [client.closed for client in server.clients] == [False, True]


# --- Request limit ---


def test_two_flows_stay_within_the_limit(server: FakeServer, make_store: Callable[..., Store]) -> None:
    server.request_seconds = 0.005
    barrier = threading.Barrier(20)

    def run(position: int) -> int:
        barrier.wait(5)
        store = make_store(timeout=30 + position % 2)  # two clients for one server
        return store.prepare().write(chunks(file_id=str(position)))[0]

    with ThreadPoolExecutor(20) as threads:
        assert list(threads.map(run, range(20))) == [3] * 20
    assert len(server.clients) == 2
    assert 2 <= server.most_in_progress <= 10


def test_slot_is_free_while_waiting_to_retry(
    server: FakeServer, make_store: Callable[..., Store], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_LIMIT, "1")
    store, other = make_store().prepare(), make_store(timeout=5)
    failures = iter([httpx.ReadTimeout("slow")])

    def fail_once(ids: list[str]) -> None:
        if error := next(failures, None):
            raise error

    counted: list[int] = []

    def during_delay(seconds: float) -> None:
        with ThreadPoolExecutor(1) as threads:
            counted.append(threads.submit(other.processor.get_document_count).result(5))

    server.on_upsert = fail_once
    monkeypatch.setattr("time.sleep", during_delay)
    assert store.write(chunks()) == (3, [])
    assert counted == [0]


def test_waiting_for_a_slot_is_not_a_failed_attempt(
    server: FakeServer, pool: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_LIMIT, "1")
    lease = pool.acquire(config=_config(timeout=1))
    started, release = threading.Event(), threading.Event()

    def hold() -> None:
        started.set()
        release.wait(5)

    with ThreadPoolExecutor(2) as threads:
        first = threads.submit(lease.run, hold)
        assert started.wait(5)
        second = threads.submit(lease.run, lambda: "done")
        with pytest.raises(TimeoutError):
            second.result(1.2)  # longer than the request timeout
        release.set()
        first.result(5)
        assert second.result(5) == "done"


def test_failures_return_their_slot(server: FakeServer, pool: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_LIMIT, "1")

    def refuse() -> None:
        raise httpx.ConnectError("refused")

    keep = pool.acquire(config=_config(timeout=1))  # keeps the limiter
    server.on_connect = refuse
    for _ in range(2):
        with pytest.raises(DocpipeException):
            pool.acquire(config=_config())
        with pytest.raises(httpx.ConnectError):
            keep.run(refuse)
    assert keep.run(lambda: "done") == "done"


@pytest.mark.parametrize("value", ["0", "101", "many", "-1", "1.5"])
def test_invalid_limit(server: FakeServer, pool: Any, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv(_LIMIT, value)
    with pytest.raises(DocpipeException, match=_LIMIT) as error:
        pool.acquire(config=_config())
    assert error.value.status_code == 400
    assert server.clients == []


@pytest.mark.parametrize(("value", "expected"), [("", 10), (" 25 ", 25), ("100", 100)])
def test_limit_is_passed_to_the_client(
    server: FakeServer, pool: Any, monkeypatch: pytest.MonkeyPatch, value: str, expected: int
) -> None:
    monkeypatch.setenv(_LIMIT, value)
    assert pool.acquire(config=_config()).client.settings.chroma_http_max_connections == expected


def test_process_wide_pool(server: FakeServer) -> None:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma import client_pool

    first, second = client_pool.acquire_client(config=_config()), client_pool.acquire_client(config=_config())
    assert first.client is second.client
    client_pool._POOL.close_all()
