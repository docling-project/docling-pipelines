# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for error sanitizer, placeholder event builder, and dead-letter publisher."""

import base64
import json
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from docpipe.core.event_streaming.dead_letter import (
    MAX_PLACEHOLDER_FILE_REFERENCE_CHARS,
    MAX_PLACEHOLDER_ROUTING_KEY_CHARS,
    DeadLetterPublisher,
    ErrorSanitizer,
    build_placeholder_event,
)
from docpipe.core.event_streaming.models import (
    DLQ_UNPARSEABLE_ROUTING_KEY,
    InputEvent,
    InputEventOperation,
)
from docpipe.integrations.secrets.registry import register_secret


def test_error_sanitizer_preserves_uuid_and_redacts_sensitive_info() -> None:
    """ErrorSanitizer redacts paths, URIs, credentials, and stack traces while preserving UUIDs."""
    uuid_str = "550e8400-e29b-41d4-a716-446655440000"
    raw_error = (
        f"Flow failed for event_id={uuid_str} at /opt/app/src/docpipe/operator.py line 42: "
        "Connecting to postgres://user:secretpass@db.internal:5432/docpipe failed. "  # pragma: allowlist secret
        "password=mysecretpassword and token=eyJh.b.c were rejected with Bearer mytoken123. "
        "Email support@example.com or host 192.168.1.100."
    )

    sanitized = ErrorSanitizer.sanitize_message(raw_error)

    assert uuid_str in sanitized
    assert "secretpass" not in sanitized
    assert "mysecretpassword" not in sanitized
    assert "mytoken123" not in sanitized
    assert "/opt/app/src/docpipe/operator.py" not in sanitized
    assert "postgres://user:secretpass" not in sanitized
    assert "support@example.com" not in sanitized
    assert "192.168.1.100" not in sanitized
    assert len(sanitized.encode("utf-8")) <= 512


def test_error_sanitizer_redacts_json_credentials_quoted_spaces_basic_auth_and_registry() -> None:
    """ErrorSanitizer redacts JSON creds, quoted values with spaces, Basic auth, and registered secrets."""
    registered_secret = "VaultTopSecretValue987!"  # pragma: allowlist secret
    register_secret(run_id=None, value=registered_secret)
    b64_registered = base64.b64encode(registered_secret.encode("utf-8")).decode("ascii")

    raw_error = (
        'Payload {"password": "json_secret_val", "api_key": "k_999"} failed; '  # pragma: allowlist secret
        'password="my secret with spaces"; '  # pragma: allowlist secret
        "Authorization: Basic dXNlcjpwYXNzMTIz; "
        f"leaked {registered_secret} and {b64_registered}"
    )

    sanitized = ErrorSanitizer.sanitize_message(raw_error)

    assert "json_secret_val" not in sanitized
    assert "k_999" not in sanitized
    assert "my secret with spaces" not in sanitized
    assert "with spaces" not in sanitized
    assert "dXNlcjpwYXNzMTIz" not in sanitized
    assert registered_secret not in sanitized
    assert b64_registered not in sanitized


def test_error_sanitizer_preserves_mime_types_dates_and_redacts_compressed_ipv6() -> None:
    """ErrorSanitizer does not mangle application/json or dates, and redacts compressed IPv6 addresses."""
    raw_error = (
        "Rejected application/json on 2026/12/21 at 12:00:00 from 2001:db8::1, ::1, "
        "and fe80::1ff:fe23:4567:890a in std::vector"
    )

    sanitized = ErrorSanitizer.sanitize_message(raw_error)

    assert "application/json" in sanitized
    assert "2026/12/21" in sanitized
    assert "12:00:00" in sanitized
    assert "std::vector" in sanitized
    assert "2001:db8::1" not in sanitized
    assert "::1" not in sanitized
    assert "fe80::1ff:fe23:4567:890a" not in sanitized


def test_error_sanitizer_caps_at_512_bytes() -> None:
    """ErrorSanitizer caps long messages at 512 bytes with an ellipsis."""
    long_msg = "A" * 1000
    sanitized = ErrorSanitizer.sanitize_message(long_msg)

    assert len(sanitized.encode("utf-8")) <= 512
    assert sanitized.endswith("...")


def test_build_placeholder_event_non_json_bytes() -> None:
    """Build placeholder for non-JSON bytes with reserved routing key and failure coordinates."""
    raw_bytes = b"NOT_A_VALID_JSON_STRING"
    event, headers = build_placeholder_event(
        raw_bytes=raw_bytes,
        source_topic="in-topic",
        source_partition=1,
        source_offset=42,
        error="JSONDecodeError: Expecting value: line 1 column 1",
    )

    assert isinstance(event.event_id, UUID)
    assert event.routing_key == DLQ_UNPARSEABLE_ROUTING_KEY
    assert event.operation == InputEventOperation.CREATE
    assert event.file_reference == "unknown"

    assert headers["x-source-topic"] == "in-topic"
    assert headers["x-source-partition"] == "1"
    assert headers["x-source-offset"] == "42"
    assert headers["x-dlq-placeholder"] == "true"
    assert "x-original-routing-key" not in headers
    assert "x-error-class" in headers
    assert "x-error-message" in headers
    # Ensure no raw-byte headers are present
    assert "x-raw-value" not in headers


def test_build_placeholder_event_recovers_valid_fields_when_schema_fails() -> None:
    """Recover routing_key, operation, and file_reference from JSON that fails schema validation."""
    json_bytes = (
        b'{"routing_key": "invoices.tax", "operation": "update", "file_reference": "doc.pdf", "extra": "forbidden"}'
    )
    event, headers = build_placeholder_event(
        raw_bytes=json_bytes,
        source_topic="in-topic",
        source_partition=0,
        source_offset=100,
        error="ValidationError: Extra inputs are not permitted",
    )

    assert event.routing_key == DLQ_UNPARSEABLE_ROUTING_KEY
    assert event.operation == InputEventOperation.UPDATE
    assert event.file_reference == "doc.pdf"

    assert headers["x-original-routing-key"] == "invoices.tax"
    assert headers["x-dlq-placeholder"] == "true"


def test_build_placeholder_event_oversized_payload_is_bounded_without_raw_bytes() -> None:
    """Oversized malformed JSON with huge file_reference and routing_key yields a compact, valid placeholder."""
    oversized_payload = json.dumps(
        {
            "routing_key": "dept." + ("a" * 1024),
            "operation": "create",
            "file_reference": "s3://bucket/" + ("x" * (2 * 1024 * 1024)),
            "unexpected": "y" * (512 * 1024),
        }
    ).encode("utf-8")

    event, headers = build_placeholder_event(
        raw_bytes=oversized_payload,
        source_topic="in-topic",
        source_partition=3,
        source_offset=999,
        error="ValidationError: Extra inputs are not permitted",
    )

    assert event.routing_key == DLQ_UNPARSEABLE_ROUTING_KEY
    assert len(event.file_reference) <= MAX_PLACEHOLDER_FILE_REFERENCE_CHARS
    assert len(headers["x-original-routing-key"]) <= MAX_PLACEHOLDER_ROUTING_KEY_CHARS
    assert headers["x-source-topic"] == "in-topic"
    assert headers["x-source-partition"] == "3"
    assert headers["x-source-offset"] == "999"
    assert headers["x-dlq-placeholder"] == "true"
    assert "x-raw-value" not in headers
    assert len(json.dumps(event.model_dump(mode="json")).encode("utf-8")) < 2048


def test_dead_letter_publisher_serializes_and_produces_record() -> None:
    """DeadLetterPublisher produces serialized event and headers to the DLQ topic."""
    mock_producer = MagicMock()
    mock_registry = MagicMock()
    schema_str = '{"type": "object"}'
    serializer_mock = MagicMock(return_value=b'{"serialized": "event"}')
    ctx_sentinel = object()
    context_factory = MagicMock(return_value=ctx_sentinel)

    publisher = DeadLetterPublisher(
        producer=mock_producer,
        schema_registry_client=mock_registry,
        dlq_topic="events.dlq",
        schema_str=schema_str,
        serializer=serializer_mock,
        serialization_context_factory=context_factory,
    )

    event = InputEvent(
        event_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        event_timestamp=datetime.now(UTC),
        routing_key="invoices",
        operation=InputEventOperation.CREATE,
        file_reference="doc.pdf",
    )
    headers = {"x-source-topic": "events", "x-error-class": "RuntimeError"}

    # Mock produce to trigger on_delivery with success (err=None) and flush returns 0
    def _fake_produce(*, topic, key, value, headers, on_delivery):
        on_delivery(None, MagicMock())

    mock_producer.produce.side_effect = _fake_produce
    mock_producer.flush.return_value = 0

    publisher.publish(event=event, headers=headers, key=b"event-key")

    context_factory.assert_called_once_with("events.dlq")
    serializer_mock.assert_called_once_with(event.model_dump(mode="json"), ctx_sentinel)
    mock_producer.produce.assert_called_once()
    call_kwargs = mock_producer.produce.call_args.kwargs
    assert call_kwargs["topic"] == "events.dlq"
    assert call_kwargs["key"] == b"event-key"
    assert call_kwargs["value"] == b'{"serialized": "event"}'
    assert ("x-source-topic", b"events") in call_kwargs["headers"]
    assert ("x-error-class", b"RuntimeError") in call_kwargs["headers"]
    mock_producer.flush.assert_called_once_with(timeout=10.0)


def test_dead_letter_publisher_raises_on_flush_timeout_remaining() -> None:
    """DeadLetterPublisher raises RuntimeError when flush() times out with messages remaining."""
    mock_producer = MagicMock()
    mock_producer.flush.return_value = 1  # 1 message remaining in queue
    publisher = DeadLetterPublisher(
        producer=mock_producer,
        schema_registry_client=MagicMock(),
        dlq_topic="events.dlq",
        schema_str='{"type": "object"}',
        serializer=MagicMock(return_value=b"{}"),
    )
    event = InputEvent(
        event_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        event_timestamp=datetime.now(UTC),
        routing_key="invoices",
        operation=InputEventOperation.CREATE,
        file_reference="doc.pdf",
    )

    with pytest.raises(RuntimeError, match=r"Failed to deliver dead-letter record within flush timeout"):
        publisher.publish(event=event, headers={})


def test_dead_letter_publisher_raises_on_delivery_callback_error() -> None:
    """DeadLetterPublisher raises the delivery error when on_delivery receives an error."""
    mock_producer = MagicMock()

    def _fake_produce(*, topic, key, value, headers, on_delivery):
        on_delivery("Broker connection refused", None)

    mock_producer.produce.side_effect = _fake_produce
    mock_producer.flush.return_value = 0

    publisher = DeadLetterPublisher(
        producer=mock_producer,
        schema_registry_client=MagicMock(),
        dlq_topic="events.dlq",
        schema_str='{"type": "object"}',
        serializer=MagicMock(return_value=b"{}"),
    )
    event = InputEvent(
        event_id=UUID("550e8400-e29b-41d4-a716-446655440000"),
        event_timestamp=datetime.now(UTC),
        routing_key="invoices",
        operation=InputEventOperation.CREATE,
        file_reference="doc.pdf",
    )

    with pytest.raises(RuntimeError, match=r"Kafka dead-letter delivery failed: Broker connection refused"):
        publisher.publish(event=event, headers={})


def test_build_placeholder_event_recovers_from_schema_registry_5byte_wire_format() -> None:
    """Recover routing_key, operation, and file_reference from Confluent 5-byte wire-formatted payload."""
    json_part = (
        b'{"routing_key": "orders.v1", "operation": "delete", "file_reference": "order123.xml", "invalid_field": 123}'
    )
    # Confluent wire format: magic byte 0 + 4-byte schema ID (e.g. schema ID 42)
    wire_bytes = b"\x00\x00\x00\x00\x2a" + json_part

    event, headers = build_placeholder_event(
        raw_bytes=wire_bytes,
        source_topic="in-topic",
        source_partition=2,
        source_offset=500,
        error="SchemaValidationError: Schema validation failed",
    )

    assert event.routing_key == DLQ_UNPARSEABLE_ROUTING_KEY
    assert event.operation == InputEventOperation.DELETE
    assert event.file_reference == "order123.xml"
    assert headers["x-original-routing-key"] == "orders.v1"
    assert headers["x-dlq-placeholder"] == "true"


def test_error_sanitizer_redacts_private_keys_and_stack_traces() -> None:
    """ErrorSanitizer strips private keys and stack traces."""
    msg_with_key = "Error loading cert: -----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0...\n-----END RSA PRIVATE KEY-----"  # pragma: allowlist secret
    sanitized_key = ErrorSanitizer.sanitize_message(msg_with_key)
    assert "[PRIVATE KEY REDACTED]" in sanitized_key
    assert "MIIEowIBAAKCAQEA0" not in sanitized_key

    msg_with_trace = (
        'Crash occurred:\nTraceback (most recent call last):\n  File "/app/run.py", line 10, in <module>\n    1/0'
    )
    sanitized_trace = ErrorSanitizer.sanitize_message(msg_with_trace)
    assert "[STACK TRACE REDACTED]" in sanitized_trace
    assert "Traceback (most recent call last)" not in sanitized_trace
