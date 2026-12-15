# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Kafka listener for file event dispatch."""

from __future__ import annotations

import asyncio
import importlib
import threading
import time
from datetime import UTC, datetime
from typing import Any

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


class KafkaEventListener:
    """Consume, validate, dispatch, dead-letter, and acknowledge file events."""

    def __init__(
        self,
        *,
        dispatch_service: EventDispatchService,
        connection_settings: EventStreamingConnectionSettings | None = None,
        bootstrap_servers: str | None = None,
        topic: str | None = None,
        group_id: str | None = None,
        schema_registry_url: str | None = None,
        **kwargs: Any,
    ) -> None:
        self._dispatch_service = dispatch_service
        if connection_settings is None:
            bs = bootstrap_servers or kwargs.get("bootstrap_servers", "localhost:9092")
            top = topic or kwargs.get("topic", "test-topic")
            gid = group_id or kwargs.get("group_id", "test-group")
            sru = schema_registry_url or kwargs.get("schema_registry_url", "http://localhost:8081")
            dlq = kwargs.get("dlq_topic") or f"{top}.dlq"
            sec = kwargs.get("security_protocol", "PLAINTEXT")
            sasl_mech = kwargs.get("sasl_mechanism", "PLAIN")
            sasl_user = kwargs.get("sasl_username", "")
            sasl_pass = kwargs.get("sasl_password", "")
            ssl_ca = kwargs.get("ssl_ca_location", "")
            sr_auth = kwargs.get("schema_registry_basic_auth_user_info", "")
            max_poll = int(kwargs.get("max_poll_interval_ms", 300000))
            exec_to = float(kwargs.get("execution_timeout_seconds", 0.80 * (max_poll / 1000.0)))
            stop_to = float(kwargs.get("stop_timeout_seconds", exec_to + 30.0))

            connection_settings = EventStreamingConnectionSettings(
                bootstrap_servers=bs,
                topic=top,
                group_id=gid,
                schema_registry_url=sru,
                dlq_topic=dlq,
                security_protocol=sec,
                sasl_mechanism=sasl_mech,
                sasl_username=sasl_user,
                sasl_password=sasl_pass,
                ssl_ca_location=ssl_ca,
                schema_registry_basic_auth_user_info=sr_auth,
                max_poll_interval_ms=max_poll,
                execution_timeout_seconds=exec_to,
                stop_timeout_seconds=stop_to,
            )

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
        """Build the listener from environment settings and validate Kafka configuration."""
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
        consumer = None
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
                    logger.error("Kafka consumer error topic=%s: %s", self._connection_settings.topic, error)
                    continue

                event: InputEvent | None = None
                try:
                    payload = deserializer(message.value(), serialization_context)
                    event = InputEvent.model_validate(payload)
                except Exception as exc:
                    logger.warning(
                        "Kafka event deserialization/validation failed topic=%s partition=%s offset=%s: %s",
                        message.topic(),
                        message.partition(),
                        message.offset(),
                        exc,
                    )
                    placeholder_event, headers = build_placeholder_event(
                        raw_bytes=message.value(),
                        source_topic=message.topic(),
                        source_partition=message.partition(),
                        source_offset=message.offset(),
                        error=exc,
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
                            pub_exc,
                        )
                        self._seek_back(consumer=consumer, message=message)
                        self._stop_event.wait(timeout=1.0)
                    continue

                if self._stop_event.is_set():
                    break

                cancel_signal = threading.Event()
                worker_error: list[Exception] = []

                def _dispatch_worker(
                    *,
                    bound_event: InputEvent | None = event,
                    bound_signal: threading.Event = cancel_signal,
                    bound_errors: list[Exception] = worker_error,
                ) -> None:
                    try:
                        if bound_event is not None:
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
                    # Worker completed within execution timeout
                    if worker_error:
                        dispatch_exc = worker_error[0]
                        logger.error(
                            "Kafka event dispatch failed event_id=%s topic=%s partition=%s offset=%s: %s",
                            event.event_id,
                            message.topic(),
                            message.partition(),
                            message.offset(),
                            dispatch_exc,
                        )
                        headers = {
                            "x-source-topic": message.topic(),
                            "x-source-partition": str(message.partition()),
                            "x-source-offset": str(message.offset()),
                            "x-failed-at": datetime.now(UTC).isoformat(),
                            "x-error-class": ErrorSanitizer.sanitize_class(dispatch_exc),
                            "x-error-message": ErrorSanitizer.sanitize_message(dispatch_exc),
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
                                pub_exc,
                            )
                            self._seek_back(consumer=consumer, message=message)
                            self._stop_event.wait(timeout=1.0)
                    else:
                        logger.info(
                            "Kafka event dispatched event_id=%s topic=%s partition=%s offset=%s",
                            event.event_id,
                            message.topic(),
                            message.partition(),
                            message.offset(),
                        )
                        self._commit(consumer=consumer, message=message, event_id=str(event.event_id))
                else:
                    # Timed out!
                    logger.error(
                        "Kafka event execution timed out event_id=%s timeout=%ss topic=%s partition=%s offset=%s",
                        event.event_id,
                        self._connection_settings.execution_timeout_seconds,
                        message.topic(),
                        message.partition(),
                        message.offset(),
                    )
                    cancel_signal.set()
                    timeout_msg = (
                        f"Event execution timed out after {self._connection_settings.execution_timeout_seconds}s"
                    )
                    headers = {
                        "x-source-topic": message.topic(),
                        "x-source-partition": str(message.partition()),
                        "x-source-offset": str(message.offset()),
                        "x-failed-at": datetime.now(UTC).isoformat(),
                        "x-error-class": "EventTimeout",
                        "x-error-message": ErrorSanitizer.sanitize_message(timeout_msg),
                    }
                    try:
                        dlq_publisher.publish(event=event, headers=headers, key=message.key())
                        self._commit(consumer=consumer, message=message, event_id=str(event.event_id))
                    except Exception as pub_exc:
                        logger.error(
                            "Dead-letter publication failed for timed out event_id=%s: %s",
                            event.event_id,
                            pub_exc,
                        )
                        self._seek_back(consumer=consumer, message=message)

                    # Pause consumption during grace window while polling to keep consumer group membership
                    self._paused = True
                    pause_failed = False
                    try:
                        assigned = consumer.assignment()
                        if assigned:
                            consumer.pause(assigned)
                    except Exception as pause_exc:
                        logger.warning("Failed to pause partitions on timeout: %s", pause_exc)
                        pause_failed = True

                    if pause_failed:
                        self._paused = False
                        self._failed = True
                        break

                    grace_window = min(
                        10.0,
                        max(
                            1.0,
                            (self._connection_settings.max_poll_interval_ms / 1000.0)
                            - self._connection_settings.execution_timeout_seconds,
                        ),
                    )
                    grace_deadline = time.monotonic() + grace_window
                    while time.monotonic() < grace_deadline and worker.is_alive():
                        consumer.poll(timeout=0.2)

                    self._paused = False
                    if worker.is_alive():
                        logger.error(
                            "Worker thread still running after grace window for event_id=%s. Stopping listener.",
                            event.event_id,
                        )
                        self._failed = True
                        break

                    try:
                        assigned = consumer.assignment()
                        if assigned:
                            consumer.resume(assigned)
                    except Exception as resume_exc:
                        logger.warning("Failed to resume partitions after grace window: %s", resume_exc)

        except Exception:
            logger.exception("Kafka event listener failed topic=%s", self._connection_settings.topic)
            self._failed = True
        finally:
            if consumer is not None:
                try:
                    consumer.close()
                except Exception:
                    logger.exception("Kafka consumer close failed topic=%s", self._connection_settings.topic)
            logger.info("Kafka event listener exited topic=%s", self._connection_settings.topic)

    @staticmethod
    def _seek_back(*, consumer: Any, message: Any) -> None:
        """Seek back to the failed message offset, tolerating rebalance errors."""
        try:
            from confluent_kafka import TopicPartition

            tp = TopicPartition(message.topic(), message.partition(), message.offset())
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
                exc,
            )

    @staticmethod
    def _commit(*, consumer: Any, message: Any, event_id: str) -> None:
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
                        partition.error,
                    )
        except Exception as exc:
            logger.warning(
                "Kafka offset commit rejected or failed event_id=%s topic=%s partition=%s offset=%s: %s",
                event_id,
                message.topic(),
                message.partition(),
                message.offset(),
                exc,
            )
