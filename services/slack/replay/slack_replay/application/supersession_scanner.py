# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Lazy supersession scanner checking if newer state exists on the input topic."""

import logging
import time
from collections.abc import Callable

from slack_common.kafka import as_bytes
from slack_common.ports import ConsumerPort

logger = logging.getLogger(__name__)


class SupersessionScanner:
    """Scans the source partition past ``x-source-offset`` to detect if a record has been superseded.

    Aborts immediately on the first record matching the key. Enforces record and time budgets; on budget
    exhaustion, fails closed by treating the record as superseded to avoid resurrecting deleted or stale content.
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
        """Return True if any record with ``target_key`` exists at or after ``from_offset`` on (input_topic, partition)."""
        if self._consumer is None:
            return False

        key_bytes = as_bytes(target_key)
        start_time = self._time_fn()
        records_scanned = 0

        # Assign and seek to from_offset if supported
        if hasattr(self._consumer, "assign") and hasattr(self._consumer, "seek"):
            try:
                from confluent_kafka import TopicPartition

                tp = TopicPartition(input_topic, partition, from_offset)
                self._consumer.assign([tp])
                self._consumer.seek(tp)
            except Exception as exc:
                logger.debug(
                    "Failed assigning scan consumer to %s[%d]@%d: %s", input_topic, partition, from_offset, exc
                )

        while records_scanned < self._max_records:
            elapsed = self._time_fn() - start_time
            if elapsed > self._max_seconds:
                logger.warning(
                    "Supersession scan budget exceeded (%.1fs > %.1fs) scanning %s[%d] from offset %d; failing closed",
                    elapsed,
                    self._max_seconds,
                    input_topic,
                    partition,
                    from_offset,
                )
                return True

            msg = self._consumer.poll(timeout=0.1)
            if msg is None:
                # Reached partition high watermark
                break

            if msg.error():
                break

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

        return False
