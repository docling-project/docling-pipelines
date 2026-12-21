# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Structural types for the Kafka clients the services use, so tests can pass fakes instead of mocks."""

from collections.abc import Callable, Sequence
from typing import Any, Protocol

DeliveryCallback = Callable[[Any, Any], None]
RebalanceCallback = Callable[[Any, list[Any]], None]
Headers = Sequence[tuple[str, bytes]]


class MessagePort(Protocol):
    """The part of a Kafka message the services read."""

    def topic(self) -> str | None:
        """Return the topic name."""
        ...

    def partition(self) -> int | None:
        """Return the partition number."""
        ...

    def offset(self) -> int | None:
        """Return the offset within the partition."""
        ...

    def key(self) -> bytes | str | None:
        """Return the record key."""
        ...

    def value(self) -> bytes | str | None:
        """Return the record value."""
        ...

    def headers(self) -> Sequence[tuple[str, bytes | str | None]] | None:
        """Return the record headers."""
        ...

    def error(self) -> Any:
        """Return the delivery or consume error, or None."""
        ...


class ProducerPort(Protocol):
    """The producer calls the services make."""

    def produce(
        self,
        topic: str,
        value: bytes | None = None,
        key: bytes | str | None = None,
        *,
        headers: Headers | None = None,
        on_delivery: DeliveryCallback | None = None,
    ) -> None:
        """Queue a record for delivery."""
        ...

    def poll(self, timeout: float = 0) -> int:
        """Serve delivery callbacks."""
        ...

    def flush(self, timeout: float = -1) -> int:
        """Wait for queued records and return how many are still pending."""
        ...


class ConsumerPort(Protocol):
    """The consumer calls the services make."""

    def subscribe(
        self,
        topics: list[str],
        on_assign: RebalanceCallback | None = None,
        on_revoke: RebalanceCallback | None = None,
        on_lost: RebalanceCallback | None = None,
    ) -> None:
        """Subscribe to topics with optional rebalance callbacks."""
        ...

    def poll(self, timeout: float = -1) -> MessagePort | None:
        """Return the next message or None."""
        ...

    def commit(
        self,
        *,
        message: MessagePort | None = None,
        offsets: list[Any] | None = None,
        asynchronous: bool = True,
    ) -> Any:
        """Commit the offset after ``message``, or the explicit ``offsets`` (``TopicPartition`` list)."""
        ...

    def seek(self, partition: Any) -> None:
        """Move the fetch position of one assigned partition."""
        ...

    def close(self) -> None:
        """Leave the group and release resources."""
        ...
