# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service for replaying eligible dead-lettered ingest events."""

import logging
from contextlib import AbstractContextManager

from slack_common.clock import ClockPort, SystemClock
from slack_common.delivery import DeliveryError, deliver_sync
from slack_common.kafka import as_bytes, decode_headers, encode_headers
from slack_common.metrics import MetricsRegistry
from slack_common.ports import MessagePort, ProducerPort
from slack_common.timing import stage_timer
from slack_replay.application.supersession_scanner import SupersessionScanner
from slack_replay.domain.models import DLQRecordCoordinates

logger = logging.getLogger(__name__)

DELIVERY_TIMEOUT_SECONDS = 5.0
METRIC_UNREPLAYED_DELETES = "slack_replay_unreplayed_deletes"
METRIC_REPLAY_SKIPPED = "slack_replay_skipped_total"
METRIC_REPLAY_SUCCESS = "slack_replay_replayed_total"


class IngestDLQReplayService:
    """Consumes dead-lettered ingest records and replays non-superseded events to the input topic."""

    def __init__(
        self,
        *,
        producer: ProducerPort,
        scanner: SupersessionScanner,
        metrics: MetricsRegistry | None = None,
        clock: ClockPort | None = None,
        input_topic: str = "docpipe-input",
        max_replays: int = 3,
        rate_per_second: float = 10.0,
    ) -> None:
        """Initialize the replay service."""
        self._producer = producer
        self._scanner = scanner
        self._metrics = metrics or MetricsRegistry()
        self._clock = clock or SystemClock()
        self._input_topic = input_topic
        self._max_replays = max(1, max_replays)
        self._interval = 1.0 / max(0.1, rate_per_second)
        self._last_produced_at: float = 0.0
        # Dead-letter coordinates of delete events not yet replayed; the gauge is its size, so a retried record is
        # counted once and a delete that stops at max_replays stays counted.
        self._unreplayed_deletes: set[tuple[str, int, int]] = set()

        self._metrics.describe(
            name=METRIC_UNREPLAYED_DELETES,
            text="Number of dead-lettered delete events not yet successfully replayed",
        )
        self._metrics.describe(
            name=METRIC_REPLAY_SKIPPED,
            text="Number of dead-lettered events skipped during replay",
        )
        self._metrics.describe(
            name=METRIC_REPLAY_SUCCESS,
            text="Number of dead-lettered events successfully replayed to the input topic",
        )

    def handle_dlq_record(self, *, message: MessagePort) -> bool:
        """Process one dead-letter record. Returns True if offset should be committed."""
        coords = self._extract_coordinates(message=message)

        if coords.is_delete:
            self._track_unreplayed_delete(coords=coords)
            logger.warning(
                "Dead-lettered delete event detected at %s[%d]@%d (key=%s)",
                coords.topic,
                coords.partition,
                coords.offset,
                coords.key,
            )

        # 1. Skip placeholder records
        if coords.is_placeholder:
            logger.info(
                "Skipping placeholder DLQ record at %s[%d]@%d (original_routing_key=%s)",
                coords.topic,
                coords.partition,
                coords.offset,
                coords.original_routing_key or "unknown",
            )
            self._metrics.inc(METRIC_REPLAY_SKIPPED, labels={"reason": "placeholder"})
            self._resolve_unreplayed_delete(coords=coords)
            return True

        # 2. Skip records exceeding max replay count
        if coords.replay_count >= self._max_replays:
            logger.warning(
                "Record at %s[%d]@%d reached maximum replay count (%d >= %d); skipping",
                coords.topic,
                coords.partition,
                coords.offset,
                coords.replay_count,
                self._max_replays,
            )
            self._metrics.inc(METRIC_REPLAY_SKIPPED, labels={"reason": "max_replays"})
            return True

        # 3. Check for supersession on source partition
        with self._stage("scan"):
            superseded = self._scanner.is_superseded(
                input_topic=coords.source_topic or self._input_topic,
                partition=coords.source_partition,
                from_offset=coords.source_offset + 1,
                target_key=message.key() or "",
            )

        if superseded:
            logger.info(
                "Record at %s[%d]@%d is superseded by a later record for key %s; dropping",
                coords.topic,
                coords.partition,
                coords.offset,
                coords.key,
            )
            self._metrics.inc(METRIC_REPLAY_SKIPPED, labels={"reason": "superseded"})
            self._resolve_unreplayed_delete(coords=coords)
            return True

        # 4. Pace production rate
        self._pace_production()

        # 5. Produce to input topic with incremented replay count
        headers_dict = decode_headers(message)
        headers_dict["x-replay-count"] = str(coords.replay_count + 1)

        try:
            with self._stage("produce"):
                deliver_sync(
                    producer=self._producer,
                    topic=self._input_topic,
                    value=as_bytes(message.value()),
                    key=as_bytes(message.key()),
                    headers=encode_headers(headers_dict),
                    timeout_seconds=DELIVERY_TIMEOUT_SECONDS,
                )
        except DeliveryError as exc:
            logger.error(
                "Replay of %s[%d]@%d was not confirmed: %s", coords.topic, coords.partition, coords.offset, exc
            )
            return False

        self._resolve_unreplayed_delete(coords=coords)

        self._metrics.inc(METRIC_REPLAY_SUCCESS)
        logger.info(
            "Replayed DLQ record from %s[%d]@%d to %s under key %s (replay_count=%d)",
            coords.topic,
            coords.partition,
            coords.offset,
            self._input_topic,
            coords.key,
            coords.replay_count + 1,
        )
        return True

    def _stage(self, stage: str) -> AbstractContextManager[None]:
        """Time one stage of replay into ``slack_stage_duration_seconds``."""
        return stage_timer(metrics=self._metrics, service="replay", stage=stage, clock=self._clock)

    def _track_unreplayed_delete(self, *, coords: DLQRecordCoordinates) -> None:
        """Count a dead-lettered delete once, however often its record is read again."""
        self._unreplayed_deletes.add((coords.topic, coords.partition, coords.offset))
        self._metrics.set(METRIC_UNREPLAYED_DELETES, value=float(len(self._unreplayed_deletes)))

    def _resolve_unreplayed_delete(self, *, coords: DLQRecordCoordinates) -> None:
        """Stop counting a delete that was replayed or no longer needs replaying."""
        self._unreplayed_deletes.discard((coords.topic, coords.partition, coords.offset))
        self._metrics.set(METRIC_UNREPLAYED_DELETES, value=float(len(self._unreplayed_deletes)))

    def _pace_production(self) -> None:
        """Enforce rate limiting between replayed records."""
        now = self._clock.monotonic()
        elapsed = now - self._last_produced_at
        if elapsed < self._interval:
            self._clock.sleep(self._interval - elapsed)
        self._last_produced_at = self._clock.monotonic()

    @staticmethod
    def _int_header(*, headers: dict[str, str], name: str) -> int:
        """Parse an integer header; a missing, malformed, or negative value gives 0 instead of raising."""
        try:
            return max(0, int(headers.get(name, "0")))
        except ValueError:
            return 0

    @staticmethod
    def _extract_coordinates(*, message: MessagePort) -> DLQRecordCoordinates:
        """Extract metadata and coordinates from record headers and keys."""
        headers = decode_headers(message)
        topic = str(message.topic() or "")
        partition = int(message.partition() or 0)
        offset = int(message.offset() or 0)

        key_raw = message.key()
        key_str = key_raw.decode("utf-8", errors="replace") if isinstance(key_raw, bytes) else str(key_raw or "")

        source_topic = headers.get("x-source-topic", "")
        source_partition = IngestDLQReplayService._int_header(headers=headers, name="x-source-partition")
        source_offset = IngestDLQReplayService._int_header(headers=headers, name="x-source-offset")
        replay_count = IngestDLQReplayService._int_header(headers=headers, name="x-replay-count")
        is_placeholder = headers.get("x-dlq-placeholder", "").lower() == "true"
        original_routing_key = headers.get("x-original-routing-key", "")

        val = message.value()
        val_str = val.decode("utf-8", errors="replace") if isinstance(val, bytes) else str(val or "")
        is_delete = (
            original_routing_key == "slack.delete"
            or '"operation": "delete"' in val_str
            or '"operation":"delete"' in val_str
        )

        return DLQRecordCoordinates(
            topic=topic,
            partition=partition,
            offset=offset,
            key=key_str,
            source_topic=source_topic,
            source_partition=source_partition,
            source_offset=source_offset,
            replay_count=replay_count,
            is_placeholder=is_placeholder,
            is_delete=is_delete,
            original_routing_key=original_routing_key,
            error_class=headers.get("x-error-class", ""),
            error_message=headers.get("x-error-message", ""),
        )
