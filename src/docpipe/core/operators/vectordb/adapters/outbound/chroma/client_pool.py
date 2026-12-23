# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Process-wide sharing of Chroma clients, and the limit on concurrent requests.

Every micro-batch builds its own adapter. Sharing the client behind them keeps the load on one server within
``DOCPIPE_CHROMA_MAX_CONNECTIONS``, whatever the number of flows.
"""

import atexit
import hashlib
import hmac
import os
import secrets
import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, TypeVar
from weakref import WeakValueDictionary

from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import (
    ChromaConnection,
    ConnectionSettings,
    is_refused,
)
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ChromaConfig
from docpipe.core.operators.vectordb.adapters.outbound.chroma.constants import (
    DEFAULT_MAX_CONNECTIONS,
    IDLE_CLOSE_SECONDS,
    MAX_CONNECTIONS_LIMIT,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

T = TypeVar("T")

# Keys hold a digest, so that no credential is kept outside the client that uses it.
_DIGEST_KEY = secrets.token_bytes(32)


def max_connections_from_env() -> int:
    """Return the configured number of concurrent requests per server and credential."""
    name = EnvironmentVariables.DOCPIPE_CHROMA_MAX_CONNECTIONS
    raw = os.getenv(name, "").strip()
    if not raw:
        return DEFAULT_MAX_CONNECTIONS
    if not (raw.isascii() and raw.isdecimal()) or not 1 <= int(raw) <= MAX_CONNECTIONS_LIMIT:
        raise DocpipeException(
            message=f"{name} must be an integer from 1 to {MAX_CONNECTIONS_LIMIT}",
            status_code=400,
            error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
        )
    return int(raw)


class RequestLimiter:
    """Limits the requests in progress for one server and credential."""

    def __init__(self, *, limit: int) -> None:
        self.limit = limit
        self._slots = threading.BoundedSemaphore(limit)

    def run(self, action: Callable[[], T]) -> T:
        """Wait for a slot and run action in it. Action must not call run again."""
        with self._slots:
            return action()


@dataclass(eq=False, slots=True)
class _Entry:
    """A client in the pool. Every field but ``ready`` is guarded by the pool's lock."""

    identity: tuple[Any, ...]
    limiter: RequestLimiter
    ready: Future[ChromaConnection] = field(default_factory=Future)
    users: int = 0
    retired: bool = False
    idle_period: int = 0  # changes on every acquire and release, so that an outdated timer does nothing
    timer: Any = None


class ChromaLease:
    """One adapter's use of a shared client."""

    def __init__(self, *, pool: "ChromaClientPool", entry: _Entry, settings: ConnectionSettings) -> None:
        self._pool = pool
        self._entry = entry
        self._settings = settings
        self._pid = os.getpid()
        self._released = False

    @property
    def client(self) -> Any:
        """Return the SDK client. Send its requests through :meth:`run`."""
        return self._entry.ready.result().sdk

    @property
    def secrets(self) -> list[str]:
        """Return the values that must not appear in messages."""
        return self._settings.secrets

    def run(self, action: Callable[[], T]) -> T:
        """Run one SDK call in a request slot. The wait for a slot has no effect on the request's timeout."""
        if self._pid != os.getpid():
            raise DocpipeException(
                message="A Chroma connection cannot be used in a forked process. Create the operator in the child",
                status_code=500,
                error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
            )
        try:
            return self._entry.limiter.run(action)
        except Exception as exc:
            if is_refused(exc):
                self._pool.retire(self._entry)
            raise

    def close(self) -> None:
        """Give the client back. Safe to call more than once."""
        if self._released or self._pid != os.getpid():
            return
        self._released = True
        self._pool.release(self._entry)


class ChromaClientPool:
    """Shares one client between adapters with equal connection settings.

    The lock guards the registry only. It is never held during a network call, while a client is closed, or
    while waiting for a request slot.
    """

    def __init__(
        self,
        *,
        connect: Callable[..., ChromaConnection] = ChromaConnection.open,
        timer: Callable[..., Any] = threading.Timer,
    ) -> None:
        self._connect = connect
        self._timer = timer
        self._lock = threading.Lock()
        self._entries: dict[tuple[Any, ...], _Entry] = {}
        self._retired: list[_Entry] = []  # not handed out any more, but still in use
        # Weak, so that a limiter lives exactly as long as a client uses it.
        self._limiters: WeakValueDictionary[tuple[Any, ...], RequestLimiter] = WeakValueDictionary()
        self._inherited: list[Any] = []

    @staticmethod
    def _limiter_key(settings: ConnectionSettings) -> tuple[Any, ...]:
        """Identify the server and credential."""
        digest = hmac.new(_DIGEST_KEY, settings.api_key.encode(), hashlib.sha256).digest()
        return (settings.host, settings.port, settings.secure, digest)

    @staticmethod
    def _client_key(settings: ConnectionSettings) -> tuple[Any, ...]:
        """Identify everything that a client fixes when it connects."""
        return (
            *ChromaClientPool._limiter_key(settings),
            settings.auth_header,
            settings.tenant,
            settings.database,
            settings.timeout,
            settings.mask_host,  # decides what a shared connection error may say
        )

    @staticmethod
    def _copy_error(error: DocpipeException) -> DocpipeException:
        """Return an equal exception, because several threads must not raise the same instance."""
        return DocpipeException(message=str(error), status_code=error.status_code, error_code=error.error_code)

    def acquire(self, *, config: ChromaConfig) -> ChromaLease:
        """Return a lease on a connected client, connecting when there is none for these settings.

        Raises:
            DocpipeException: The connection failed, or the request limit is invalid.
        """
        settings = ConnectionSettings.from_config(config)
        key = self._client_key(settings)
        with self._lock:
            entry = self._entries.get(key)
            is_first = entry is None
            if entry is None:
                entry = _Entry(identity=key, limiter=self._limiter_for(settings))
                self._entries[key] = entry
            entry.users += 1
            self._end_idle_period(entry)
        if is_first:
            self._open(entry=entry, settings=settings)
        try:
            entry.ready.result()
        except DocpipeException as exc:
            raise self._copy_error(exc) from None
        return ChromaLease(pool=self, entry=entry, settings=settings)

    def release(self, entry: _Entry) -> None:
        """Count one user less. The last one starts the idle period, or closes a retired client."""
        with self._lock:
            entry.users -= 1
            if entry.users > 0:
                return
            self._end_idle_period(entry)
            close_now = entry.retired or self._entries.get(entry.identity) is not entry
            self._retired = [other for other in self._retired if other is not entry]
            if not close_now:
                entry.timer = self._timer(IDLE_CLOSE_SECONDS, self._close_idle, args=(entry, entry.idle_period))
                entry.timer.daemon = True
                try:
                    entry.timer.start()
                except RuntimeError:  # no new threads while the interpreter exits
                    del self._entries[entry.identity]
                    close_now = True
        if close_now:
            entry.ready.result().close()

    def retire(self, entry: _Entry) -> None:
        """Stop handing out a client whose credentials were refused. It closes on its last release."""
        with self._lock:
            if not entry.retired:
                self._retired.append(entry)
            entry.retired = True
            if self._entries.get(entry.identity) is entry:
                del self._entries[entry.identity]

    def close_all(self) -> None:
        """Close every connected client without waiting for requests that still run."""
        with self._lock:
            entries = [*self._entries.values(), *self._retired]
            self._entries.clear()
            self._retired.clear()
            for entry in entries:
                self._end_idle_period(entry)
        for entry in entries:
            if entry.ready.done() and entry.ready.exception() is None:
                entry.ready.result().close()

    def reset_after_fork(self) -> None:
        """Start empty in a child process.

        The old lock may have been held by a thread that does not exist here. The inherited clients share their
        sockets with the parent, so they are kept referenced and never closed.
        """
        self._inherited.extend((self._entries, self._retired))
        self._lock = threading.Lock()
        self._entries = {}
        self._retired = []
        self._limiters = WeakValueDictionary()

    def _limiter_for(self, settings: ConnectionSettings) -> RequestLimiter:
        """Return the limiter of a server and credential. The caller holds the lock."""
        key = self._limiter_key(settings)
        limiter = self._limiters.get(key)
        if limiter is None:
            limiter = RequestLimiter(limit=max_connections_from_env())
            self._limiters[key] = limiter
        return limiter

    def _open(self, *, entry: _Entry, settings: ConnectionSettings) -> None:
        """Connect for every adapter that waits on entry. A failure is delivered to all of them and not kept."""
        limiter = entry.limiter
        try:
            connection = limiter.run(lambda: self._connect(settings=settings, max_connections=limiter.limit))
        except BaseException as exc:
            with self._lock:
                if self._entries.get(entry.identity) is entry:
                    del self._entries[entry.identity]
            if isinstance(exc, DocpipeException):
                entry.ready.set_exception(exc)
                return
            # An interrupt belongs to this thread only; the others get an ordinary error.
            entry.ready.set_exception(
                DocpipeException(
                    message=f"Connecting to {settings.endpoint} was interrupted",
                    status_code=503,
                    error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
                )
            )
            raise
        entry.ready.set_result(connection)
        logger.debug("Opened a Chroma client for %s", settings.endpoint)

    def _close_idle(self, entry: _Entry, idle_period: int) -> None:
        """Close a client unless it was used again since the timer started."""
        with self._lock:
            if entry.users or entry.idle_period != idle_period or self._entries.get(entry.identity) is not entry:
                return
            del self._entries[entry.identity]
        entry.ready.result().close()
        logger.debug("Closed an idle Chroma client")

    @staticmethod
    def _end_idle_period(entry: _Entry) -> None:
        """Make a pending idle timer ineffective. The caller holds the lock."""
        entry.idle_period += 1
        if entry.timer is not None:
            entry.timer.cancel()
            entry.timer = None


_POOL = ChromaClientPool()
atexit.register(_POOL.close_all)
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_POOL.reset_after_fork)


def acquire_client(*, config: ChromaConfig) -> ChromaLease:
    """Return a lease on the process-wide client for these settings. Close it when done."""
    return _POOL.acquire(config=config)
