# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for hardened Kafka listener lifecycle, timeouts, DLQ publishing, and rebalances."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_mock import MockerFixture

import docpipe.core.event_streaming.kafka_listener as listener_module
from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.event_streaming.connection import EventStreamingConnectionSettings
from docpipe.core.event_streaming.kafka_listener import KafkaEventListener


def _listener(
    *,
    dispatch_service: Any = None,
    max_poll_interval_ms: int = 300000,
    execution_timeout_seconds: float | None = None,
    stop_timeout_seconds: float | None = None,
    dlq_topic: str = "docpipe-input.dlq",
) -> KafkaEventListener:
    exec_timeout = (
        execution_timeout_seconds if execution_timeout_seconds is not None else 0.80 * (max_poll_interval_ms / 1000.0)
    )
    stop_timeout = stop_timeout_seconds if stop_timeout_seconds is not None else exec_timeout + 30.0
    settings = EventStreamingConnectionSettings(
        bootstrap_servers="localhost:9092",
        topic="docpipe-input",
        group_id="docpipe-consumer",
        schema_registry_url="http://localhost:8081",
        dlq_topic=dlq_topic,
        security_protocol="PLAINTEXT",
        sasl_mechanism="PLAIN",
        sasl_username="",
        sasl_password=None,
        ssl_ca_location="",
        schema_registry_basic_auth_user_info=None,
        max_poll_interval_ms=max_poll_interval_ms,
        execution_timeout_seconds=exec_timeout,
        stop_timeout_seconds=stop_timeout,
    )
    return KafkaEventListener(
        dispatch_service=dispatch_service or MagicMock(),
        connection_settings=settings,
    )


def _message(
    *,
    error: Any = None,
    value: bytes = b"event",
    topic: str = "docpipe-input",
    partition: int = 0,
    offset: int = 7,
    key: bytes = b"k1",
) -> MagicMock:
    message = MagicMock()
    message.error.return_value = error
    message.topic.return_value = topic
    message.partition.return_value = partition
    message.offset.return_value = offset
    message.value.return_value = value
    message.key.return_value = key
    return message


def _headers_dict(produce_kwargs: dict[str, Any]) -> dict[str, str]:
    return {k: v.decode("utf-8") for k, v in produce_kwargs["headers"]}


def _install_kafka_modules(
    *,
    monkeypatch: pytest.MonkeyPatch,
    consumer: MagicMock,
    deserializer: MagicMock | None = None,
    producer: MagicMock | None = None,
) -> tuple[MagicMock, MagicMock, MagicMock, MagicMock, MagicMock, object]:
    """Install lightweight module fakes for the listener's optional Kafka imports."""
    kafka_module = ModuleType("confluent_kafka")
    consumer_factory = MagicMock(return_value=consumer)
    kafka_module.__dict__["Consumer"] = consumer_factory
    fake_producer = producer or MagicMock()
    if not fake_producer.produce.side_effect:

        def _default_produce(*args: Any, **kwargs: Any) -> None:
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


def test_consume_dispatches_valid_event_and_commits_offset(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure Kafka dependencies, dispatch a valid event, flush producer, and close consumer."""
    listener = _listener()
    message = _message()
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(return_value=_event_payload())
    consumer_factory, producer_factory, registry_factory, _, context_factory, context = _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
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
    producer.flush.assert_called_with(timeout=5.0)
    consumer.close.assert_called_once_with()


def test_consume_skips_broker_error_message(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Broker consumer error records are logged and skipped without dispatch, DLQ, or commit."""
    listener = _listener()
    error_message = _message(error="Broker transport failure")
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[error_message])
    deserializer = MagicMock()
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    deserializer.assert_not_called()
    listener._dispatch_service.dispatch.assert_not_called()
    producer.produce.assert_not_called()
    consumer.commit.assert_not_called()


def test_consume_fail_fast_to_dlq_on_dispatch_error(
    *, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed dispatch is attempted once, dead-lettered with all six headers and original key, and committed."""
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = RuntimeError("operator failed password=supersecretval")
    listener = _listener(dispatch_service=dispatch_service)
    message = _message(topic="docpipe-input", partition=2, offset=19, key=b"order-key")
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

    with caplog.at_level(logging.ERROR):
        listener._consume()

    assert dispatch_service.dispatch.call_count == 1
    producer.produce.assert_called_once()
    produce_kwargs = producer.produce.call_args.kwargs
    assert produce_kwargs["topic"] == "docpipe-input.dlq"
    assert produce_kwargs["key"] == b"order-key"

    headers = _headers_dict(produce_kwargs)
    assert headers["x-source-topic"] == "docpipe-input"
    assert headers["x-source-partition"] == "2"
    assert headers["x-source-offset"] == "19"
    assert "x-failed-at" in headers
    assert headers["x-error-class"] == "RuntimeError"
    assert "supersecretval" not in headers["x-error-message"]
    assert "supersecretval" not in caplog.text

    consumer.commit.assert_called_once_with(message=message, asynchronous=False)


def test_consume_gates_commit_on_dlq_delivery_and_seeks_back_on_failure(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When DLQ publish fails, do NOT commit offset and seek back."""
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = RuntimeError("dispatch failed")
    listener = _listener(dispatch_service=dispatch_service)
    message = _message()
    consumer = MagicMock()
    producer = MagicMock()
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

    consumer.commit.assert_not_called()
    consumer.seek.assert_called_once()


def test_consume_undecodable_message_publishes_placeholder_to_dlq(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unparseable message produces a placeholder event to DLQ with original key and commits offset."""
    listener = _listener()
    message = _message(value=b"INVALID_JSON", key=b"bad-key")
    consumer = MagicMock()
    producer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[message])
    deserializer = MagicMock(side_effect=ValueError("Invalid JSON"))
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    listener._consume()

    listener._dispatch_service.dispatch.assert_not_called()
    producer.produce.assert_called_once()
    produce_kwargs = producer.produce.call_args.kwargs
    assert produce_kwargs["key"] == b"bad-key"
    headers = _headers_dict(produce_kwargs)
    assert headers["x-dlq-placeholder"] == "true"
    assert headers["x-error-class"] == "ValueError"
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)


def test_consume_handles_timeout_and_pauses_during_grace_window(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When execution times out, cancel worker, dead-letter with EventTimeout, pause, and resume partitions."""
    dispatch_service = MagicMock()

    def _slow_dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
        while cancel_signal and not cancel_signal.is_set():
            time.sleep(0.01)

    dispatch_service.dispatch.side_effect = _slow_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.05,
    )
    message = _message(key=b"slow-key", partition=1, offset=42)
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-1"]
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

    producer.produce.assert_called_once()
    produce_kwargs = producer.produce.call_args.kwargs
    assert produce_kwargs["key"] == b"slow-key"
    headers = _headers_dict(produce_kwargs)
    assert headers["x-error-class"] == "EventTimeout"
    assert headers["x-source-topic"] == "docpipe-input"
    assert headers["x-source-partition"] == "1"
    assert headers["x-source-offset"] == "42"
    assert "x-failed-at" in headers
    assert "timed out" in headers["x-error-message"]

    consumer.pause.assert_called_once_with(["part-1"])
    consumer.resume.assert_called_once_with(["part-1"])
    consumer.commit.assert_called_once_with(message=message, asynchronous=False)
    assert listener.is_failed() is False


def test_seek_back_tolerates_rebalance_exception(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seek back tolerates KafkaException when partition ownership was lost."""
    consumer = MagicMock()
    consumer.seek.side_effect = RuntimeError("partition revoked in rebalance")
    message = _message()
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer)

    KafkaEventListener._seek_back(consumer=consumer, message=message)

    consumer.seek.assert_called_once()


def test_consume_handles_kafka_setup_failure_before_consumer_creation(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Contain startup errors from Schema Registry and exit failed without a consumer to close."""
    listener = _listener()
    consumer = MagicMock()
    consumer_factory, _, registry_factory, _, _, _ = _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(),
    )
    registry_factory.side_effect = RuntimeError("Schema Registry unavailable")

    listener._consume()

    consumer_factory.assert_not_called()
    consumer.close.assert_not_called()
    assert listener.is_failed() is True


def test_consume_contains_consumer_close_failure(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep shutdown errors from escaping the consumer thread."""
    listener = _listener()
    consumer = MagicMock()

    consumer.poll.side_effect = _poll_until_stopped(listener=listener, messages=[])
    consumer.close.side_effect = RuntimeError("consumer close failed")
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer, deserializer=MagicMock())

    listener._consume()

    consumer.close.assert_called_once_with()


def test_from_environment_reports_missing_optional_dependency(
    *, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture
) -> None:
    """Explain how to enable the Kafka extra when its JSON Schema module is unavailable."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "localhost:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "docpipe-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "docpipe-consumer")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://localhost:8081")
    mocker.patch.object(listener_module.importlib, "import_module", side_effect=ImportError)

    with pytest.raises(RuntimeError, match=r"event-streaming.*dependency extra"):
        KafkaEventListener.from_environment(dispatch_service=MagicMock())


def test_consume_does_not_poll_after_stop_requested(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Close a configured consumer without polling when shutdown was requested first."""
    listener = _listener()
    listener._stop_event.set()
    consumer = MagicMock()
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer, deserializer=MagicMock())

    listener._consume()

    consumer.poll.assert_not_called()
    consumer.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_listener_start_is_idempotent_and_stop_warns_on_timeout(*, mocker: MockerFixture) -> None:
    """Avoid starting a duplicate thread and report a thread that does not stop within stop_timeout_seconds."""
    listener = _listener(max_poll_interval_ms=10000, execution_timeout_seconds=5.0, stop_timeout_seconds=12.0)
    thread = MagicMock()
    thread.is_alive.return_value = True
    thread_factory = mocker.patch.object(listener_module.threading, "Thread", return_value=thread)
    to_thread = mocker.patch.object(listener_module.asyncio, "to_thread", new_callable=AsyncMock)
    warning = mocker.patch.object(listener_module.logger, "warning")

    listener.start()
    listener.start()
    await listener.stop()

    thread_factory.assert_called_once_with(target=listener._consume, name="docpipe-kafka-listener", daemon=True)
    thread.start.assert_called_once_with()
    assert listener._stop_event.is_set()
    to_thread.assert_awaited_once_with(thread.join, 12.0)
    warning.assert_called_once_with("Kafka event listener shutdown timed out topic=%s", "docpipe-input")


@pytest.mark.asyncio
async def test_stop_without_started_thread_returns_immediately(*, mocker: MockerFixture) -> None:
    """Stopping a listener before startup requires no thread join."""
    listener = _listener()
    to_thread = mocker.patch.object(listener_module.asyncio, "to_thread", new_callable=AsyncMock)

    await listener.stop()

    to_thread.assert_not_awaited()


@pytest.mark.asyncio
async def test_listener_start_and_stop_with_configured_stop_timeout(*, mocker: MockerFixture) -> None:
    """Stop awaits thread join with connection_settings.stop_timeout_seconds without warning on clean exit."""
    listener = _listener(max_poll_interval_ms=10000, execution_timeout_seconds=5.0, stop_timeout_seconds=12.0)
    thread = MagicMock()
    thread.is_alive.return_value = False
    listener._thread = thread
    to_thread = mocker.patch.object(listener_module.asyncio, "to_thread", new_callable=AsyncMock)
    warning = mocker.patch.object(listener_module.logger, "warning")

    await listener.stop()

    assert listener._stop_event.is_set()
    to_thread.assert_awaited_once_with(thread.join, 12.0)
    warning.assert_not_called()


def test_rebalance_callbacks_and_pause_on_assign(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rebalance callbacks (_on_assign, _on_revoke, _on_lost) execute and _on_assign pauses when _paused is set."""
    listener = _listener()
    consumer = MagicMock()
    _install_kafka_modules(monkeypatch=monkeypatch, consumer=consumer)

    captured_callbacks: dict[str, Any] = {}

    def _subscribe(topics: Any, on_assign: Any = None, on_revoke: Any = None, on_lost: Any = None) -> None:
        captured_callbacks["on_assign"] = on_assign
        captured_callbacks["on_revoke"] = on_revoke
        captured_callbacks["on_lost"] = on_lost
        listener._stop_event.set()

    consumer.subscribe.side_effect = _subscribe

    listener._consume()

    assert "on_assign" in captured_callbacks
    assert "on_revoke" in captured_callbacks
    assert "on_lost" in captured_callbacks

    captured_callbacks["on_revoke"](consumer, ["part-0"])
    captured_callbacks["on_lost"](consumer, ["part-0"])

    listener._paused = False
    captured_callbacks["on_assign"](consumer, ["part-0"])
    consumer.pause.assert_not_called()

    listener._paused = True
    captured_callbacks["on_assign"](consumer, ["part-0"])
    consumer.pause.assert_called_once_with(["part-0"])


def test_commit_tolerates_partition_error_and_exceptions() -> None:
    """_commit logs warning/error on partition errors or commit exceptions without crashing."""
    consumer = MagicMock()
    message = _message()

    bad_partition = SimpleNamespace(topic="docpipe-input", partition=0, offset=7, error="CommitNotAllowedException")
    consumer.commit.return_value = [bad_partition]
    KafkaEventListener._commit(consumer=consumer, message=message, event_id="evt-1")

    consumer.commit.side_effect = RuntimeError("Group coordinator not available")
    KafkaEventListener._commit(consumer=consumer, message=message, event_id="evt-2")


def test_consume_grace_window_expiry_marks_listener_failed(
    *, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When a timed-out worker stays alive past the grace deadline, listener logs and marks _failed=True."""
    release_worker = threading.Event()
    dispatch_service = MagicMock()

    def _hung_dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
        release_worker.wait(timeout=5.0)

    dispatch_service.dispatch.side_effect = _hung_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=200,
        execution_timeout_seconds=0.05,
    )
    message1 = _message(offset=1)
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-0"]
    producer = MagicMock()

    polled_once = False

    def _poll(*, timeout: float) -> MagicMock | None:
        nonlocal polled_once
        if not polled_once:
            polled_once = True
            return message1
        time.sleep(0.02)
        return None

    consumer.poll.side_effect = _poll
    deserializer = MagicMock(return_value=_event_payload())
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=deserializer,
        producer=producer,
    )

    try:
        with caplog.at_level(logging.ERROR):
            listener._consume()
    finally:
        release_worker.set()

    assert listener.is_failed() is True
    assert listener.is_healthy() is False
    assert "Worker thread still running after grace window" in caplog.text
    assert consumer.poll.call_count >= 2
    assert dispatch_service.dispatch.call_count == 1
    consumer.resume.assert_not_called()


def test_consume_grace_window_respects_remaining_poll_budget(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Grace window does not exceed remaining poll budget when max_poll_s - exec_timeout_s < 1.0s."""
    release_worker = threading.Event()
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = lambda *, event, cancel_signal=None: release_worker.wait(timeout=5.0)

    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=150,
        execution_timeout_seconds=0.05,
    )
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-0"]
    polled_once = False

    def _poll(*, timeout: float) -> MagicMock | None:
        nonlocal polled_once
        if not polled_once:
            polled_once = True
            return _message(offset=1)
        time.sleep(0.01)
        return None

    consumer.poll.side_effect = _poll
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
    )

    start = time.monotonic()
    try:
        listener._consume()
    finally:
        release_worker.set()
    elapsed = time.monotonic() - start

    assert listener.is_failed() is True
    # Total time (0.05s exec + 0.10s grace) must stay well under the old 1.0s forced floor
    assert elapsed < 0.7


def test_consume_grace_window_seeks_back_unexpected_message(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """If a prefetched message is returned while paused during the grace window, seek back to its offset."""
    worker_release = threading.Event()
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = lambda *, event, cancel_signal=None: worker_release.wait(timeout=5.0)

    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.03,
    )
    msg1 = _message(offset=10)
    unexpected_msg = _message(offset=11)
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-0"]

    call_idx = 0

    def _poll(*, timeout: float) -> MagicMock | None:
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return msg1
        if call_idx == 2:
            worker_release.set()
            return unexpected_msg
        listener._stop_event.set()
        return None

    consumer.poll.side_effect = _poll
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
    )

    listener._consume()

    consumer.seek.assert_called_once()
    seeked_tp = consumer.seek.call_args.args[0]
    assert seeked_tp.offset == 11


def test_consume_fails_if_pause_fails_on_timeout(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When partition pause fails on timeout, listener fails and exits without polling unpaused partitions."""
    dispatch_service = MagicMock()

    def _slow_dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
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


def test_consume_fails_if_resume_fails_after_grace_window(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When partition resume fails after grace window, listener marks _failed=True and exits."""
    dispatch_service = MagicMock()

    def _slow_dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
        while cancel_signal and not cancel_signal.is_set():
            time.sleep(0.01)

    dispatch_service.dispatch.side_effect = _slow_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=1000,
        execution_timeout_seconds=0.02,
    )
    consumer = MagicMock()
    consumer.assignment.return_value = ["part-0"]
    consumer.resume.side_effect = RuntimeError("resume failed")

    polled_once = False

    def _poll(*, timeout: float) -> MagicMock | None:
        nonlocal polled_once
        if not polled_once:
            polled_once = True
            return _message(offset=5)
        time.sleep(0.01)
        return None

    consumer.poll.side_effect = _poll
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
    )

    listener._consume()

    assert listener.is_failed() is True
    assert listener.is_healthy() is False


@pytest.mark.asyncio
async def test_stop_during_active_event_drains_and_commits(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """Requesting stop() during an active event drains that event, commits it, and does not poll again."""
    dispatch_started = threading.Event()
    allow_finish = threading.Event()
    dispatch_service = MagicMock()

    def _dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
        dispatch_started.set()
        allow_finish.wait(timeout=5.0)

    dispatch_service.dispatch.side_effect = _dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=5000,
        execution_timeout_seconds=2.0,
        stop_timeout_seconds=5.0,
    )
    msg1 = _message(offset=1)
    msg2 = _message(offset=2)
    consumer = MagicMock()
    consumer.poll.side_effect = [msg1, msg2]
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
    )

    listener.start()
    assert dispatch_started.wait(timeout=2.0)

    stop_task = listener_module.asyncio.create_task(listener.stop())
    await listener_module.asyncio.sleep(0.05)
    allow_finish.set()
    await stop_task

    assert dispatch_service.dispatch.call_count == 1
    consumer.commit.assert_called_once_with(message=msg1, asynchronous=False)
    consumer.close.assert_called_once_with()


def test_stop_after_poll_before_dispatch_leaves_record_uncommitted(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When stop is requested after poll/deserialization and before dispatch, skip execution and do not commit."""
    listener = _listener()
    message = _message(offset=9)
    consumer = MagicMock()
    consumer.poll.return_value = message

    def _deserialize_and_stop(raw: Any, ctx: Any) -> dict[str, str]:
        listener._stop_event.set()
        return _event_payload()

    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(side_effect=_deserialize_and_stop),
    )

    listener._consume()

    listener._dispatch_service.dispatch.assert_not_called()
    consumer.commit.assert_not_called()
    consumer.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_stop_during_dlq_outage_exits_without_committing(*, monkeypatch: pytest.MonkeyPatch) -> None:
    """When stop() arrives while waiting after a DLQ publish outage, exit promptly without committing."""
    dlq_attempted = threading.Event()
    dispatch_service = MagicMock()
    dispatch_service.dispatch.side_effect = RuntimeError("flow failed")
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=5000,
        execution_timeout_seconds=1.0,
        stop_timeout_seconds=3.0,
    )
    message = _message(offset=20)
    consumer = MagicMock()
    consumer.poll.return_value = message
    producer = MagicMock()

    def _failing_produce(*args: Any, **kwargs: Any) -> None:
        dlq_attempted.set()
        raise RuntimeError("DLQ unavailable")

    producer.produce.side_effect = _failing_produce
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
        producer=producer,
    )

    listener.start()
    assert dlq_attempted.wait(timeout=2.0)

    await listener.stop()

    consumer.commit.assert_not_called()
    consumer.seek.assert_called_once()
    consumer.close.assert_called_once_with()


@pytest.mark.asyncio
async def test_stop_timeout_leaves_record_uncommitted_and_warns(
    *, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """When stop_timeout_seconds elapses before an event finishes, warn and leave record uncommitted."""
    dispatch_started = threading.Event()
    release_dispatch = threading.Event()
    dispatch_service = MagicMock()

    def _blocking_dispatch(*, event: Any, cancel_signal: threading.Event | None = None) -> None:
        dispatch_started.set()
        release_dispatch.wait(timeout=5.0)

    dispatch_service.dispatch.side_effect = _blocking_dispatch
    listener = _listener(
        dispatch_service=dispatch_service,
        max_poll_interval_ms=5000,
        execution_timeout_seconds=2.0,
        stop_timeout_seconds=0.08,
    )
    consumer = MagicMock()
    consumer.poll.return_value = _message(offset=33)
    _install_kafka_modules(
        monkeypatch=monkeypatch,
        consumer=consumer,
        deserializer=MagicMock(return_value=_event_payload()),
    )

    listener.start()
    assert dispatch_started.wait(timeout=2.0)

    try:
        with caplog.at_level(logging.WARNING):
            await listener.stop()
        assert "Kafka event listener shutdown timed out" in caplog.text
        consumer.commit.assert_not_called()
    finally:
        release_dispatch.set()
        if listener._thread is not None:
            listener._thread.join(timeout=2.0)
