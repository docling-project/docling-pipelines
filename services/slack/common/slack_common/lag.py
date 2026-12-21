# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Consumer lag and dead-letter depth, sampled from the broker and exported as gauges."""

import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

from confluent_kafka import KafkaException, TopicPartition

from slack_common.kafka import build_consumer, consumer_config
from slack_common.metric_names import (
    METRIC_CONSUMER_LAG,
    METRIC_DEAD_LETTER_DEPTH,
    METRIC_HELP,
    METRIC_LAG_SAMPLE_ERRORS,
)
from slack_common.metrics import MetricsRegistry
from slack_common.settings import KafkaSettings

logger = logging.getLogger(__name__)


class OffsetsPort(Protocol):
    """The broker's offset queries, for one consumer group."""

    def partitions(self, *, topic: str) -> list[int]:
        """Return the partition numbers of ``topic`` (empty when the topic does not exist)."""
        ...

    def watermarks(self, *, topic: str, partition: int) -> tuple[int, int]:
        """Return ``(low, high)`` offsets of one partition."""
        ...

    def committed(self, *, topic: str, partition: int) -> int | None:
        """Return the group's committed offset on one partition, or None when it has not committed."""
        ...


@dataclass(frozen=True)
class LagTarget:
    """A consumer group and a topic whose lag is reported."""

    group: str
    topic: str


class MetadataConsumerPort(Protocol):
    """Minimal Kafka consumer subset used by :class:`KafkaOffsetsReader` for metadata and offset queries."""

    def list_topics(self, *, topic: str, timeout: float) -> Any:
        """Return cluster metadata for ``topic``."""
        ...

    def get_watermark_offsets(self, partition: Any, *, timeout: float, cached: bool) -> tuple[int, int]:
        """Return ``(low, high)`` offsets for ``partition``."""
        ...

    def committed(self, partitions: list[Any], *, timeout: float) -> list[Any]:
        """Return committed offsets for ``partitions``."""
        ...

    def close(self) -> None:
        """Close the metadata consumer and release resources."""
        ...


class KafkaOffsetsReader:
    """:class:`OffsetsPort` over a confluent-kafka consumer built for the group (it never subscribes or joins)."""

    def __init__(self, *, consumer: MetadataConsumerPort, timeout_seconds: float = 10.0) -> None:
        self._consumer = consumer
        self._timeout = timeout_seconds

    def partitions(self, *, topic: str) -> list[int]:
        """Return the partition numbers of ``topic`` from cluster metadata."""
        metadata = self._consumer.list_topics(topic=topic, timeout=self._timeout)
        known = metadata.topics.get(topic)
        if known is None or known.error is not None:
            return []
        return sorted(known.partitions)

    def watermarks(self, *, topic: str, partition: int) -> tuple[int, int]:
        """Return the low and high watermark offsets of one partition."""
        low, high = self._consumer.get_watermark_offsets(
            TopicPartition(topic, partition), timeout=self._timeout, cached=False
        )
        return int(low), int(high)

    def committed(self, *, topic: str, partition: int) -> int | None:
        """Return the group's committed offset, or None when it has not committed."""
        result = self._consumer.committed([TopicPartition(topic, partition)], timeout=self._timeout)
        offset = int(result[0].offset)
        return None if offset < 0 else offset

    def close(self) -> None:
        """Close the underlying metadata consumer."""
        try:
            self._consumer.close()
        except Exception as error:
            logger.debug("Error closing lag metadata consumer: %s", type(error).__name__)


class LagMonitor:
    """Sample consumer lag per group and topic, and retained records of dead-letter topics, into gauges."""

    def __init__(
        self,
        *,
        readers: Mapping[str, OffsetsPort],
        targets: Sequence[LagTarget],
        dead_letter_topics: Sequence[str],
        depth_reader: OffsetsPort | None,
        metrics: MetricsRegistry,
    ) -> None:
        if dead_letter_topics and depth_reader is None:
            msg = "depth_reader is required to report dead-letter depth"
            raise ValueError(msg)
        self._readers = readers
        self._targets = list(targets)
        self._dead_letter_topics = list(dead_letter_topics)
        self._depth_reader = depth_reader
        self._metrics = metrics
        for name in (METRIC_CONSUMER_LAG, METRIC_DEAD_LETTER_DEPTH, METRIC_LAG_SAMPLE_ERRORS):
            metrics.describe(name=name, text=METRIC_HELP[name])

    def sample(self) -> bool:
        """Take one sample of every target. Return False when any query failed (its gauge keeps the last value)."""
        succeeded = True
        for target in self._targets:
            succeeded &= self._sample_lag(target=target)
        for topic in self._dead_letter_topics:
            succeeded &= self._sample_depth(topic=topic)
        return succeeded

    def close(self) -> None:
        """Close every distinct underlying reader that exposes a ``close`` method."""
        seen: set[int] = set()
        candidates: list[OffsetsPort] = list(self._readers.values())
        if self._depth_reader is not None:
            candidates.append(self._depth_reader)
        for reader in candidates:
            if id(reader) in seen:
                continue
            seen.add(id(reader))
            close_fn = getattr(reader, "close", None)
            if callable(close_fn):
                close_fn()

    def _sample_lag(self, *, target: LagTarget) -> bool:
        """Set the lag gauge of one group and topic (the sum over its partitions)."""
        reader = self._readers[target.group]
        try:
            total = 0
            for partition in reader.partitions(topic=target.topic):
                low, high = reader.watermarks(topic=target.topic, partition=partition)
                committed = reader.committed(topic=target.topic, partition=partition)
                total += max(high - (low if committed is None else max(committed, low)), 0)
        except (KafkaException, RuntimeError, ValueError) as error:
            return self._failed(what="lag", error=error)
        self._metrics.set(
            METRIC_CONSUMER_LAG, value=float(total), labels={"group": target.group, "topic": target.topic}
        )
        return True

    def _sample_depth(self, *, topic: str) -> bool:
        """Set the dead-letter depth gauge of one topic (the records it still retains)."""
        reader = self._depth_reader
        if reader is None:  # pragma: no cover - guarded in __init__
            return True
        try:
            depth = 0
            for partition in reader.partitions(topic=topic):
                low, high = reader.watermarks(topic=topic, partition=partition)
                depth += max(high - low, 0)
        except (KafkaException, RuntimeError, ValueError) as error:
            return self._failed(what="dead-letter depth", error=error)
        self._metrics.set(METRIC_DEAD_LETTER_DEPTH, value=float(depth), labels={"topic": topic})
        return True

    def _failed(self, *, what: str, error: BaseException) -> bool:
        """Count and log (type only) one failed query."""
        self._metrics.inc(METRIC_LAG_SAMPLE_ERRORS)
        logger.warning("%s sample failed: %s", what, type(error).__name__)
        return False


class LagSampler:
    """Run :meth:`LagMonitor.sample` every ``interval_seconds`` on a daemon thread until stopped."""

    def __init__(self, *, monitor: LagMonitor, interval_seconds: float) -> None:
        self._monitor = monitor
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="slack-lag-sampler", daemon=True)

    def start(self) -> None:
        """Start sampling (the first sample is taken immediately)."""
        self._thread.start()

    def stop(self) -> None:
        """Stop sampling, wait for the thread, and close underlying metadata consumers."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)
        close_fn = getattr(self._monitor, "close", None)
        if callable(close_fn):
            close_fn()

    def _run(self) -> None:
        """Sample until stopped."""
        while not self._stop.is_set():
            self._monitor.sample()
            self._stop.wait(self._interval)


def build_lag_sampler(
    *,
    kafka: KafkaSettings,
    targets: Sequence[LagTarget],
    dead_letter_topics: Sequence[str],
    metrics: MetricsRegistry,
    interval_seconds: int,
    client_id: str,
) -> LagSampler | None:
    """Create a sampler that reads offsets from the broker, or None when sampling is turned off (interval 0).

    Each group gets a metadata-only consumer built with its own ``group.id`` (it never subscribes, so it does not join
    the group or disturb its assignment); the first one also serves the dead-letter depth queries.
    """
    if interval_seconds <= 0 or not targets:
        return None
    readers: dict[str, OffsetsPort] = {
        target.group: KafkaOffsetsReader(
            consumer=cast(
                MetadataConsumerPort,
                build_consumer(
                    config=consumer_config(settings=kafka, group_id=target.group, client_id=f"{client_id}-lag")
                ),
            )
        )
        for target in targets
    }
    monitor = LagMonitor(
        readers=readers,
        targets=targets,
        dead_letter_topics=dead_letter_topics,
        depth_reader=readers[targets[0].group],
        metrics=metrics,
    )
    return LagSampler(monitor=monitor, interval_seconds=float(interval_seconds))
