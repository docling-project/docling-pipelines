# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dead-letter record publishing, error sanitization, and placeholder event creation."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from docpipe.core.event_streaming.models import (
    DLQ_UNPARSEABLE_ROUTING_KEY,
    ROUTING_KEY_PATTERN,
    InputEvent,
    InputEventOperation,
)
from docpipe.integrations.secrets.registry import scrub
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Max byte limit for sanitized error messages in headers
MAX_ERROR_MESSAGE_BYTES = 512
MAX_ERROR_CLASS_CHARS = 128

# Max recovered field lengths for placeholder events so oversized malformed payloads
# can never exceed broker message size limits and wedge a partition.
MAX_PLACEHOLDER_FILE_REFERENCE_CHARS = 512
MAX_PLACEHOLDER_ROUTING_KEY_CHARS = 256

_UUID_PATTERN = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_ROUTING_KEY_RE = re.compile(ROUTING_KEY_PATTERN)

# Redaction patterns
_STACK_TRACE_RE = re.compile(
    r"Traceback \(most recent call last\):.*?(?=\n\w|\Z)|File \"[^\"]+\", line \d+.*",
    re.DOTALL,
)
_CREDENTIAL_RE = re.compile(
    r"""(?i)['"]?(?:password|passwd|secret|token|api_key|access_key|auth_token|client_secret)['"]?\s*[:=]\s*"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;'"}\]]+)"""
)
_URI_WITH_AUTH_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/@]+:[^@\s/]+@[^\s]+")
_URI_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+")
_BASIC_AUTH_RE = re.compile(r"(?i)authorization\s*[:=]\s*basic\s+[a-zA-Z0-9._~+/=-]+")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[a-zA-Z0-9._~+/-]+=*")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?\b")
_IPV6_RE = re.compile(
    r"(?<![A-Za-z0-9_:])(?:"
    r"(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,6}:[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,5}(?::[0-9a-fA-F]{1,4}){1,2}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,4}(?::[0-9a-fA-F]{1,4}){1,3}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,3}(?::[0-9a-fA-F]{1,4}){1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,2}(?::[0-9a-fA-F]{1,4}){1,5}"
    r"|[0-9a-fA-F]{1,4}:(?::[0-9a-fA-F]{1,4}){1,6}"
    r"|:(?::[0-9a-fA-F]{1,4}){1,7}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,7}:"
    r")(?![A-Za-z0-9_:])"
)
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN[A-Z\s]+KEY-----.*?-----END[A-Z\s]+KEY-----", re.DOTALL)
_FILE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9._-])(?:/[a-zA-Z0-9._-]+){2,}"
    r"|(?:[a-zA-Z]:\\[a-zA-Z0-9._\-\\]+)"
    r"|(?<![A-Za-z0-9._-])\.[/\\][a-zA-Z0-9._\-/\\*]+"
)


class _KafkaProducer(Protocol):
    """Minimal Kafka producer interface used by ``DeadLetterPublisher``."""

    def produce(
        self,
        *,
        topic: str,
        key: bytes | str | None,
        value: bytes,
        headers: list[tuple[str, bytes]],
        on_delivery: Callable[[Any, Any], None],
    ) -> None: ...

    def flush(self, *, timeout: float) -> int: ...


class _EventSerializer(Protocol):
    """Callable serializer accepting a JSON-compatible dict and an optional context."""

    def __call__(self, obj: dict[str, Any], ctx: Any) -> bytes: ...


class ErrorSanitizer:
    """Sanitize error classes and error messages for inclusion in dead-letter headers and logs."""

    @staticmethod
    def sanitize_class(error: Exception | str | None) -> str:
        """Extract and sanitize an error class name.

        Args:
            error: Exception instance, error string, or ``None``.

        Returns:
            A cleaned class name capped to ``MAX_ERROR_CLASS_CHARS`` characters,
            defaulting to ``"UnknownError"``.
        """
        if error is None:
            return "UnknownError"
        if isinstance(error, Exception):
            class_name = type(error).__name__
        else:
            class_name = str(error).strip().split(":")[0].strip() or "UnknownError"

        # Keep only alphanumeric, underscore, dot, and hyphen chars
        cleaned = re.sub(r"[^\w.-]", "", class_name)[:MAX_ERROR_CLASS_CHARS]
        return cleaned or "UnknownError"

    @staticmethod
    def sanitize_message(error: Exception | str | None) -> str:
        """Sanitize an error message to remove secrets, paths, URIs, IPs, and stack traces.

        Args:
            error: Exception instance, error string, or ``None``.

        Returns:
            A whitespace-normalized, redacted message capped to ``MAX_ERROR_MESSAGE_BYTES`` UTF-8 bytes.
        """
        if error is None:
            return "An unknown error occurred"

        raw_message = str(error) if not isinstance(error, str) else error
        if not raw_message.strip():
            return "An empty error occurred"

        # 0. Scrub any registered secrets (including URL-encoded and base64 forms)
        text = scrub(raw_message)

        # 1. Strip stack traces
        text = _STACK_TRACE_RE.sub("[STACK TRACE REDACTED]", text)

        # 2. Redact private keys
        text = _PRIVATE_KEY_RE.sub("[PRIVATE KEY REDACTED]", text)

        # 3. Redact URIs with credentials
        text = _URI_WITH_AUTH_RE.sub("[URI WITH CREDENTIALS REDACTED]", text)

        # 4. Redact Basic and Bearer authorization tokens
        text = _BASIC_AUTH_RE.sub("[AUTH CREDENTIAL REDACTED]", text)
        text = _BEARER_RE.sub("[BEARER TOKEN REDACTED]", text)

        # 5. Redact JWT tokens
        text = _JWT_RE.sub("[JWT REDACTED]", text)

        # 6. Redact key-value credentials (including JSON keys and quoted values with spaces)
        text = _CREDENTIAL_RE.sub("[CREDENTIAL REDACTED]", text)

        # 7. Redact generic URIs
        text = _URI_RE.sub("[URI REDACTED]", text)

        # 8. Redact emails
        text = _EMAIL_RE.sub("[EMAIL REDACTED]", text)

        # 9. Temporarily mask UUIDs so file path / IP regexes don't touch them
        uuids: list[str] = []

        def _mask_uuid(match: re.Match[str]) -> str:
            uuids.append(match.group(0))
            return f"__UUID_TOKEN_{len(uuids) - 1}__"

        text_with_masked_uuids = _UUID_PATTERN.sub(_mask_uuid, text)

        # 10. Redact IPv4 / IPv6
        text_with_masked_uuids = _IPV4_RE.sub("[IP REDACTED]", text_with_masked_uuids)
        text_with_masked_uuids = _IPV6_RE.sub("[IP REDACTED]", text_with_masked_uuids)

        # 11. Redact file system paths
        text_with_masked_uuids = _FILE_PATH_RE.sub("[PATH REDACTED]", text_with_masked_uuids)

        # Restore UUIDs
        for idx, orig_uuid in enumerate(uuids):
            text_with_masked_uuids = text_with_masked_uuids.replace(f"__UUID_TOKEN_{idx}__", orig_uuid)

        # 12. Normalize whitespace
        sanitized = re.sub(r"\s+", " ", text_with_masked_uuids).strip()

        # 13. Cap to 512 bytes (UTF-8)
        encoded = sanitized.encode("utf-8")
        if len(encoded) > MAX_ERROR_MESSAGE_BYTES:
            return encoded[: MAX_ERROR_MESSAGE_BYTES - 3].decode("utf-8", errors="ignore") + "..."

        return sanitized


def build_placeholder_event(
    *,
    raw_bytes: bytes | None,
    source_topic: str,
    source_partition: int,
    source_offset: int,
    error: Exception | str,
) -> tuple[InputEvent, dict[str, str]]:
    """Build a schema-valid placeholder ``InputEvent`` and headers for an unparseable message.

    Attempts lightweight JSON recovery (including stripping the 5-byte Confluent wire header)
    without invoking the schema deserializer or attaching raw bytes to headers. Recovered fields
    are length-bounded so malformed oversized records cannot exceed broker size limits.

    Args:
        raw_bytes: Raw Kafka message value bytes, or ``None``.
        source_topic: Kafka input topic name.
        source_partition: Kafka input partition number.
        source_offset: Kafka input offset.
        error: Exception or error string describing the deserialization or validation failure.

    Returns:
        Tuple of ``(placeholder_event, headers)`` ready for dead-letter publication.
    """
    failed_at = datetime.now(UTC).isoformat()
    error_class = ErrorSanitizer.sanitize_class(error)
    error_message = ErrorSanitizer.sanitize_message(error)

    recovered_routing_key: str | None = None
    recovered_operation: InputEventOperation | None = None
    recovered_file_reference: str | None = None

    if raw_bytes:
        parsed = None
        try:
            parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        except Exception:
            if len(raw_bytes) > 5 and raw_bytes[0] == 0:
                try:
                    parsed = json.loads(raw_bytes[5:].decode("utf-8", errors="replace"))
                except Exception as parse_exc:
                    logger.debug("Could not recover fields from wire-formatted payload: %s", type(parse_exc).__name__)

        if isinstance(parsed, dict):
            # Try to recover routing key if valid (bounded to prevent oversized headers)
            rk = parsed.get("routing_key")
            if isinstance(rk, str):
                rk_bounded = rk[:MAX_PLACEHOLDER_ROUTING_KEY_CHARS].rstrip(".")
                if _ROUTING_KEY_RE.match(rk_bounded) and rk_bounded.lower() != DLQ_UNPARSEABLE_ROUTING_KEY:
                    recovered_routing_key = rk_bounded

            # Try to recover operation if valid
            op = parsed.get("operation")
            if isinstance(op, str) and op.lower() in {
                InputEventOperation.CREATE.value,
                InputEventOperation.UPDATE.value,
                InputEventOperation.DELETE.value,
            }:
                recovered_operation = InputEventOperation(op.lower())

            # Try to recover file reference if valid string (bounded to prevent oversized messages)
            fr = parsed.get("file_reference")
            if isinstance(fr, str) and fr.strip():
                recovered_file_reference = fr.strip()[:MAX_PLACEHOLDER_FILE_REFERENCE_CHARS]

    placeholder_event = InputEvent(
        event_id=uuid4(),
        event_timestamp=datetime.now(UTC),
        routing_key=DLQ_UNPARSEABLE_ROUTING_KEY,
        operation=recovered_operation or InputEventOperation.CREATE,
        file_reference=recovered_file_reference or "unknown",
    )

    headers = {
        "x-source-topic": source_topic,
        "x-source-partition": str(source_partition),
        "x-source-offset": str(source_offset),
        "x-failed-at": failed_at,
        "x-error-class": error_class,
        "x-error-message": error_message,
        "x-dlq-placeholder": "true",
    }
    if recovered_routing_key:
        headers["x-original-routing-key"] = recovered_routing_key

    return placeholder_event, headers


class DeadLetterPublisher:
    """Publish schema-validated dead-letter events to the configured dead-letter topic."""

    def __init__(
        self,
        *,
        producer: _KafkaProducer,
        schema_registry_client: object,
        dlq_topic: str,
        schema_str: str,
        serializer: _EventSerializer | None = None,
        serialization_context_factory: Callable[[str], Any] | None = None,
    ) -> None:
        """Initialize the dead-letter publisher.

        Args:
            producer: Idempotent Kafka producer configured with ``acks="all"``.
            schema_registry_client: Schema Registry client for JSON Schema serialization.
            dlq_topic: Target dead-letter topic name.
            schema_str: JSON Schema string matching the input topic contract.
            serializer: Optional serializer override (primarily for unit tests).
            serialization_context_factory: Optional factory returning a ``SerializationContext``
                for ``dlq_topic``. Defaults to confluent-kafka's ``SerializationContext`` when
                using the default ``JSONSerializer``.
        """
        self._producer = producer
        self._schema_registry_client = schema_registry_client
        self._dlq_topic = dlq_topic
        self._schema_str = schema_str

        if serializer is not None:
            self._serializer = serializer
            self._context_factory = serialization_context_factory
        else:
            from confluent_kafka.schema_registry.json_schema import JSONSerializer
            from confluent_kafka.serialization import MessageField, SerializationContext

            self._serializer = JSONSerializer(schema_str, schema_registry_client)
            self._context_factory = serialization_context_factory or (
                lambda topic: SerializationContext(topic, MessageField.VALUE)
            )

    def publish(
        self,
        *,
        event: InputEvent,
        headers: dict[str, str],
        key: bytes | str | None = None,
    ) -> None:
        """Serialize an event with the registered schema and confirm delivery to the dead-letter topic.

        Args:
            event: Validated ``InputEvent`` (or placeholder event) to publish.
            headers: String metadata headers (e.g., ``x-source-*`` and ``x-error-*``).
            key: Original Kafka message key to preserve ordering metadata.

        Raises:
            RuntimeError: If Kafka reports a delivery callback error or the producer flush times out
                before delivery is confirmed.
        """
        serialization_context = self._context_factory(self._dlq_topic) if self._context_factory is not None else None
        payload = self._serializer(event.model_dump(mode="json"), serialization_context)

        kafka_headers = [(k, v.encode("utf-8")) for k, v in headers.items()]

        delivery_error: list[Exception] = []
        delivery_status = {"delivered": False}

        def _on_delivery(err: object, msg: object) -> None:
            if err is not None:
                delivery_error.append(RuntimeError(f"Kafka dead-letter delivery failed: {err}"))
            else:
                delivery_status["delivered"] = True

        self._producer.produce(
            topic=self._dlq_topic,
            key=key,
            value=payload,
            headers=kafka_headers,
            on_delivery=_on_delivery,
        )
        remaining = self._producer.flush(timeout=10.0)

        if delivery_error:
            raise delivery_error[0]

        if remaining != 0 or not delivery_status["delivered"]:
            raise RuntimeError("Failed to deliver dead-letter record within flush timeout")

        logger.info(
            "Published event to dead-letter topic topic=%s event_id=%s routing_key=%s",
            self._dlq_topic,
            event.event_id,
            event.routing_key,
        )
