# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Kafka consumer service for ``slack-answerer``."""

import logging
import queue
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from confluent_kafka import TopicPartition

from slack_answerer.application.answer_service import AnswerService
from slack_answerer.application.offset_tracker import PartitionOffsetTracker
from slack_answerer.application.pruning import LeasePruner
from slack_common.health import HealthStatus
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ConsumerPort, MessagePort

logger = logging.getLogger(__name__)


class SlackAnswererService:
    """Consumer service running the answerer poll loop with bounded concurrency and in-order commits."""

    def __init__(
        self,
        *,
        consumer: ConsumerPort,
        answer_service: AnswerService,
        offset_tracker: PartitionOffsetTracker | None = None,
        pruner: LeasePruner | None = None,
        metrics: MetricsRegistry | None = None,
        topic: str = "slack.questions",
        max_concurrency: int = 4,
        poll_timeout: float = 1.0,
    ) -> None:
        """Initialize the answerer consumer service."""
        self._consumer = consumer
        self._answer_service = answer_service
        self._offset_tracker = offset_tracker or PartitionOffsetTracker()
        self._pruner = pruner
        self._metrics = metrics or MetricsRegistry()
        self._topic = topic
        self._max_concurrency = max(1, max_concurrency)
        self._poll_timeout = poll_timeout

        self._running = False
        self._is_alive = True
        self._is_paused = False
        self._assigned_partitions: list[Any] = []
        self._revoked: set[tuple[str, int]] = set()
        self._lock = threading.Lock()
        # Workers only enqueue watermarks; the poll thread commits them (the Kafka consumer is not thread-safe).
        self._pending_commits: queue.SimpleQueue[tuple[str, int, int]] = queue.SimpleQueue()

        self._executor = ThreadPoolExecutor(max_workers=self._max_concurrency)
        self._in_flight: set[Future[Any]] = set()

    def __call__(self) -> HealthStatus:
        """Return the current liveness health status."""
        return HealthStatus(healthy=self._is_alive, reason="ok" if self._is_alive else "unhealthy")

    def is_alive(self) -> bool:
        """Return whether the consumer loop is healthy."""
        return self._is_alive

    def start(self) -> None:
        """Subscribe and start the main poll loop."""
        self._running = True
        self._consumer.subscribe(
            [self._topic],
            on_assign=self._on_assign,
            on_revoke=self._on_revoke,
            on_lost=self._on_lost,
        )

        logger.info(
            "slack-answerer consumer loop started on topic %s (max_concurrency=%d)", self._topic, self._max_concurrency
        )

        last_prune = time.monotonic()

        while self._running:
            try:
                self._check_and_update_pause_state()
                self._drain_commits()

                # Periodic lease pruning (every 1 hour)
                now = time.monotonic()
                if self._pruner and (now - last_prune) > 3600.0:
                    try:
                        self._pruner.prune_once()
                    except Exception as exc:
                        logger.debug("Background lease pruning encountered error: %s", exc)
                    last_prune = now

                msg = self._consumer.poll(timeout=self._poll_timeout)
                if msg is None:
                    continue

                if msg.error():
                    logger.warning("Consumer poll returned error: %s", msg.error())
                    continue

                self._dispatch_message(msg)

            except Exception as exc:
                logger.error("Unexpected error in answerer poll loop: %s", exc)
                time.sleep(0.5)

    def request_stop(self) -> None:
        """Ask the poll loop to finish (safe from a signal handler); :meth:`stop` then drains and closes."""
        self._running = False

    def stop(self) -> None:
        """Signal shutdown, wait for in-flight tasks to finish, and close consumer."""
        self._running = False
        logger.info("Stopping slack-answerer consumer; draining in-flight tasks...")
        self._executor.shutdown(wait=True)
        self._drain_commits(asynchronous=False)
        try:
            self._consumer.close()
        except Exception as exc:
            logger.debug("Error closing consumer: %s", exc)

    def _dispatch_message(self, message: MessagePort) -> None:
        """Register message in offset tracker and submit to thread pool."""
        topic = str(message.topic() or self._topic)
        partition = int(message.partition() or 0)
        offset = int(message.offset() or 0)

        self._offset_tracker.register(topic=topic, partition=partition, offset=offset)

        def task() -> None:
            try:
                should_commit = self._answer_service.handle_question_record(message=message)
            except Exception as exc:
                # The record stays unfinished in the tracker, so its offset is never committed and it is redelivered.
                logger.error(
                    "Question record %s[%d]@%d failed and will not be committed: %s",
                    topic,
                    partition,
                    offset,
                    type(exc).__name__,
                )
                return
            if not should_commit:
                return
            committable = self._offset_tracker.mark_complete(topic=topic, partition=partition, offset=offset)
            if committable is not None:
                self._pending_commits.put((topic, partition, committable))

        future = self._executor.submit(task)
        with self._lock:
            self._in_flight.add(future)
            future.add_done_callback(self._on_task_done)

    def _drain_commits(self, *, asynchronous: bool = True) -> None:
        """Commit queued watermarks (``offset + 1``) on the calling poll thread, skipping revoked partitions."""
        while True:
            try:
                topic, partition, committable = self._pending_commits.get_nowait()
            except queue.Empty:
                return
            if (topic, partition) in self._revoked:
                continue
            self._commit_offsets(
                offsets=[TopicPartition(topic, partition, committable + 1)],
                asynchronous=asynchronous,
            )

    def _commit_offsets(self, *, offsets: list[Any], asynchronous: bool) -> None:
        """Commit explicit offsets, logging (never raising) on failure so the poll loop keeps running."""
        try:
            self._consumer.commit(offsets=offsets, asynchronous=asynchronous)
        except Exception as exc:
            logger.warning("Offset commit failed: %s", type(exc).__name__)

    def _on_task_done(self, future: Future[Any]) -> None:
        """Remove completed future from in-flight set."""
        with self._lock:
            self._in_flight.discard(future)

    def _check_and_update_pause_state(self) -> None:
        """Pause or resume partition consumption based on current active concurrency."""
        with self._lock:
            active_count = len(self._in_flight)

        if active_count >= self._max_concurrency and not self._is_paused:
            logger.debug("Concurrency cap reached (%d in flight); pausing consumption", active_count)
            self._is_paused = True
            if hasattr(self._consumer, "pause") and self._assigned_partitions:
                try:
                    self._consumer.pause(self._assigned_partitions)
                except Exception as exc:
                    logger.debug("Error pausing partitions: %s", exc)

        elif active_count < self._max_concurrency and self._is_paused:
            logger.debug("Concurrency slots freed (%d in flight); resuming consumption", active_count)
            self._is_paused = False
            if hasattr(self._consumer, "resume") and self._assigned_partitions:
                try:
                    self._consumer.resume(self._assigned_partitions)
                except Exception as exc:
                    logger.debug("Error resuming partitions: %s", exc)

    def _on_assign(self, _consumer: Any, partitions: list[Any]) -> None:
        """Handle partition assignment, re-pausing if currently saturated."""
        logger.info("Partitions assigned: %s", partitions)
        self._assigned_partitions = list(partitions)
        reassigned = [
            (getattr(p, "topic", str(p)), getattr(p, "partition", 0))
            for p in partitions
            if (getattr(p, "topic", str(p)), getattr(p, "partition", 0)) in self._revoked
        ]
        if reassigned:
            self._offset_tracker.on_lost(partitions=reassigned)
            self._revoked.difference_update(reassigned)
        if self._is_paused and hasattr(self._consumer, "pause"):
            logger.info("Consumer currently paused at concurrency cap; re-pausing newly assigned partitions")
            try:
                self._consumer.pause(partitions)
            except Exception as exc:
                logger.debug("Error pausing newly assigned partitions: %s", exc)

    def _on_revoke(self, _consumer: Any, partitions: list[Any]) -> None:
        """Commit contiguous completed offsets synchronously on revoke; unfinished records stay uncommitted."""
        logger.info("Partitions revoked: %s", partitions)
        self._drain_commits(asynchronous=False)
        formatted: list[tuple[str, int]] = []
        for p in partitions:
            t = getattr(p, "topic", str(p))
            num = getattr(p, "partition", 0)
            formatted.append((t, num))

        committable = self._offset_tracker.on_revoke(partitions=formatted)
        logger.info("Flushed completed offsets on revoke: %s", committable)
        if committable:
            self._commit_offsets(
                offsets=[TopicPartition(t, p, off + 1) for (t, p), off in committable.items()],
                asynchronous=False,
            )
        self._revoked.update(formatted)
        self._assigned_partitions = [p for p in self._assigned_partitions if p not in partitions]

    def _on_lost(self, _consumer: Any, partitions: list[Any]) -> None:
        """Discard state on lost partitions without committing."""
        logger.warning("Partitions lost: %s", partitions)
        formatted = [(getattr(p, "topic", str(p)), getattr(p, "partition", 0)) for p in partitions]
        self._offset_tracker.on_lost(partitions=formatted)
        self._revoked.update(formatted)
        self._assigned_partitions = [p for p in self._assigned_partitions if p not in partitions]
