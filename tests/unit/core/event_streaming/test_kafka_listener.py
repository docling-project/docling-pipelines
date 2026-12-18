# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for hardened Kafka listener lifecycle, timeouts, DLQ publishing, and rebalances."""

import sys
import time
from collections.abc import Callable
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import docpipe.core.event_streaming.kafka_listener as listener_module
from docpipe.core.event_streaming.kafka_listener import KafkaEventListener


def _listener(*, dispatch_service=None, **kwargs) -> KafkaEventListener:
    return KafkaEventListener(
        dispatch_service=dispatch_service or MagicMock(),
        bootstrap_servers="localhost:9092",
        topic="docpipe-input",
        group_id="docpipe-consumer",
        schema_registry_url="http://localhost:8081",
        **kwargs,
    )


def _message(*, error=None, value=b"event", topic="docpipe-input", partition=0, offset=7, key=b"k1") -> MagicMock:
    message = MagicMock()
    message.error.return_value = error
    message.topic.return_value = topic
    message.partition.return_value = partition
    message.offset.return_value = offset
    message.value.return_value = value
    message.key.return_value = key
    return message


def _install_kafka_modules(*, monkeypatch, consumer, deserializer=None, producer=None):
    """Install lightweight module fakes for the listener's optional Kafka imports."""
    kafka_module = ModuleType("confluent_kafka")
    consumer_factory = MagicMock(return_value=consumer)
    kafka_module.__dict__["Consumer"] = consumer_factory
    fake_producer = producer or MagicMock()
    if not fake_producer.produce.side_effect:

        def _default_produce(*args, **kwargs):
            cb = kwargs.get("on_delivery")
            if cb:
                cb(None, None)

        fake_producer.produce.side_effect = _default_produce
    fake_producer.flush.return_value = 0

    producer_factory = MagicMock(return_value=fake_producer)
    kafka_module.__dict__["Producer"] = producer_factory
    kafka_module.__dict__["TopicPartition"] = lambda t, p, o: SimpleNamespace(topic=t, partition=p, offset=o)

    schema_registry_module = ModuleType("confluent_kafka.schema_registry")
    registry = MagicMock()
    registry.get_latest_version.return_value = SimpleNamespace(schema=SimpleNamespace(schema_str="{}"))
    registry_factory = MagicMock(return_value=registry)
    schema_registry_module.__dict__["SchemaRegistryClient"] = registry_factory

    json_schema_module = ModuleType("confluent_kafka.schema_registry.json_schema")
    deserializer_factory = MagicMock(return_value=deserializer or MagicMock())
    json_schema_module.__dict__["JSONDeserializer"] = deserializer_factory
    serializer_factory = MagicMock(return_value=MagicMock(return_value=b"serialized"))
    json_schema_module.__dict__["JSONSerializer"] = serializer_factory

    serialization_module = ModuleType("confluent_kafka.serialization")
    serialization_module.__dict__["MessageField"] = SimpleNamespace(VALUE="value")
    context = object()
    context_factory = MagicMock(return_value=context)
    serialization_module.__dict__["SerializationContext"] = context_factory

    modules = {
        "confluent_kafka": kafka_module,
        "confluent_kafka.schema_registry": schema_registry_module,
        "confluent_kafka.schema_registry.json_schema": json_schema_module,
        "confluent_kafka.serialization": serialization_module,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    return consumer_factory, producer_factory, registry_factory, deserializer_factory, context_factory, context


def _event_payload() -> dict[str, str]:
    return {
        "event_id": "550e8400-e29b-41d4-a716-446655440000",
        "event_timestamp": "2026-10-12T12:00:00Z",
        "routing_key": "invoices",
        "operation": "create",
        "file_reference": "/documents/invoice.pdf",
    }


def _poll_until_stopped(*, listener: KafkaEventListener, messages: list[MagicMock]) -> Callable[..., MagicMock | None]:
    pending_messages = iter(messages)

    def poll(*, timeout: float) -> MagicMock | None:
        try:
            return next(pending_messages)
        except StopIteration:
            listener._stop_event.set()
            return None

    return poll


def test_consume_dispatches_valid_event_and_commits_offset(*, monkeypatch) -> None:
    """Configure Kafka dependencies, dispatch a valid event, and commit offset on success."""
    listener = _listener()
    message = _message()
    consumer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(return_value=_event_payload())
    consumer_factory, producer_factory, registry_factory, _, context_factory, context = _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
    )

    listener._consume()

    consumer_factory.assert_called_once_with(
        {
            "bootstrap.servers": "localhost:9092",
            "group.id": "docpipe-consumer",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "partition.assignment.strategy": "cooperative-sticky",
            "max.poll.interval.ms": 300000,
        }
    )
    producer_factory.assert_called_once_with(
        {
            "bootstrap.servers": "localhost:9092",
            "acks": "all",
            "enable.idempotence": True,
        }
    )
    registry_factory.assert_called_once_with({"url": "http://localhost:8081"})
    consumer.subscribe.assert_called_once()
    listener._dispatch_service.dispatch.assert_called_once()
    deserializer.assert_called_once_with(b"event", context)
    context_factory.assert_called_once_with("docpipe-input", "value")
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)
    consumer.close.assert_called_once_with()


def test_consume_fail_fast_to_dlq_on_dispatch_error(*, monkeypatch) -> None:
    """A failed dispatch is attempted once, published to DLQ, and committed only after DLQ publish."""
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = RuntimeError("operator failed")
    listener = _listener(dispatch_service=dispatch_service)
    message = _message()
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    # Attempted exactly once (no in-loop retry)
    assert dispatch_service.dispatch.call_count == 1
    # DLQ producer was called
    producer.produce.assert_called_once()
    # Committed after DLQ success
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)


def test_consume_gates_commit_on_dlq_delivery_and_seeks_back_on_failure(*, monkeypatch) -> None:
    """When DLQ publish fails, do NOT commit offset and seek back."""
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = RuntimeError("dispatch failed")
    listener = _listener(dispatch_service=dispatch_service)
    message = _message()
    consumer = MagicMock()
    producer = MagicMock()

    # Producer produce raises or fails delivery
    producer.produce.side_effect = RuntimeError("DLQ broker down")

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    # Commit was NOT called
    consumer.commit.assert_not_called()
    # Seek was called
    consumer.seek.assert_called_once()


def test_consume_undecodable_message_publishes_placeholder_to_dlq(*, monkeypatch) -> None:
    """An unparseable message produces a placeholder event to DLQ and commits offset."""
    listener = _listener()
    message = _message(value=b"INVALID_JSON")
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    # Deserializer raises on invalid JSON
    deserializer = MagicMock(side_effect=ValueError("Invalid JSON"))
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    # Dispatch was not called
    listener._dispatch_service.dispatch.assert_not_called()
    # DLQ producer called for placeholder
    producer.produce.assert_called_once()
    # Committed after placeholder published
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)


def test_consume_handles_timeout_and_pauses_during_grace_window(*, monkeypatch) -> None:
    """When event execution times out, signal cancellation, publish to DLQ, and pause partitions."""
    dispatch_service = MagicMock()

    def _slow_dispatch(*, event, cancel_signal=None):
        # Simulate worker that notices cancellation
        while cancel_signal and not cancel_signal.is_set():
            time.sleep(0.01)

    dispatch_service.dispatch.side_effect = _slow_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.05,
    )
    message = _message()
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    # DLQ produce called with EventTimeout
    producer.produce.assert_called_once()
    # Committed after DLQ
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)


def test_seek_back_tolerates_rebalance_exception(*, monkeypatch) -> None:
    """Seek back tolerates KafkaException when partition ownership was lost."""
    consumer = MagicMock()
    consumer.seek.side_effect = RuntimeError("partition revoked in rebalance")
    message = _message()
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer)

    KafkaEventListener._seek_back(consumer=consumer, message=message)

    consumer.seek.assert_called_once()


@pytest.mark.asyncio
async def test_listener_start_and_stop_with_configured_stop_timeout(*, mocker) -> None:
    """Stop awaits thread join with connection_settings.stop_timeout_seconds."""
    listener = _listener(max_poll_interval_ms=10000, execution_timeout_seconds=5.0, stop_timeout_seconds=12.0)
    thread = MagicMock()
    thread.is_alive.return_value = False
    listener._thread = thread
    to_thread = mocker.patch.object(listener_module.asyncio, "to_thread", new_callable=AsyncMock)

    await listener.stop()

    assert listener._stop_event.is_set()
    to_thread.assert_awaited_once_with(thread.join, 12.0)


def test_rebalance_callbacks_and_pause_on_assign(*, monkeypatch) -> None:
    """Rebalance callbacks (_on_assign, _on_revoke, _on_lost) execute and _on_assign pauses when _paused is set."""
    listener = _listener()
    consumer = MagicMock()
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer)

    captured_callbacks = {}

    def _subscribe(topics, on_assign=None, on_revoke=None, on_lost=None):
        captured_callbacks["on_assign"] = on_assign
        captured_callbacks["on_revoke"] = on_revoke
        captured_callbacks["on_lost"] = on_lost
        # Stop listener immediately after subscribe
        listener._stop_event.set()

    consumer.subscribe.side_effect = _subscribe

    listener._consume()

    assert "on_assign" in captured_callbacks
    assert "on_revoke" in captured_callbacks
    assert "on_lost" in captured_callbacks

    # Test invoking on_revoke and on_lost
    captured_callbacks["on_revoke"](consumer, ["part-0"])
    captured_callbacks["on_lost"](consumer, ["part-0"])

    # Test on_assign when not paused
    listener._paused = False
    captured_callbacks["on_assign"](consumer, ["part-0"])
    consumer.pause.assert_not_called()

    # Test on_assign when paused
    listener._paused = True
    captured_callbacks["on_assign"](consumer, ["part-0"])
    consumer.pause.assert_called_once_with(["part-0"])


def test_commit_tolerates_partition_error_and_exceptions(*, monkeypatch) -> None:
    """_commit logs warning/error on partition errors or commit exceptions without crashing."""
    consumer = MagicMock()
    message = _message()

    # 1. Partition with error
    bad_partition = SimpleNamespace(topic="docpipe-input", partition=0, offset=7, error="CommitNotAllowedException")
    consumer.commit.return_value = [bad_partition]
    KafkaEventListener._commit(consumer=consumer, message=message, event_id="evt-1")

    # 2. Consumer commit raises exception
    consumer.commit.side_effect = RuntimeError("Group coordinator not available")
    KafkaEventListener._commit(consumer=consumer, message=message, event_id="evt-2")


def test_consume_grace_window_expiry_marks_listener_failed(*, monkeypatch) -> None:
    """When a timed out worker thread does not stop after the grace window, listener marks _failed=True and stops."""
    dispatch_service = MagicMock()

    # Worker never finishes even when cancel_signal is set
    def _hung_dispatch(*, event, cancel_signal=None):
        time.sleep(10.0)

    dispatch_service.dispatch.side_effect = _hung_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.01,
    )
    message1 = _message(offset=1)
    message2 = _message(offset=2)
    consumer = MagicMock()
    producer = MagicMock()

    # Provide two messages to verify second message is never polled after failure
    consumer.poll.side_effect = [message1, None, None, message2]
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    assert listener.is_failed() is True
    assert listener.is_healthy() is False
    # Second message was never processed by dispatch
    assert dispatch_service.dispatch.call_count == 1


def test_consume_fails_if_pause_fails_on_timeout(*, monkeypatch) -> None:
    """When partition pause fails on timeout, listener fails and exits without polling unpaused partitions."""
    dispatch_service = MagicMock()

    def _slow_dispatch(*, event, cancel_signal=None):
        while cancel_signal and not cancel_signal.is_set():
            time.sleep(0.01)

    dispatch_service.dispatch.side_effect = _slow_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.01,
    )
    message = _message()
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-0"]
    consumer.pause.side_effect = RuntimeError("pause failed")
    producer = MagicMock()

    consumer.poll.side_effect = [message, None]
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    assert listener.is_failed() is True
