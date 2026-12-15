# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dead-letter record publishing, error sanitization, and placeholder event creation."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from docpipe.core.event_streaming.models import (
    DLQ_UNPARSEABLE_ROUTING_KEY,
    ROUTING_KEY_PATTERN,
    InputEvent,
    InputEventOperation,
)
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# Max byte limit for sanitized error messages in headers
MAX_ERROR_MESSAGE_BYTES = 512
MAX_ERROR_CLASS_CHARS = 128

_UUID_PATTERN = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_ROUTING_KEY_RE = re.compile(ROUTING_KEY_PATTERN)

# Redaction patterns
_STACK_TRACE_RE = re.compile(
    r"Traceback \(most recent call last\):.*?(?=\n\w|\Z)|File \"[^\"]+\", line \d+.*",
    re.DOTALL,
)
_CREDENTIAL_RE = re.compile(
    r"(?i)(?:password|passwd|secret|token|api_key|access_key|auth_token|client_secret)\s*[:=]\s*['\"]?[^\s,;'\"]+['\"]?"
)
_URI_WITH_AUTH_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/@]+:[^@\s/]+@[^\s]+")
_URI_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s]+")
_BEARER_RE = re.compile(r"(?i)bearer\s+[a-zA-Z0-9._~+/-]+=*")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?\b")
_IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}\b")
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN[A-Z\s]+KEY-----.*?-----END[A-Z\s]+KEY-----", re.DOTALL)
_FILE_PATH_RE = re.compile(r"(?:/[a-zA-Z0-9._-]+)+|(?:[a-zA-Z]:\\[a-zA-Z0-9._\-\\]+)|(?:\.[/\\][a-zA-Z0-9._\-/\\*]+)")


class ErrorSanitizer:
    """Sanitize error classes and error messages for inclusion in dead-letter headers."""

    @staticmethod
    def sanitize_class(error: Exception | str | None) -> str:
        """Extract and sanitize error class name."""
        if error is None:
            return "UnknownError"
        if isinstance(error, Exception):
            class_name = type(error).__name__
        else:
            class_name = str(error).strip().split(":")[0].strip() or "UnknownError"

        # Keep only alphanumeric and underscore chars
        cleaned = re.sub(r"[^\w.-]", "", class_name)[:MAX_ERROR_CLASS_CHARS]
        return cleaned or "UnknownError"

    @staticmethod
    def sanitize_message(error: Exception | str | None) -> str:
        """Sanitize error message to prevent leaking paths, URIs, credentials, or stack traces."""
        if error is None:
            return "An unknown error occurred"

        raw_message = str(error) if not isinstance(error, str) else error
        if not raw_message.strip():
            return "An empty error occurred"

        # 1. Strip stack traces
        text = _STACK_TRACE_RE.sub("[STACK TRACE REDACTED]", raw_message)

        # 2. Redact private keys
        text = _PRIVATE_KEY_RE.sub("[PRIVATE KEY REDACTED]", text)

        # 3. Redact URIs with credentials
        text = _URI_WITH_AUTH_RE.sub("[URI WITH CREDENTIALS REDACTED]", text)

        # 4. Redact bearer tokens
        text = _BEARER_RE.sub("[BEARER TOKEN REDACTED]", text)

        # 5. Redact JWT tokens
        text = _JWT_RE.sub("[JWT REDACTED]", text)

        # 6. Redact key-value credentials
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
    """Build a valid InputEvent placeholder and dead-letter headers for an unparseable message."""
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
            # Try to recover routing key if valid
            rk = parsed.get("routing_key")
            if isinstance(rk, str) and _ROUTING_KEY_RE.match(rk) and rk.lower() != DLQ_UNPARSEABLE_ROUTING_KEY:
                recovered_routing_key = rk

            # Try to recover operation if valid
            op = parsed.get("operation")
            if isinstance(op, str) and op.lower() in {
                InputEventOperation.CREATE.value,
                InputEventOperation.UPDATE.value,
                InputEventOperation.DELETE.value,
            }:
                recovered_operation = InputEventOperation(op.lower())

            # Try to recover file reference if valid string
            fr = parsed.get("file_reference")
            if isinstance(fr, str) and fr.strip():
                recovered_file_reference = fr.strip()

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
    """Publish dead-letter events to the configured dead-letter topic."""

    def __init__(
        self,
        *,
        producer: Any,
        schema_registry_client: Any,
        dlq_topic: str,
        schema_str: str,
        serializer: Any | None = None,
    ) -> None:
        self._producer = producer
        self._schema_registry_client = schema_registry_client
        self._dlq_topic = dlq_topic
        self._schema_str = schema_str

        if serializer is not None:
            self._serializer = serializer
        else:
            from confluent_kafka.schema_registry.json_schema import JSONSerializer

            self._serializer = JSONSerializer(schema_str, schema_registry_client)

    def publish(
        self,
        *,
        event: InputEvent,
        headers: dict[str, str],
        key: bytes | str | None = None,
    ) -> None:
        """Serialize event with registered schema and produce to dead-letter topic."""
        try:
            from confluent_kafka.serialization import MessageField, SerializationContext

            serialization_context = SerializationContext(self._dlq_topic, MessageField.VALUE)
        except ImportError:
            serialization_context = None

        payload = self._serializer(event.model_dump(mode="json"), serialization_context)

        kafka_headers = [(k, v.encode("utf-8")) for k, v in headers.items()]

        delivery_error: list[Exception] = []
        delivery_status = {"delivered": False}

        def _on_delivery(err: Any, msg: Any) -> None:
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
