# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore client wrapper for connection, TLS configuration, and lifecycle management."""

import contextlib
import re
from typing import Any

import certifi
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


def _is_unreachable(exc: BaseException) -> bool:
    """True when exc, or any exception in its cause/context chain, means the server is unreachable or timed out."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError | singlestoredb.exceptions.InterfaceError):
            return True
        if (
            isinstance(current, singlestoredb.exceptions.OperationalError)
            and _error_code(current) in _UNREACHABLE_ERRNOS
        ):
            return True
        current = current.__cause__ or current.__context__
    return False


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
          CA file is given, so the certifi bundle is the fallback.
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
            return {
                "ssl_verify_cert": True,
                "ssl_verify_identity": True,
                "ssl_ca": ssl_ca or certifi.where(),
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
            connection = singlestoredb.connect(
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

    def _apply_query_timeout(self) -> None:
        """Best-effort session query timeout; servers that reject the variable keep their default."""
        try:
            with self._connection.cursor() as cursor:
                cursor.execute("SET SESSION max_execution_time = %s", (self.timeout_query * 1000,))
        except Exception as exc:
            with contextlib.suppress(Exception):
                logger.debug("Could not apply SingleStore query timeout: %s", self.redact(str(exc)))
