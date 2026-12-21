# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Lazy supersession scanner checking if newer state exists on the input topic."""

import logging
import time
from collections.abc import Callable
from typing import Any

from confluent_kafka import KafkaError, TopicPartition

from slack_common.kafka import as_bytes, error_code_name
from slack_common.ports import ConsumerPort

logger = logging.getLogger(__name__)


class SupersessionScanner:
    """Scans the source partition past ``x-source-offset`` to detect if a record has been superseded.

    Aborts immediately on the first record matching the key. Enforces record and time budgets; on budget
    exhaustion or broker errors, fails closed by treating the record as superseded to avoid resurrecting
    deleted or stale content.
    """

    def __init__(
        self,
        *,
        scan_consumer: ConsumerPort | None = None,
        max_scan_records: int = 100_000,
        max_scan_seconds: float = 10.0,
        time_fn: Callable[[], float] | None = None,
    ) -> None:
        """Initialize the supersession scanner."""
        self._consumer = scan_consumer
        self._max_records = max_scan_records
        self._max_seconds = max_scan_seconds
        self._time_fn = time_fn or time.monotonic

    def is_superseded(
        self,
        *,
        input_topic: str,
        partition: int,
        from_offset: int,
        target_key: bytes | str,
    ) -> bool:
        """Return True if any record with ``target_key`` exists at or after ``from_offset``.

        Args:
            input_topic: The ingest input topic name to scan.
            partition: Partition number recorded in ``x-source-partition``.
            from_offset: First offset to inspect (typically ``x-source-offset + 1``).
            target_key: Kafka record key to match against newer records.

        Returns:
            ``True`` if a matching record is found or if the scan cannot prove absence (time/record
            budget exhaustion or broker/assign/seek failure); ``False`` only when the partition end is
            reached without finding a matching key.
        """
        if self._consumer is None:
            return False

        key_bytes = as_bytes(target_key)
        start_time = self._time_fn()
        records_scanned = 0
        tp = TopicPartition(input_topic, partition, from_offset)
        high_watermark: int | None = None

        if hasattr(self._consumer, "get_watermark_offsets"):
            try:
                _low, high = self._consumer.get_watermark_offsets(tp, timeout=self._max_seconds, cached=False)
                high_watermark = int(high)
            except Exception as exc:
                logger.warning(
                    "Supersession watermark lookup failed for %s[%d]: %s; failing closed",
                    input_topic,
                    partition,
                    type(exc).__name__,
                )
                return True
            if high_watermark <= from_offset:
                return False

        # Assign and seek to from_offset if supported; fail closed if positioning fails.
        if hasattr(self._consumer, "assign") and hasattr(self._consumer, "seek"):
            try:
                self._consumer.assign([tp])
                self._consumer.seek(tp)
            except Exception as exc:
                logger.warning(
                    "Failed assigning/seeking scan consumer to %s[%d]@%d: %s; failing closed",
                    input_topic,
                    partition,
                    from_offset,
                    type(exc).__name__,
                )
                return True

        while True:
            elapsed = self._time_fn() - start_time
            if elapsed > self._max_seconds:
                logger.warning(
                    "Supersession scan time budget exceeded (%.1fs > %.1fs) on %s[%d] from offset %d; failing closed",
                    elapsed,
                    self._max_seconds,
                    input_topic,
                    partition,
                    from_offset,
                )
                return True

            if records_scanned >= self._max_records:
                logger.warning(
                    "Supersession scan record budget exceeded (%d >= %d) on %s[%d] from offset %d; failing closed",
                    records_scanned,
                    self._max_records,
                    input_topic,
                    partition,
                    from_offset,
                )
                return True

            msg = self._consumer.poll(timeout=0.1)
            if msg is None:
                if high_watermark is not None:
                    # Still below high watermark: keep polling until records arrive or time budget expires.
                    continue
                return False

            error = msg.error()
            if error:
                if self._is_partition_eof(error):
                    return False
                logger.warning(
                    "Supersession scan poll error on %s[%d]: %s; failing closed",
                    input_topic,
                    partition,
                    error_code_name(error),
                )
                return True

            records_scanned += 1
            if as_bytes(msg.key()) == key_bytes:
                logger.info(
                    "Record key %r superseded by newer record at %s[%d]@%s",
                    key_bytes,
                    input_topic,
                    partition,
                    msg.offset(),
                )
                return True

            msg_offset = msg.offset()
            if high_watermark is not None and msg_offset is not None and int(msg_offset) >= high_watermark - 1:
                return False

    def close(self) -> None:
        """Close the scan consumer if one was configured."""
        if self._consumer is None:
            return
        try:
            self._consumer.close()
        except Exception as exc:
            logger.debug("Error closing supersession scan consumer: %s", type(exc).__name__)

    @staticmethod
    def _is_partition_eof(error: Any) -> bool:
        """Return True when ``error`` represents Kafka partition EOF rather than a broker failure."""
        code_fn = getattr(error, "code", None)
        if callable(code_fn):
            return bool(code_fn() == KafkaError._PARTITION_EOF)
        return False
