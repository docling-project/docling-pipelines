# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Kafka listener for file event dispatch."""

from __future__ import annotations

import asyncio
import importlib
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from docpipe.core.event_streaming.connection import EventStreamingConnectionSettings
from docpipe.core.event_streaming.dead_letter import (
    DeadLetterPublisher,
    ErrorSanitizer,
    build_placeholder_event,
)
from docpipe.core.event_streaming.dispatch_service import EventDispatchService
from docpipe.core.event_streaming.models import InputEvent
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class _KafkaMessage(Protocol):
    """Minimal Kafka message interface consumed by ``KafkaEventListener``."""

    def error(self) -> object | None: ...
    def topic(self) -> str | None: ...
    def partition(self) -> int | None: ...
    def offset(self) -> int | None: ...
    def value(self) -> bytes | None: ...
    def key(self) -> bytes | str | None: ...


class _CommittedPartition(Protocol):
    """Partition commit status returned by ``Consumer.commit``."""

    topic: str
    partition: int
    offset: int
    error: Any


class _KafkaConsumer(Protocol):
    """Minimal Kafka consumer interface used by ``KafkaEventListener``."""

    def subscribe(
        self,
        topics: list[str],
        on_assign: Callable[[Any, list[Any]], None] | None = None,
        on_revoke: Callable[[Any, list[Any]], None] | None = None,
        on_lost: Callable[[Any, list[Any]], None] | None = None,
    ) -> None: ...

    def poll(self, timeout: float = ...) -> _KafkaMessage | None: ...
    def assignment(self) -> list[Any]: ...
    def pause(self, partitions: list[Any]) -> None: ...
    def resume(self, partitions: list[Any]) -> None: ...
    def seek(self, partition: Any) -> None: ...
    def commit(self, *, message: Any, asynchronous: Literal[False]) -> Sequence[_CommittedPartition] | None: ...
    def close(self) -> None: ...


class KafkaEventListener:
    """Consume, validate, dispatch, dead-letter, and acknowledge file events."""

    def __init__(
        self,
        *,
        dispatch_service: EventDispatchService,
        connection_settings: EventStreamingConnectionSettings,
    ) -> None:
        """Initialize the Kafka event listener.

        Args:
            dispatch_service: Service that resolves mappings and executes flows in process.
            connection_settings: Validated Kafka, Schema Registry, and timeout configuration.
        """
        self._dispatch_service = dispatch_service
        self._connection_settings = connection_settings
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._failed = False
        self._paused = False

    @classmethod
    def from_environment(
        cls,
        *,
        dispatch_service: EventDispatchService,
    ) -> KafkaEventListener:
        """Build the listener from environment settings and verify optional Kafka dependencies.

        Args:
            dispatch_service: Service that resolves mappings and executes flows in process.

        Returns:
            A configured ``KafkaEventListener`` instance ready to start.

        Raises:
            ValueError: If required Kafka or timeout environment settings are invalid.
            RuntimeError: If the optional ``event-streaming`` dependency extra is not installed.
        """
        connection_settings = EventStreamingConnectionSettings.from_environment()

        try:
            importlib.import_module("confluent_kafka.schema_registry.json_schema")
        except ImportError as exc:
            raise RuntimeError("Kafka event streaming requires the 'event-streaming' dependency extra") from exc

        return cls(dispatch_service=dispatch_service, connection_settings=connection_settings)

    def is_alive(self) -> bool:
        """Return whether the consumer thread is running."""
        return self._thread is not None and self._thread.is_alive()

    def is_failed(self) -> bool:
        """Return whether the listener reached a fatal failure state."""
        return self._failed

    def is_healthy(self) -> bool:
        """Return whether the listener is running and healthy."""
        return self.is_alive() and not self.is_failed()

    def start(self) -> None:
        """Start the consumer thread without blocking API startup."""
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._failed = False
        self._paused = False
        self._thread = threading.Thread(target=self._consume, name="docpipe-kafka-listener", daemon=True)
        self._thread.start()

    def stop_sync(self) -> None:
        """Request cooperative shutdown and join synchronously up to ``stop_timeout_seconds``."""
        if self._thread is None:
            return

        self._stop_event.set()
        self._thread.join(self._connection_settings.stop_timeout_seconds)
        if self._thread.is_alive():
            logger.warning(
                "Kafka event listener shutdown timed out topic=%s",
                self._connection_settings.topic,
            )

    async def stop(self) -> None:
        """Request cooperative shutdown and join without blocking the event loop."""
        if self._thread is None:
            return

        self._stop_event.set()
        await asyncio.to_thread(self._thread.join, self._connection_settings.stop_timeout_seconds)
        if self._thread.is_alive():
            logger.warning(
                "Kafka event listener shutdown timed out topic=%s",
                self._connection_settings.topic,
            )

    def _consume(self) -> None:
        """Run the single-consumer poll loop, dead-lettering failures and closing resources on exit."""
        consumer: _KafkaConsumer | None = None
        producer: Any = None
        try:
            from confluent_kafka import Consumer, Producer
            from confluent_kafka.schema_registry import SchemaRegistryClient
            from confluent_kafka.schema_registry.json_schema import JSONDeserializer
            from confluent_kafka.serialization import MessageField, SerializationContext

            registry = SchemaRegistryClient(self._connection_settings.get_schema_registry_config())
            registered_schema = registry.get_latest_version(f"{self._connection_settings.topic}-value")
            schema_str = registered_schema.schema.schema_str
            deserializer = JSONDeserializer(schema_str, schema_registry_client=registry)
            serialization_context = SerializationContext(self._connection_settings.topic, MessageField.VALUE)

            producer = Producer(self._connection_settings.get_producer_config())
            dlq_publisher = DeadLetterPublisher(
                producer=producer,
                schema_registry_client=registry,
                dlq_topic=self._connection_settings.dlq_topic,
                schema_str=schema_str,
            )

            consumer = Consumer(self._connection_settings.get_consumer_config())

            def _on_assign(c: Any, partitions: list[Any]) -> None:
                logger.info("Kafka partitions assigned topic=%s: %s", self._connection_settings.topic, partitions)
                if self._paused and partitions:
                    c.pause(partitions)

            def _on_revoke(c: Any, partitions: list[Any]) -> None:
                logger.info("Kafka partitions revoked topic=%s: %s", self._connection_settings.topic, partitions)

            def _on_lost(c: Any, partitions: list[Any]) -> None:
                logger.warning("Kafka partitions lost topic=%s: %s", self._connection_settings.topic, partitions)

            consumer.subscribe(
                [self._connection_settings.topic],
                on_assign=_on_assign,
                on_revoke=_on_revoke,
                on_lost=_on_lost,
            )
            logger.info(
                "Kafka event listener subscribed topic=%s group_id=%s dlq_topic=%s",
                self._connection_settings.topic,
                self._connection_settings.group_id,
                self._connection_settings.dlq_topic,
            )

            while not self._stop_event.is_set():
                message = consumer.poll(timeout=1.0)
                if self._stop_event.is_set():
                    break
                if message is None:
                    continue
                error = message.error()
                if error is not None:
                    logger.error(
                        "Kafka consumer error topic=%s: %s",
                        self._connection_settings.topic,
                        ErrorSanitizer.sanitize_message(str(error)),
                    )
                    continue

                try:
                    payload = deserializer(message.value(), serialization_context)
                    event = InputEvent.model_validate(payload)
                except Exception as exc:
                    self._handle_invalid_message(
                        consumer=consumer,
                        dlq_publisher=dlq_publisher,
                        message=message,
                        error=exc,
                    )
                    continue

                if self._stop_event.is_set():
                    break

                should_continue = self._dispatch_with_timeout(
                    consumer=consumer,
                    dlq_publisher=dlq_publisher,
                    message=message,
                    event=event,
                )
                if not should_continue:
                    break

        except Exception as exc:
            logger.error(
                "Kafka event listener failed topic=%s error_class=%s: %s",
                self._connection_settings.topic,
                ErrorSanitizer.sanitize_class(exc),
                ErrorSanitizer.sanitize_message(exc),
            )
            self._failed = True
        finally:
            if producer is not None:
                try:
                    producer.flush(timeout=5.0)
                except Exception as flush_exc:
                    logger.warning(
                        "Kafka dead-letter producer flush failed on shutdown topic=%s: %s",
                        self._connection_settings.topic,
                        ErrorSanitizer.sanitize_message(flush_exc),
                    )
            if consumer is not None:
                try:
                    consumer.close()
                except Exception as close_exc:
                    logger.error(
                        "Kafka consumer close failed topic=%s: %s",
                        self._connection_settings.topic,
                        ErrorSanitizer.sanitize_message(close_exc),
                    )
            logger.info("Kafka event listener exited topic=%s", self._connection_settings.topic)

    def _handle_invalid_message(
        self,
        *,
        consumer: _KafkaConsumer,
        dlq_publisher: DeadLetterPublisher,
        message: _KafkaMessage,
        error: Exception,
    ) -> None:
        """Publish a placeholder dead-letter record for an undecodable or schema-invalid message."""
        logger.warning(
            "Kafka event deserialization/validation failed topic=%s partition=%s offset=%s error_class=%s: %s",
            message.topic(),
            message.partition(),
            message.offset(),
            ErrorSanitizer.sanitize_class(error),
            ErrorSanitizer.sanitize_message(error),
        )
        source_topic = message.topic() or self._connection_settings.topic
        source_partition = message.partition() if message.partition() is not None else -1
        source_offset = message.offset() if message.offset() is not None else -1
        placeholder_event, headers = build_placeholder_event(
            raw_bytes=message.value(),
            source_topic=source_topic,
            source_partition=source_partition,
            source_offset=source_offset,
            error=error,
        )
        try:
            dlq_publisher.publish(event=placeholder_event, headers=headers, key=message.key())
            self._commit(consumer=consumer, message=message, event_id=str(placeholder_event.event_id))
        except Exception as pub_exc:
            logger.error(
                "Dead-letter publication failed for invalid message topic=%s partition=%s offset=%s: %s",
                message.topic(),
                message.partition(),
                message.offset(),
                ErrorSanitizer.sanitize_message(pub_exc),
            )
            self._seek_back(consumer=consumer, message=message)
            self._stop_event.wait(timeout=1.0)

    def _dispatch_with_timeout(
        self,
        *,
        consumer: _KafkaConsumer,
        dlq_publisher: DeadLetterPublisher,
        message: _KafkaMessage,
        event: InputEvent,
    ) -> bool:
        """Run dispatch on a single dedicated worker thread, handling errors and timeouts.

        Returns:
            ``True`` if the consumer loop should continue, or ``False`` if the listener
            entered a fatal failed state and must exit.
        """
        cancel_signal = threading.Event()
        worker_error: list[Exception] = []

        def _dispatch_worker(
            *,
            bound_event: InputEvent = event,
            bound_signal: threading.Event = cancel_signal,
            bound_errors: list[Exception] = worker_error,
        ) -> None:
            try:
                self._dispatch_service.dispatch(event=bound_event, cancel_signal=bound_signal)
            except Exception as worker_exc:
                bound_errors.append(worker_exc)

        worker = threading.Thread(
            target=_dispatch_worker,
            name=f"event-worker-{event.event_id}",
            daemon=True,
        )
        worker.start()
        worker.join(timeout=self._connection_settings.execution_timeout_seconds)

        if not worker.is_alive():
            if worker_error:
                dispatch_exc = worker_error[0]
                logger.error(
                    "Kafka event dispatch failed event_id=%s topic=%s partition=%s offset=%s error_class=%s: %s",
                    event.event_id,
                    message.topic(),
                    message.partition(),
                    message.offset(),
                    ErrorSanitizer.sanitize_class(dispatch_exc),
                    ErrorSanitizer.sanitize_message(dispatch_exc),
                )
                self._publish_to_dlq_and_commit(
                    consumer=consumer,
                    dlq_publisher=dlq_publisher,
                    message=message,
                    event=event,
                    error_class=ErrorSanitizer.sanitize_class(dispatch_exc),
                    error_message=ErrorSanitizer.sanitize_message(dispatch_exc),
                    wait_on_failure=True,
                )
            else:
                logger.info(
                    "Kafka event dispatched event_id=%s topic=%s partition=%s offset=%s",
                    event.event_id,
                    message.topic(),
                    message.partition(),
                    message.offset(),
                )
                self._commit(consumer=consumer, message=message, event_id=str(event.event_id))
            return True

        # Execution timed out
        logger.error(
            "Kafka event execution timed out event_id=%s timeout=%ss topic=%s partition=%s offset=%s",
            event.event_id,
            self._connection_settings.execution_timeout_seconds,
            message.topic(),
            message.partition(),
            message.offset(),
        )
        cancel_signal.set()
        timeout_msg = f"Event execution timed out after {self._connection_settings.execution_timeout_seconds}s"
        self._publish_to_dlq_and_commit(
            consumer=consumer,
            dlq_publisher=dlq_publisher,
            message=message,
            event=event,
            error_class="EventTimeout",
            error_message=ErrorSanitizer.sanitize_message(timeout_msg),
            wait_on_failure=False,
        )
        return self._wait_grace_window(consumer=consumer, worker=worker, event_id=str(event.event_id))

    def _publish_to_dlq_and_commit(
        self,
        *,
        consumer: _KafkaConsumer,
        dlq_publisher: DeadLetterPublisher,
        message: _KafkaMessage,
        event: InputEvent,
        error_class: str,
        error_message: str,
        wait_on_failure: bool,
    ) -> None:
        """Publish a failed event to the dead-letter topic and commit only if confirmed."""
        headers = {
            "x-source-topic": message.topic() or self._connection_settings.topic,
            "x-source-partition": str(message.partition()),
            "x-source-offset": str(message.offset()),
            "x-failed-at": datetime.now(UTC).isoformat(),
            "x-error-class": error_class,
            "x-error-message": error_message,
        }
        try:
            dlq_publisher.publish(event=event, headers=headers, key=message.key())
            self._commit(consumer=consumer, message=message, event_id=str(event.event_id))
        except Exception as pub_exc:
            logger.error(
                "Dead-letter publication failed for event_id=%s topic=%s partition=%s offset=%s: %s",
                event.event_id,
                message.topic(),
                message.partition(),
                message.offset(),
                ErrorSanitizer.sanitize_message(pub_exc),
            )
            self._seek_back(consumer=consumer, message=message)
            if wait_on_failure:
                self._stop_event.wait(timeout=1.0)

    def _wait_grace_window(
        self,
        *,
        consumer: _KafkaConsumer,
        worker: threading.Thread,
        event_id: str,
    ) -> bool:
        """Pause partitions and poll while waiting for a timed-out worker thread to exit.

        Returns:
            ``True`` if the worker exited and partitions resumed cleanly, ``False`` otherwise.
        """
        self._paused = True
        try:
            assigned = consumer.assignment()
            if assigned:
                consumer.pause(assigned)
        except Exception as pause_exc:
            logger.error(
                "Failed to pause partitions on timeout event_id=%s: %s",
                event_id,
                ErrorSanitizer.sanitize_message(pause_exc),
            )
            self._paused = False
            self._failed = True
            return False

        remaining_poll_budget = max(
            0.0,
            (self._connection_settings.max_poll_interval_ms / 1000.0)
            - self._connection_settings.execution_timeout_seconds,
        )
        grace_window = min(10.0, remaining_poll_budget)
        grace_deadline = time.monotonic() + grace_window
        while time.monotonic() < grace_deadline and worker.is_alive():
            grace_msg = consumer.poll(timeout=0.2)
            if grace_msg is not None and grace_msg.error() is None:
                logger.warning(
                    "Received unexpected message while paused during grace window topic=%s partition=%s offset=%s; "
                    "seeking back",
                    grace_msg.topic(),
                    grace_msg.partition(),
                    grace_msg.offset(),
                )
                self._seek_back(consumer=consumer, message=grace_msg)

        self._paused = False
        if worker.is_alive():
            logger.error(
                "Worker thread still running after grace window for event_id=%s. Stopping listener.",
                event_id,
            )
            self._failed = True
            return False

        try:
            assigned = consumer.assignment()
            if assigned:
                consumer.resume(assigned)
        except Exception as resume_exc:
            logger.error(
                "Failed to resume partitions after grace window event_id=%s: %s",
                event_id,
                ErrorSanitizer.sanitize_message(resume_exc),
            )
            self._failed = True
            return False

        return True

    @staticmethod
    def _seek_back(*, consumer: _KafkaConsumer, message: _KafkaMessage) -> None:
        """Seek back to the failed message offset, tolerating rebalance errors."""
        try:
            from confluent_kafka import TopicPartition

            topic = message.topic()
            partition = message.partition()
            offset = message.offset()
            if topic is None or partition is None or offset is None:
                return
            tp = TopicPartition(topic, partition, offset)
            consumer.seek(tp)
            logger.info(
                "Seeked back to offset %s on topic %s partition %s",
                message.offset(),
                message.topic(),
                message.partition(),
            )
        except Exception as exc:
            logger.warning(
                "Kafka seek back failed topic=%s partition=%s offset=%s: %s",
                message.topic(),
                message.partition(),
                message.offset(),
                ErrorSanitizer.sanitize_message(exc),
            )

    @staticmethod
    def _commit(*, consumer: _KafkaConsumer, message: _KafkaMessage, event_id: str) -> None:
        """Commit this message after dispatch succeeds or dead-letter publication succeeds."""
        try:
            committed_partitions = consumer.commit(message=message, asynchronous=False)
            for partition in committed_partitions or []:
                if partition.error is not None:
                    logger.error(
                        "Kafka offset commit failed event_id=%s topic=%s partition=%s commit_offset=%s: %s",
                        event_id,
                        partition.topic,
                        partition.partition,
                        partition.offset,
                        ErrorSanitizer.sanitize_message(str(partition.error)),
                    )
        except Exception as exc:
            logger.warning(
                "Kafka offset commit rejected or failed event_id=%s topic=%s partition=%s offset=%s: %s",
                event_id,
                message.topic(),
                message.partition(),
                message.offset(),
                ErrorSanitizer.sanitize_message(exc),
            )
