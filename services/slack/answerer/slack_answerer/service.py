# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Kafka consumer service for ``slack-answerer``."""

import logging
import queue
import threading
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from confluent_kafka import TopicPartition

from slack_answerer.application.answer_service import AnswerService
from slack_answerer.application.offset_tracker import PartitionOffsetTracker
from slack_answerer.application.pruning import LeasePruner
from slack_answerer.domain.ports import TopicPartitionPort
from slack_common.clock import ClockPort, SystemClock
from slack_common.error_sanitizer import ErrorSanitizer
from slack_common.health import HealthStatus
from slack_common.kafka import error_code_name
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
        prune_interval_seconds: float = 3600.0,
        unhealthy_after_seconds: float = 60.0,
        clock: ClockPort | None = None,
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
        self._prune_interval_seconds = max(1.0, prune_interval_seconds)
        self._unhealthy_after_seconds = unhealthy_after_seconds
        self._clock: ClockPort = clock or SystemClock()

        self._running = False
        self._failing_since: float | None = None
        self._is_paused = False
        self._assigned_by_key: dict[tuple[str, int], TopicPartitionPort] = {}
        self._revoked: set[tuple[str, int]] = set()
        self._lock = threading.Lock()
        # Workers only enqueue watermarks; the poll thread commits them (the Kafka consumer is not thread-safe).
        self._pending_commits: queue.SimpleQueue[tuple[str, int, int]] = queue.SimpleQueue()

        self._executor = ThreadPoolExecutor(max_workers=self._max_concurrency)
        self._in_flight: set[Future[Any]] = set()
        self._prune_stop = threading.Event()
        self._prune_thread: threading.Thread | None = None

    def __call__(self) -> HealthStatus:
        """Return the current liveness health status."""
        alive = self.is_alive()
        return HealthStatus(healthy=alive, reason="ok" if alive else "answerer loop failing")

    @property
    def _assigned_partitions(self) -> list[TopicPartitionPort]:
        """Return the currently assigned partitions across incremental cooperative-sticky rebalances."""
        return list(self._assigned_by_key.values())

    def is_alive(self) -> bool:
        """Return whether the consumer loop is healthy."""
        failing_since = self._failing_since
        if failing_since is not None and self._clock.monotonic() - failing_since > self._unhealthy_after_seconds:
            return False
        return True

    def start(self) -> None:
        """Subscribe and start the main poll loop."""
        self._running = True
        self._start_pruner_thread()
        self._consumer.subscribe(
            [self._topic],
            on_assign=self._on_assign,
            on_revoke=self._on_revoke,
            on_lost=self._on_lost,
        )

        logger.info(
            "slack-answerer consumer loop started on topic %s (max_concurrency=%d)", self._topic, self._max_concurrency
        )

        while self._running:
            try:
                self._check_and_update_pause_state()
                self._drain_commits()

                msg = self._consumer.poll(timeout=self._poll_timeout)
                if msg is None:
                    self._failing_since = None
                    continue

                if msg.error():
                    self._note_failure()
                    logger.warning("Consumer poll returned error: %s", error_code_name(msg.error()))
                    continue

                self._failing_since = None
                self._dispatch_message(msg)

            except Exception as exc:
                self._note_failure()
                logger.error("Unexpected error in answerer poll loop: %s", ErrorSanitizer.sanitize_message(exc))
                time.sleep(0.5)

    def request_stop(self) -> None:
        """Ask the poll loop to finish (safe from a signal handler); :meth:`stop` then drains and closes."""
        self._running = False
        self._prune_stop.set()

    def stop(self) -> None:
        """Signal shutdown, stop background pruning, drain in-flight tasks, and close consumer."""
        self._running = False
        self._prune_stop.set()
        if self._prune_thread is not None and self._prune_thread.is_alive():
            self._prune_thread.join(timeout=5.0)
        logger.info("Stopping slack-answerer consumer; draining in-flight tasks...")
        self._executor.shutdown(wait=True)
        self._drain_commits(asynchronous=False)
        try:
            self._consumer.close()
        except Exception as exc:
            logger.debug("Error closing consumer: %s", type(exc).__name__)

    def _start_pruner_thread(self) -> None:
        """Start the background lease-pruning thread when a pruner is configured."""
        if self._pruner is None:
            return
        self._prune_stop.clear()
        self._prune_thread = threading.Thread(
            target=self._run_pruner_loop,
            name="slack-answerer-pruner",
            daemon=True,
        )
        self._prune_thread.start()

    def _run_pruner_loop(self) -> None:
        """Periodically prune expired completed leases off the Kafka poll thread."""
        assert self._pruner is not None
        while not self._prune_stop.wait(timeout=self._prune_interval_seconds):
            try:
                self._pruner.prune_once()
            except Exception as exc:
                logger.debug("Background lease pruning encountered error: %s", ErrorSanitizer.sanitize_message(exc))

    def _note_failure(self) -> None:
        """Start the failure window if not already failing."""
        if self._failing_since is None:
            self._failing_since = self._clock.monotonic()

    def _dispatch_message(self, message: MessagePort) -> None:
        """Register message in offset tracker and submit to thread pool."""
        topic = str(message.topic() or self._topic)
        partition = int(message.partition() or 0)
        offset = int(message.offset() or 0)

        self._offset_tracker.register(topic=topic, partition=partition, offset=offset)

        def task() -> None:
            """Process one question record and enqueue the contiguous offset watermark when committable."""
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
        # Register callback outside self._lock: if future already completed, add_done_callback runs synchronously
        # on this thread and _on_task_done acquires self._lock.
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

    def _commit_offsets(self, *, offsets: Sequence[Any], asynchronous: bool) -> None:
        """Commit explicit offsets, logging (never raising) on failure so the poll loop keeps running."""
        try:
            self._consumer.commit(offsets=list(offsets), asynchronous=asynchronous)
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

        assigned = self._assigned_partitions
        if active_count >= self._max_concurrency and not self._is_paused:
            logger.debug("Concurrency cap reached (%d in flight); pausing consumption", active_count)
            self._is_paused = True
            if hasattr(self._consumer, "pause") and assigned:
                try:
                    self._consumer.pause(assigned)
                except Exception as exc:
                    logger.debug("Error pausing partitions: %s", type(exc).__name__)

        elif active_count < self._max_concurrency and self._is_paused:
            logger.debug("Concurrency slots freed (%d in flight); resuming consumption", active_count)
            self._is_paused = False
            if hasattr(self._consumer, "resume") and assigned:
                try:
                    self._consumer.resume(assigned)
                except Exception as exc:
                    logger.debug("Error resuming partitions: %s", type(exc).__name__)

    def _on_assign(self, _consumer: Any, partitions: list[TopicPartitionPort]) -> None:
        """Merge incrementally assigned partitions and re-pause if currently saturated."""
        logger.info("Partitions assigned: %s", partitions)
        reassigned: list[tuple[str, int]] = []
        for partition_obj in partitions:
            key = self._partition_key(partition_obj)
            self._assigned_by_key[key] = partition_obj
            if key in self._revoked:
                reassigned.append(key)
        if reassigned:
            self._offset_tracker.on_lost(partitions=reassigned)
            self._revoked.difference_update(reassigned)
        if self._is_paused and hasattr(self._consumer, "pause"):
            logger.info("Consumer currently paused at concurrency cap; re-pausing newly assigned partitions")
            try:
                self._consumer.pause(partitions)
            except Exception as exc:
                logger.debug("Error pausing newly assigned partitions: %s", type(exc).__name__)

    def _on_revoke(self, _consumer: Any, partitions: list[TopicPartitionPort]) -> None:
        """Commit contiguous completed offsets synchronously on revoke; unfinished records stay uncommitted."""
        logger.info("Partitions revoked: %s", partitions)
        self._drain_commits(asynchronous=False)
        formatted = [self._partition_key(p) for p in partitions]

        committable = self._offset_tracker.on_revoke(partitions=formatted)
        logger.info("Flushed completed offsets on revoke: %s", committable)
        if committable:
            self._commit_offsets(
                offsets=[TopicPartition(t, p, off + 1) for (t, p), off in committable.items()],
                asynchronous=False,
            )
        self._revoked.update(formatted)
        for key in formatted:
            self._assigned_by_key.pop(key, None)

    def _on_lost(self, _consumer: Any, partitions: list[TopicPartitionPort]) -> None:
        """Discard state on lost partitions without committing."""
        logger.warning("Partitions lost: %s", partitions)
        formatted = [self._partition_key(p) for p in partitions]
        self._offset_tracker.on_lost(partitions=formatted)
        self._revoked.update(formatted)
        for key in formatted:
            self._assigned_by_key.pop(key, None)

    @staticmethod
    def _partition_key(partition_obj: TopicPartitionPort) -> tuple[str, int]:
        """Return the ``(topic, partition)`` tuple key for a TopicPartition-like object."""
        return (str(partition_obj.topic), int(partition_obj.partition))
