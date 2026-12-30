# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chroma client wrapper: settings, bounded connecting, complete closing, error classification and redaction.

``chromadb-client`` offers no timeout and leaves its HTTP sessions open, so this module relies on a few of its
private names. The dependency is pinned, and connecting fails when one of them is missing.
"""

import json
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, ClassVar

import httpx
from chromadb.api.client import Client
from chromadb.api.shared_system_client import SharedSystemClient
from chromadb.config import DEFAULT_DATABASE, DEFAULT_TENANT, Settings
from chromadb.errors import ChromaError

from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import (
    AUTH_TOKEN,
    CONNECTION_CLOUD,
    HEADER_CHROMA_TOKEN,
    ChromaConfig,
)
from docpipe.core.operators.vectordb.adapters.outbound.chroma.constants import (
    CLOUD_HOST,
    CLOUD_PORT,
    MAX_REASON_LENGTH,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.integrations.secrets.registry import SecretRegistry
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_BEARER_RE = re.compile(r"(?i)(bearer\s+)[^\s\"',]+")
_TEMPORARY_STATUSES = frozenset({429, 502, 503, 504})
_REJECTED_STATUSES = frozenset({400, 413, 422})
_PERSISTENT_STATUSES = frozenset({401, 403, 404})
_REFUSED_STATUSES = frozenset({401, 403})
_MIN_TIMEOUT_SECONDS = 0.05


class FailureKind(StrEnum):
    """What a failed request says about the next step."""

    TEMPORARY = "temporary"  # retry the same request
    REJECTED = "rejected"  # the content is at fault: split the batch
    PERSISTENT = "persistent"  # every later request would fail too: stop
    OTHER = "other"  # unknown: fail this request only


def redact_secrets(*, text: str, secrets: list[str]) -> str:
    """Replace each non-empty secret, also in its encoded forms, and any bearer token in text with a mask."""
    forms = {form for secret in secrets if secret for form in SecretRegistry.derive_forms(value=secret)}
    for form in sorted(forms, key=len, reverse=True):  # a form can be part of a longer one
        text = text.replace(form, "***")
    return _BEARER_RE.sub(r"\1***", text)


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Yield exc and its causes. The SDK often re-raises transport errors as a plain ValueError."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def failure_status(exc: BaseException) -> int | None:
    """Return the HTTP status behind exc, or None. Decided by type, never by message text."""
    for current in _exception_chain(exc):
        if isinstance(current, ChromaError):
            return int(current.code())
        if isinstance(current, httpx.HTTPStatusError):
            return int(current.response.status_code)
    return None


def is_not_found(exc: BaseException) -> bool:
    """Return True when the server reported that the resource does not exist."""
    return failure_status(exc) == 404


def is_refused(exc: BaseException) -> bool:
    """Return True when the server, or a proxy in front of it, refused the credentials."""
    return failure_status(exc) in _REFUSED_STATUSES


def classify_failure(exc: BaseException) -> FailureKind:
    """Classify a failed request by exception type and HTTP status."""
    if any(isinstance(current, (httpx.TransportError, TimeoutError)) for current in _exception_chain(exc)):
        return FailureKind.TEMPORARY
    status = failure_status(exc)
    if status in _TEMPORARY_STATUSES:
        return FailureKind.TEMPORARY
    if status in _REJECTED_STATUSES:
        return FailureKind.REJECTED
    if status in _PERSISTENT_STATUSES:
        return FailureKind.PERSISTENT
    # Without a status, the SDK's own validation refused the content before anything was sent. An answer that is
    # not JSON is a ValueError too, but says nothing about the content.
    if status is None and isinstance(exc, (ValueError, TypeError)) and not isinstance(exc, json.JSONDecodeError):
        return FailureKind.REJECTED
    return FailureKind.OTHER


def describe_failure(*, exc: BaseException, secrets: list[str]) -> str:
    """Return a redacted, shortened description of exc."""
    status = failure_status(exc)
    suffix = f", status {status}" if status is not None else ""
    text = redact_secrets(text=f"{exc.__class__.__name__}{suffix}: {exc}", secrets=secrets)
    return text if len(text) <= MAX_REASON_LENGTH else f"{text[:MAX_REASON_LENGTH]}..."


def to_docpipe_exception(*, exc: Exception, operation: str, secrets: list[str]) -> DocpipeException:
    """Convert exc into a DocpipeException with a redacted message.

    An unreachable or overloaded server gives status 503, any other failure 500. Raise the result with
    ``from None``: the SDK exception can carry credentials, which tracebacks would print.
    """
    if isinstance(exc, DocpipeException):
        return exc
    return DocpipeException(
        message=f"{operation}: {describe_failure(exc=exc, secrets=secrets)}",
        status_code=503 if classify_failure(exc) is FailureKind.TEMPORARY else 500,
        error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ConnectionSettings:
    """Everything that decides which server a client talks to, and as whom."""

    SECRET_FIELDS: ClassVar[tuple[str, ...]] = ("api_key",)

    host: str
    port: int
    secure: bool
    tenant: str | None  # None: taken from the key
    database: str | None
    auth_header: str | None  # None: no authentication
    api_key: str = field(repr=False)
    timeout: int
    mask_host: bool = False

    @classmethod
    def from_config(cls, config: ChromaConfig) -> "ConnectionSettings":
        """Resolve references and apply the defaults of the connection type."""
        tenant, database = config.resolved("tenant"), config.resolved("database")
        if config.connection_type == CONNECTION_CLOUD:
            return cls(
                host=CLOUD_HOST,
                port=CLOUD_PORT,
                secure=True,
                tenant=tenant,
                database=database,
                auth_header=HEADER_CHROMA_TOKEN,
                api_key=config.resolved("api_key") or "",
                timeout=config.timeout,
            )
        with_token = config.auth_type == AUTH_TOKEN
        return cls(
            host=(config.resolved("host") or "").lower(),
            port=config.port,
            secure=config.secure,
            tenant=tenant or DEFAULT_TENANT,
            database=database or DEFAULT_DATABASE,
            auth_header=config.auth_header if with_token else None,
            api_key=(config.resolved("api_key") or "") if with_token else "",
            timeout=config.timeout,
            mask_host=config.mask_host,
        )

    @property
    def endpoint(self) -> str:
        """Return the target for messages, without credentials."""
        return f"Chroma at {'***' if self.mask_host else self.host}:{self.port}"

    @property
    def secrets(self) -> list[str]:
        """Return the values that must not appear in messages."""
        return [value for value in (self.api_key, self.host if self.mask_host else "") if value]


class _IsolatedSettings(Settings):  # type: ignore[misc]
    """SDK settings that come from code only.

    The SDK also reads a ``.env`` file and ``CHROMA_*`` variables, which could change the server, the credentials or
    the certificate check. Passing explicit values is not enough: dictionaries, such as the headers, are merged.
    """

    @classmethod
    def settings_customise_sources(cls, settings_cls: Any, init_settings: Any, **_other_sources: Any) -> Any:
        """Use the arguments of the constructor and no other source."""
        return (init_settings,)


def build_sdk_settings(*, settings: ConnectionSettings, max_connections: int) -> Settings:
    """Build the SDK settings of a connection."""
    headers: dict[str, str] = {}
    if settings.auth_header == HEADER_CHROMA_TOKEN:
        headers["X-Chroma-Token"] = settings.api_key
    elif settings.auth_header is not None:
        headers["Authorization"] = f"Bearer {settings.api_key}"
    host = f"[{settings.host}]" if ":" in settings.host else settings.host  # IPv6 literal inside a URL
    return _IsolatedSettings(
        chroma_api_impl="chromadb.api.fastapi.FastAPI",
        # A full URL, because the SDK drops the port of a bare host name that starts with "http".
        chroma_server_host=f"{'https' if settings.secure else 'http'}://{host}:{settings.port}",
        chroma_server_http_port=settings.port,
        chroma_server_ssl_enabled=settings.secure,
        chroma_server_headers=headers,
        # Lets the SDK take the tenant and database from the key.
        chroma_overwrite_singleton_tenant_database_access_from_auth=(
            settings.tenant is None or settings.database is None
        ),
        chroma_http_max_connections=max_connections,
        chroma_http_max_keepalive_connections=max_connections,
        anonymized_telemetry=False,
    )


def _forget_systems(systems: list[Any]) -> None:
    """Remove what the SDK leaves in its registry after a client is closed or fails to connect."""
    registry = SharedSystemClient._identifier_to_system
    for identifier, system in list(registry.items()):
        if any(system is own for own in systems):
            registry.pop(identifier, None)


class _BoundedClient(Client):  # type: ignore[misc]
    """SDK client whose requests are bounded from the first one on.

    The SDK creates its sessions without a timeout and sends several requests inside its constructor. The two
    overridden methods run right before those requests, so they set the timeout first.
    """

    def __init__(self, *, timeout: float, tenant: str | None, database: str | None, settings: Settings) -> None:
        self._connect_deadline = time.monotonic() + timeout
        self.http_sessions: list[Any] = []
        self.systems: list[Any] = []
        try:
            super().__init__(tenant=tenant, database=database, settings=settings)
            if len(self.http_sessions) != 2:
                raise RuntimeError("The installed Chroma client is not supported: its timeout cannot be set")
        except BaseException:
            for session in self.http_sessions:
                session.close()
            _forget_systems(self.systems)
            raise
        for session in self.http_sessions:
            session.timeout = httpx.Timeout(timeout)

    def get_user_identity(self) -> Any:
        """Bound the main session, then ask who the credentials belong to."""
        if not self.http_sessions:
            self._bound_session(server=self._server, system=self._system)
        return super().get_user_identity()

    def _validate_tenant_database(self, tenant: str, database: str) -> None:
        """Bound the admin session, then check the tenant and database."""
        if len(self.http_sessions) == 1:
            self._bound_session(server=self._admin_client._server, system=self._admin_client._system)
        super()._validate_tenant_database(tenant=tenant, database=database)

    def _bound_session(self, *, server: Any, system: Any) -> None:
        """Limit the session of a server API to the time that is left for connecting."""
        self.systems.append(system)
        session = server._session
        self.http_sessions.append(session)
        remaining = self._connect_deadline - time.monotonic()
        session.timeout = httpx.Timeout(max(_MIN_TIMEOUT_SECONDS, remaining))


class ChromaConnection:
    """One open SDK client."""

    def __init__(self, *, sdk: Any, settings: ConnectionSettings) -> None:
        self.sdk = sdk
        self._settings = settings
        self._closed = False
        self._close_lock = threading.Lock()

    @classmethod
    def open(cls, *, settings: ConnectionSettings, max_connections: int) -> "ChromaConnection":
        """Connect and return the connection.

        Raises:
            DocpipeException: The server is unreachable (503) or refused the connection (500).
        """
        try:
            sdk = _BoundedClient(
                timeout=settings.timeout,
                tenant=settings.tenant,
                database=settings.database,
                settings=build_sdk_settings(settings=settings, max_connections=max_connections),
            )
            return cls(sdk=sdk, settings=settings)
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc, operation=f"Failed to connect to {settings.endpoint}", secrets=settings.secrets
            ) from None

    def close(self) -> None:
        """Close the SDK client and what it leaves behind: its sessions and registry entries. Safe to repeat."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        for resource in (self.sdk, *self.sdk.http_sessions):
            try:
                resource.close()
            except Exception as exc:
                logger.debug(
                    "Closing the Chroma client failed: %s",
                    describe_failure(exc=exc, secrets=self._settings.secrets),
                )
        _forget_systems(self.sdk.systems)
