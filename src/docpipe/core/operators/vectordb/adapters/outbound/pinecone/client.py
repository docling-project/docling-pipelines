# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pinecone client wrapper for connection, authentication, and lifecycle management."""

import contextlib
import re
from typing import Any

from docpipe.core.operators.operator_utils import resolve_env_var
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import DEFAULT_TIMEOUT
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_AUTH_HEADER_RE = re.compile(r"(?i)(bearer\s+)[^\s\"',]+")


def redact_secrets(*, text: str, secrets: list[str]) -> str:
    """Replace each non-empty secret and any bearer token in text with a mask."""
    if not text:
        return text
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "***")
    return _AUTH_HEADER_RE.sub(r"\1***", redacted)


def _is_unreachable(exc: BaseException) -> bool:
    """Return True when exc or its cause chain indicates a network/timeout failure."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (TimeoutError, ConnectionError, OSError)):
            return True
        name = current.__class__.__name__.lower()
        if "timeout" in name or "connection" in name or "unreachable" in name:
            return True
        current = current.__cause__ or current.__context__
    return False


def to_docpipe_exception(*, exc: Exception, operation: str, secrets: list[str]) -> DocpipeException:
    """Convert any exception raised by a Pinecone operation into a DocpipeException with a redacted message.

    Callers should raise the returned exception ``from None`` so unredacted SDK exceptions do not
    remain attached in ``__cause__``.
    """
    if isinstance(exc, DocpipeException):
        return exc
    detail = exc.__class__.__name__
    status = getattr(exc, "status", None)
    if status is not None:
        detail += f", status {status}"
    message = redact_secrets(text=f"{operation} ({detail}): {exc}", secrets=secrets)
    return DocpipeException(
        message=message,
        status_code=503 if _is_unreachable(exc) else 500,
        error_code=ErrorCode.OPERATOR_EXECUTION_FAILED,
    )


class PineconeClient:
    """Manages connection, authentication, and lifecycle for the Pinecone Python SDK client."""

    def __init__(
        self,
        *,
        api_key: str,
        host: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self.api_key = api_key
        self.host = host
        self.timeout = timeout
        self._client: Any = None
        self._resolved_secrets: list[str] = []

    @property
    def resolved_secrets(self) -> list[str]:
        """Resolved credential values, available once the connection has been built."""
        return list(self._resolved_secrets)

    def connect(self) -> Any:
        """Establish a Pinecone SDK client instance and return it."""
        if self._client is not None:
            return self._client

        try:
            from pinecone import Pinecone  # type: ignore[import-not-found]
        except ImportError:
            raise DocpipeException(
                message="The 'pinecone' package is required for provider 'pinecone'. Install it with: pip install pinecone",
                status_code=500,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None

        if not self.api_key or not self.api_key.strip():
            raise DocpipeException(
                message="api_key is required for Pinecone",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        try:
            resolved_key = str(resolve_env_var(self.api_key))
        except ValueError as exc:
            raise DocpipeException(
                message=str(exc),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            ) from None

        self._resolved_secrets = [resolved_key]
        logger.info("Initializing Pinecone client (direct_host=%s)", bool(self.host))

        try:
            self._client = Pinecone(api_key=resolved_key, timeout=self.timeout)
            return self._client
        except Exception as exc:
            if isinstance(exc, DocpipeException):
                raise
            raise to_docpipe_exception(
                exc=exc,
                operation="Failed to initialize Pinecone client",
                secrets=self._resolved_secrets,
            ) from None

    def get_client(self) -> Any:
        """Return connected Pinecone client, connecting if not already connected."""
        if self._client is None:
            return self.connect()
        return self._client

    def get_index(self, *, index_name: str) -> Any:
        """Return a Pinecone Index handle using direct host if configured, else index_name."""
        client = self.get_client()
        try:
            if self.host:
                return client.Index(host=self.host)
            return client.Index(name=index_name)
        except Exception as exc:
            if isinstance(exc, DocpipeException):
                raise
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to open Pinecone index '{index_name}'",
                secrets=self._resolved_secrets,
            ) from None

    def close(self) -> None:
        """Release the Pinecone client reference idempotently."""
        if self._client is not None:
            with contextlib.suppress(Exception):
                close_fn = getattr(self._client, "close", None)
                if callable(close_fn):
                    close_fn()
            self._client = None

    def _redact(self, *, text: str) -> str:
        """Redact known credentials and Authorization headers from text."""
        return redact_secrets(text=text, secrets=self._resolved_secrets)
