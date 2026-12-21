# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Consumer service running the poll loop for ``slack-replay-consumer``."""

import logging
import time

from confluent_kafka import TopicPartition

from slack_common.clock import ClockPort, SystemClock
from slack_common.health import HealthStatus
from slack_common.kafka import error_code_name
from slack_common.ports import ConsumerPort, MessagePort
from slack_replay.application.replay_service import IngestDLQReplayService

logger = logging.getLogger(__name__)


class SlackReplayConsumerService:
    """Consumer service that polls the ingest dead-letter topic and replays eligible events."""

    def __init__(
        self,
        *,
        consumer: ConsumerPort,
        replay_service: IngestDLQReplayService,
        dlq_topic: str = "docpipe-input.dlq",
        poll_timeout: float = 1.0,
        retry_backoff_seconds: float = 1.0,
        unhealthy_after_seconds: float = 60.0,
        clock: ClockPort | None = None,
    ) -> None:
        """Initialize the replay consumer service."""
        self._consumer = consumer
        self._replay_service = replay_service
        self._dlq_topic = dlq_topic
        self._poll_timeout = poll_timeout
        self._retry_backoff_seconds = retry_backoff_seconds
        self._unhealthy_after_seconds = unhealthy_after_seconds
        self._clock: ClockPort = clock or SystemClock()
        self._running = False
        self._failing_since: float | None = None

    def __call__(self) -> HealthStatus:
        """Return the current liveness health status."""
        alive = self.is_alive()
        return HealthStatus(healthy=alive, reason="ok" if alive else "replay loop failing")

    def is_alive(self) -> bool:
        """Return whether the replay loop is healthy."""
        failing_since = self._failing_since
        if failing_since is not None and self._clock.monotonic() - failing_since > self._unhealthy_after_seconds:
            return False
        return True

    def start(self) -> None:
        """Subscribe to the DLQ topic and start polling."""
        self._running = True
        self._consumer.subscribe([self._dlq_topic])
        logger.info("slack-replay-consumer loop started on topic %s", self._dlq_topic)

        while self._running:
            msg: MessagePort | None = None
            try:
                msg = self._consumer.poll(timeout=self._poll_timeout)
                if msg is None:
                    self._failing_since = None
                    continue

                if msg.error():
                    self._note_failure()
                    logger.warning("Replay consumer poll returned error: %s", error_code_name(msg.error()))
                    continue

                should_commit = self._replay_service.handle_dlq_record(message=msg)
                if should_commit:
                    self._consumer.commit(message=msg, asynchronous=False)
                    self._failing_since = None
                else:
                    self._note_failure()
                    self._rewind(message=msg)

            except Exception as exc:
                self._note_failure()
                logger.error("Unexpected error in replay consumer loop: %s", type(exc).__name__)
                if msg is not None and not msg.error():
                    # The record was read but not committed: read it again instead of skipping it.
                    self._rewind(message=msg)
                else:
                    time.sleep(0.5)

    def request_stop(self) -> None:
        """Ask the poll loop to finish (safe from a signal handler); :meth:`stop` then closes the consumer."""
        self._running = False

    def stop(self) -> None:
        """Signal shutdown and close consumer."""
        self._running = False
        try:
            self._consumer.close()
        except Exception as exc:
            logger.debug("Error closing replay consumer: %s", type(exc).__name__)

    def _note_failure(self) -> None:
        """Start the failure window if not already failing."""
        if self._failing_since is None:
            self._failing_since = self._clock.monotonic()

    def _rewind(self, *, message: MessagePort) -> None:
        """Seek back to an uncommitted record so it is read again, then back off before the retry."""
        try:
            self._consumer.seek(
                TopicPartition(str(message.topic()), int(message.partition() or 0), int(message.offset() or 0))
            )
        except Exception as exc:
            logger.error("Could not rewind to the uncommitted record: %s", type(exc).__name__)
        time.sleep(self._retry_backoff_seconds)
