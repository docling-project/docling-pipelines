# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory fakes of the Kafka clients and a controllable clock, used by the service tests.

They implement the small structural ports in :mod:`slack_common.ports`, so production code runs unchanged against
them. Delivery is explicit: a test chooses whether queued records succeed, fail, time out, or stay pending.
"""

import json
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import jsonschema

from slack_common.ports import DeliveryCallback, Headers, MessagePort, RebalanceCallback
from slack_common.registry import SerializationFailedError


class FakeClock:
    """A manually advanced clock: ``monotonic()`` and ``now()`` move only through ``sleep`` or ``advance``."""

    def __init__(self, *, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._monotonic = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        """Return the current fake wall-clock time (timezone-aware, UTC)."""
        return self._now

    def monotonic(self) -> float:
        """Return the current fake monotonic time in seconds."""
        return self._monotonic

    def advance(self, seconds: float) -> None:
        """Move both clocks forward."""
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds

    def sleep(self, seconds: float) -> None:
        """Record the sleep and advance time instead of blocking."""
        self.sleeps.append(seconds)
        self.advance(seconds)


@dataclass
class FakeKafkaError:
    """Stands in for ``KafkaError``: only the name, the fatal flag, and a code are observable."""

    error_name: str = "_MSG_TIMED_OUT"
    is_fatal: bool = False

    def name(self) -> str:
        """Return the error name."""
        return self.error_name

    def fatal(self) -> bool:
        """Return whether the error is fatal."""
        return self.is_fatal

    def code(self) -> int:
        """Return a stable numeric code."""
        return 1

    def __str__(self) -> str:
        """Return the error name (never any record content)."""
        return self.error_name


@dataclass
class FakeMessage:
    """A Kafka record as seen by a consumer or a delivery callback."""

    topic_name: str
    partition_number: int = 0
    offset_number: int = 0
    key_bytes: bytes | str | None = None
    value_bytes: bytes | str | None = None
    header_list: Sequence[tuple[str, bytes | str | None]] = field(default_factory=list)
    kafka_error: Any = None

    def topic(self) -> str:
        """Return the topic."""
        return self.topic_name

    def partition(self) -> int:
        """Return the partition."""
        return self.partition_number

    def offset(self) -> int:
        """Return the offset."""
        return self.offset_number

    def key(self) -> bytes | str | None:
        """Return the key."""
        return self.key_bytes

    def value(self) -> bytes | str | None:
        """Return the value."""
        return self.value_bytes

    def headers(self) -> Sequence[tuple[str, bytes | str | None]]:
        """Return the headers."""
        return self.header_list

    def error(self) -> Any:
        """Return the error, or None."""
        return self.kafka_error


@dataclass
class ProducedRecord:
    """One record handed to :class:`FakeProducer`."""

    topic: str
    key: bytes | str | None
    value: bytes | None
    headers: list[tuple[str, bytes]]
    on_delivery: DeliveryCallback | None
    sequence: int

    def header_map(self) -> dict[str, str]:
        """Return the headers as text."""
        return {name: value.decode("utf-8") for name, value in self.headers}

    def as_message(self) -> FakeMessage:
        """Return the record as the message a delivery callback receives."""
        return FakeMessage(
            topic_name=self.topic,
            key_bytes=self.key,
            value_bytes=self.value,
            header_list=list(self.headers),
            offset_number=self.sequence,
        )


class FakeProducer:
    """A producer whose deliveries a test controls.

    ``mode`` is ``"success"`` (callbacks fire with no error on the next ``poll`` or ``flush``), ``"error"`` (they
    fire with ``error``), or ``"hold"`` (records stay pending until :meth:`resolve`). ``produce_error`` makes
    ``produce`` itself raise, like a full local queue.
    """

    def __init__(self, *, mode: str = "success") -> None:
        self.mode = mode
        self.error: Any = FakeKafkaError()
        self.produce_error: BaseException | None = None
        self.records: list[ProducedRecord] = []
        self.pending: deque[ProducedRecord] = deque()
        self.flushes: list[float] = []
        self.on_flush: Callable[[], None] | None = None

    def produce(
        self,
        topic: str,
        value: bytes | None = None,
        key: bytes | str | None = None,
        *,
        headers: Headers | None = None,
        on_delivery: DeliveryCallback | None = None,
    ) -> None:
        """Record the record and queue it for delivery according to ``mode``."""
        if self.produce_error is not None:
            raise self.produce_error
        record = ProducedRecord(
            topic=topic,
            key=key,
            value=value,
            headers=list(headers or []),
            on_delivery=on_delivery,
            sequence=len(self.records),
        )
        self.records.append(record)
        self.pending.append(record)

    def poll(self, timeout: float = 0) -> int:
        """Serve callbacks for records whose delivery is decided by ``mode``."""
        del timeout
        return self._settle()

    def flush(self, timeout: float = -1) -> int:
        """Serve callbacks and return the number of records still pending."""
        self.flushes.append(timeout)
        if self.on_flush is not None:
            self.on_flush()
        self._settle()
        return len(self.pending)

    def resolve(self, *, error: Any = None) -> int:
        """Complete every pending record, with ``error`` when given, and return how many were completed."""
        completed = 0
        while self.pending:
            self._complete(self.pending.popleft(), error)
            completed += 1
        return completed

    def values_for(self, topic: str) -> list[bytes | None]:
        """Return the values produced to ``topic`` in order."""
        return [record.value for record in self.records if record.topic == topic]

    def _settle(self) -> int:
        """Complete pending records unless the mode holds them."""
        if self.mode == "hold":
            return 0
        error = self.error if self.mode == "error" else None
        return self.resolve(error=error)

    @staticmethod
    def _complete(record: ProducedRecord, error: Any) -> None:
        """Invoke the delivery callback of one record."""
        if record.on_delivery is not None:
            record.on_delivery(error, record.as_message())


class FakeConsumer:
    """A consumer over scripted messages that records commits, seeks, and rebalance callbacks."""

    def __init__(self) -> None:
        self.queue: deque[FakeMessage] = deque()
        self.commits: list[tuple[str, int, int]] = []
        self.seeks: list[tuple[str, int, int]] = []
        self.commit_error: BaseException | None = None
        self.subscribed: list[str] = []
        self.on_assign: RebalanceCallback | None = None
        self.on_revoke: RebalanceCallback | None = None
        self.on_lost: RebalanceCallback | None = None
        self.closed = False
        self._delivered: dict[tuple[str, int, int], FakeMessage] = {}

    def add(self, message: FakeMessage) -> None:
        """Queue one message for ``poll``."""
        self.queue.append(message)

    def subscribe(
        self,
        topics: list[str],
        on_assign: RebalanceCallback | None = None,
        on_revoke: RebalanceCallback | None = None,
        on_lost: RebalanceCallback | None = None,
    ) -> None:
        """Remember the subscription and callbacks."""
        self.subscribed = list(topics)
        self.on_assign, self.on_revoke, self.on_lost = on_assign, on_revoke, on_lost

    def poll(self, timeout: float = -1) -> MessagePort | None:
        """Return the next scripted message, or None when the queue is empty."""
        del timeout
        if not self.queue:
            return None
        message = self.queue.popleft()
        self._delivered[(message.topic(), message.partition(), message.offset())] = message
        return message

    def commit(
        self,
        *,
        message: MessagePort | None = None,
        offsets: list[Any] | None = None,
        asynchronous: bool = True,
    ) -> Any:
        """Record the committed position (offset + 1, or the explicit ``offsets``) or raise ``commit_error``."""
        del asynchronous
        if self.commit_error is not None:
            raise self.commit_error
        if offsets is not None:
            self.commits.extend((str(tp.topic), int(tp.partition), int(tp.offset)) for tp in offsets)
            return None
        if message is None:
            msg = "commit requires a message or offsets"
            raise ValueError(msg)
        self.commits.append((str(message.topic()), int(message.partition() or 0), int(message.offset() or 0) + 1))
        return None

    def seek(self, partition: Any) -> None:
        """Record the seek and make the record at that offset available to ``poll`` again, ahead of the rest."""
        key = (str(partition.topic), int(partition.partition), int(partition.offset))
        self.seeks.append(key)
        original = self._delivered.get(key)
        if original is not None:
            self.queue.appendleft(original)

    def close(self) -> None:
        """Mark the consumer closed."""
        self.closed = True

    def revoke(self) -> None:
        """Simulate a rebalance revoking the assignment."""
        if self.on_revoke is not None:
            self.on_revoke(self, [])


# Token-shaped fakes built at runtime so no literal token is ever in the source (or in a log line a test asserts on).
FAKE_APP_TOKEN = "xapp-" + "1-FAKE-0000000000-" + "f" * 16  # pragma: allowlist secret
FAKE_BOT_TOKEN = "xoxb-" + "0000000000-" + "f" * 24  # pragma: allowlist secret


class JsonSchemaSerializer:
    """A :class:`slack_common.registry.ValueSerializer` that validates against local schemas and emits plain JSON."""

    def __init__(self, *, schemas: Mapping[str, dict[str, Any]]) -> None:
        self._schemas = schemas

    def serialize(self, *, value: Mapping[str, Any], topic: str) -> bytes:
        """Validate ``value`` against the schema of ``topic`` (when there is one) and return its JSON bytes."""
        schema = self._schemas.get(topic)
        if schema is not None:
            try:
                jsonschema.validate(dict(value), schema)
            except jsonschema.ValidationError as error:
                msg = f"value does not match the schema of {topic}"
                raise SerializationFailedError(msg) from error
        return json.dumps(dict(value), sort_keys=True).encode("utf-8")
