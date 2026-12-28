# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore client wrapper for connection, TLS configuration, and lifecycle management."""

import contextlib
import re
import ssl
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any

import singlestoredb

from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.registry import SecretRegistry
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_URL_CREDENTIALS_RE = re.compile(r"(://[^:/@\s]*:)[^@\s]+(@)")

# MySQL-protocol errnos meaning the server cannot be reached or the connection was lost.
_UNREACHABLE_ERRNOS = frozenset({2002, 2003, 2006, 2013, 2055})
# Errnos meaning the connection was lost mid-session; the client reconnects on the next statement.
_LOST_CONNECTION_ERRNOS = frozenset({2006, 2013})
# A read that outlasts the server-side query timeout by more than this is a dead socket.
_READ_TIMEOUT_GRACE_SECONDS = 10
# Local configuration problems that are not the server being down (an invalid ssl_ca path, a failed certificate
# check). Other ssl.SSLError subtypes, such as SSLEOFError on a dropped TLS connection, still mean unavailability.
_NOT_UNREACHABLE_ERRORS = (ssl.SSLCertVerificationError, FileNotFoundError, IsADirectoryError, PermissionError)


def redact_secrets(*, text: str, secrets: list[str]) -> str:
    """Replace each non-empty secret and any ``user:password@`` URL credential in text with a mask."""
    if not text:
        return text
    redacted = text
    for secret in secrets:
        if secret:
            for form in SecretRegistry.derive_forms(value=secret):
                redacted = redacted.replace(form, "***")
    return _URL_CREDENTIALS_RE.sub(r"\1***\2", redacted)


def _error_code(exc: BaseException) -> int | None:
    """Return the numeric server or client error code carried by a driver exception, else None."""
    errno = getattr(exc, "errno", None)
    if isinstance(errno, int):
        return errno
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], int):
        return args[0]
    return None


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Yield exc followed by its cause/context chain, each exception once."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _is_unreachable(exc: BaseException) -> bool:
    """True when exc, or any exception in its cause/context chain, means the server is unreachable or timed out.

    A local TLS or file error (a failed certificate check, an invalid ``ssl_ca`` path) is not server unavailability,
    even though it is an ``OSError``.
    """
    chain = list(_exception_chain(exc))
    if any(isinstance(current, _NOT_UNREACHABLE_ERRORS) for current in chain):
        return False
    for current in chain:
        if isinstance(current, OSError | singlestoredb.exceptions.InterfaceError):
            return True
        if (
            isinstance(current, singlestoredb.exceptions.OperationalError)
            and _error_code(current) in _UNREACHABLE_ERRNOS
        ):
            return True
    return False


def _is_connection_lost(exc: BaseException) -> bool:
    """True when exc means the open connection is no longer usable and must be re-established."""
    return any(
        isinstance(current, singlestoredb.exceptions.InterfaceError)
        or (
            isinstance(current, singlestoredb.exceptions.OperationalError)
            and _error_code(current) in _LOST_CONNECTION_ERRNOS
        )
        for current in _exception_chain(exc)
    )


def to_docpipe_exception(*, exc: Exception, operation: str, secrets: list[str]) -> DocpipeException:
    """Convert any exception raised by a SingleStore operation into a DocpipeException with a redacted message.

    A DocpipeException is returned unchanged. An unreachable or timed-out server gives status 503, any other failure
    500. The caller must raise the result with ``from None``: the driver exception can echo credentials, so it must
    not stay reachable through ``__cause__`` where tracebacks and ``logger.exception`` would print it unredacted.
    """
    if isinstance(exc, DocpipeException):
        return exc
    detail = exc.__class__.__name__
    code = _error_code(exc)
    if code is not None:
        detail += f", errno {code}"
    message = redact_secrets(text=f"{operation} ({detail}): {exc}", secrets=secrets)
    return DocpipeException(
        message=message,
        status_code=503 if _is_unreachable(exc) else 500,
        error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
    )


class SingleStoreClient:
    """Manages the connection, TLS configuration, and lifecycle of a SingleStore database connection.

    Responsibilities:
    - Connection creation with the configured TLS mode and timeouts
    - Parameterized statement execution and row fetching
    - Idempotent connection closure
    - Secret redaction across error messages and log output

    The ``singlestoredb`` driver does not provide a connection pool, so the client holds a single connection that
    the adapter reuses for its lifetime.
    """

    def __init__(
        self,
        *,
        host: str = "localhost",
        port: int = 3306,
        user: str = "root",
        password: str | None = None,
        database: str,
        ssl_mode: str = "require",
        ssl_ca: str | None = None,
        timeout_connect: int = 10,
        timeout_query: int = 60,
    ) -> None:
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.ssl_mode = ssl_mode.strip().lower() if isinstance(ssl_mode, str) else ssl_mode
        self.ssl_ca = ssl_ca
        self.timeout_connect = timeout_connect
        self.timeout_query = timeout_query

        self._connection: Any = None
        self._resolved_secrets: list[str] = []

    @staticmethod
    def build_ssl_options(*, ssl_mode: str, ssl_ca: str | None) -> dict[str, Any]:
        """Map an ssl_mode to the TLS keyword arguments of ``singlestoredb.connect``.

        - ``disable``: no TLS.
        - ``require``: TLS handshake without certificate verification (``ssl_cipher`` forces the handshake).
        - ``verify_ca``: TLS with certificate chain verification against ``ssl_ca`` or the system trust store.
        - ``verify_identity``: ``verify_ca`` plus host name verification; the driver only checks the host name when a
          CA file is given, so the system CA file is the fallback.
        """
        mode = ssl_mode.strip().lower() if isinstance(ssl_mode, str) else ssl_mode
        if mode == "disable":
            return {"ssl_disabled": True}
        if mode == "require":
            options: dict[str, Any] = {"ssl_cipher": "DEFAULT"}
            if ssl_ca:
                options["ssl_ca"] = ssl_ca
            return options
        if mode == "verify_ca":
            options = {"ssl_verify_cert": True}
            if ssl_ca:
                options["ssl_ca"] = ssl_ca
            return options
        if mode == "verify_identity":
            ca_file = ssl_ca or ssl.get_default_verify_paths().cafile
            if not ca_file:
                raise DocpipeException(
                    message="ssl_mode 'verify_identity' needs ssl_ca: no system CA file was found",
                    status_code=400,
                    error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                )
            return {
                "ssl_verify_cert": True,
                "ssl_verify_identity": True,
                "ssl_ca": ca_file,
            }
        raise DocpipeException(
            message=f"Unsupported ssl_mode: '{ssl_mode}'",
            status_code=400,
            error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
        )

    @property
    def resolved_secrets(self) -> list[str]:
        """Resolved credential values, available once the connection has been built."""
        return list(self._resolved_secrets)

    def redact(self, text: str) -> str:
        """Redact known credentials and URL credentials from text."""
        return redact_secrets(text=text, secrets=self._resolved_secrets)

    def connect(self) -> Any:
        """Establish the connection to SingleStore and return it."""
        if self._connection is not None:
            return self._connection

        # The client can be built without SingleStoreConfig validation (flow enrichment), so it enforces the TLS
        # rule itself and never sends a password over an unencrypted connection.
        if self.password and self.ssl_mode == "disable":
            raise DocpipeException(
                message=(
                    "ssl_mode 'disable' is not allowed when a password is configured; "
                    "credentials must not be sent over an unencrypted connection"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        password = self._resolve_password()
        ssl_options = self.build_ssl_options(ssl_mode=self.ssl_mode, ssl_ca=self.ssl_ca)
        target = f"{self.host}:{self.port}/{self.database}"
        logger.info("Connecting to SingleStore at %s (ssl_mode=%s)", target, self.ssl_mode)

        try:
            connection = self._connect_with_deadline(
                host=self.host,
                port=self.port,
                user=self.user,
                password=password,
                database=self.database,
                connect_timeout=self.timeout_connect,
                autocommit=True,
                **ssl_options,
            )
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to connect to SingleStore at '{target}'",
                secrets=self._resolved_secrets,
            ) from None

        self._connection = connection
        self._apply_socket_timeouts()
        self._apply_query_timeout()
        return self._connection

    def get_connection(self) -> Any:
        """Return the open connection, connecting if not already connected."""
        if self._connection is None:
            return self.connect()
        return self._connection

    def execute(self, *, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> int:
        """Run a parameterized statement and return the affected row count."""
        connection = self.get_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                return int(cursor.rowcount or 0)
        except Exception as exc:
            self._discard_if_lost(exc)
            raise to_docpipe_exception(
                exc=exc, operation="SingleStore statement failed", secrets=self._resolved_secrets
            ) from None

    def fetch_all(self, *, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> list[tuple[Any, ...]]:
        """Run a parameterized query and return all rows as tuples."""
        connection = self.get_connection()
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql, params)
                return [tuple(row) for row in cursor.fetchall()]
        except Exception as exc:
            self._discard_if_lost(exc)
            raise to_docpipe_exception(
                exc=exc, operation="SingleStore query failed", secrets=self._resolved_secrets
            ) from None

    def close(self) -> None:
        """Close the connection to SingleStore idempotently."""
        if self._connection is not None:
            try:
                self._connection.close()
            except Exception as exc:
                logger.warning("Error closing SingleStore connection: %s", self.redact(str(exc)))
            finally:
                self._connection = None

    def _resolve_password(self) -> str | None:
        """Resolve the configured password (literal or environment reference) and register it for redaction."""
        self._resolved_secrets = []
        if not self.password:
            return None
        try:
            resolved = str(resolve_env_var(self.password))
        except ValueError:
            raise DocpipeException(
                message="password references an environment variable that is not set",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None
        self._resolved_secrets.append(resolved)
        return resolved

    def _connect_with_deadline(self, **connect_kwargs: Any) -> Any:
        """Open a connection, giving up when the server accepts the TCP connection but never completes the handshake.

        ``connect_timeout`` only bounds the TCP connect: the driver reads the handshake from a socket without a
        timeout and ``read_timeout`` is not forwarded by ``singlestoredb.connect``. The connect therefore runs in a
        worker thread; one that finishes after the deadline closes its own connection.
        """
        deadline = self.timeout_connect + _READ_TIMEOUT_GRACE_SECONDS
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="singlestore-connect")
        future = executor.submit(singlestoredb.connect, **connect_kwargs)
        executor.shutdown(wait=False)
        try:
            return future.result(timeout=deadline)
        except FutureTimeoutError:
            future.add_done_callback(self._close_abandoned_connection)
            raise TimeoutError(f"SingleStore handshake did not complete within {deadline} seconds") from None

    @staticmethod
    def _close_abandoned_connection(future: "Future[Any]") -> None:
        """Close a connection that was opened after its connect attempt had already timed out."""
        if future.cancelled() or future.exception() is not None:
            return
        with contextlib.suppress(Exception):
            future.result().close()

    def _discard_if_lost(self, exc: BaseException) -> None:
        """Drop the connection when exc shows it was lost, so the next statement reconnects."""
        if _is_connection_lost(exc):
            logger.warning("SingleStore connection lost; it will be re-established on the next statement")
            self.close()

    def _apply_socket_timeouts(self) -> None:
        """Bound socket reads and writes so a vanished server cannot hang a statement forever.

        ``singlestoredb.connect`` does not forward ``read_timeout`` and ``write_timeout`` to the underlying
        connection, so they are set on it after it opens. A driver without those attributes keeps its defaults.
        """
        for attribute, seconds in (
            ("_read_timeout", self.timeout_query + _READ_TIMEOUT_GRACE_SECONDS),
            ("_write_timeout", self.timeout_query),
        ):
            if hasattr(self._connection, attribute):
                setattr(self._connection, attribute, seconds)

    def _apply_query_timeout(self) -> None:
        """Best-effort session query timeout; servers that reject the variable keep their default."""
        try:
            with self._connection.cursor() as cursor:
                cursor.execute("SET SESSION max_execution_time = %s", (self.timeout_query * 1000,))
        except Exception as exc:
            with contextlib.suppress(Exception):
                logger.debug("Could not apply SingleStore query timeout: %s", self.redact(str(exc)))
