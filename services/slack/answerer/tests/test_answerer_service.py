# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the SlackAnswererService consumer loop, concurrency cap, and rebalance callbacks."""

import json
import threading
import time
from concurrent.futures import Future
from typing import Any

import pytest

from slack_answerer.adapters.dlq_publisher import QuestionDLQPublisher
from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.application.answer_service import AnswerService
from slack_answerer.application.offset_tracker import PartitionOffsetTracker
from slack_answerer.application.pruning import LeasePruner
from slack_answerer.service import SlackAnswererService
from slack_common.ports import MessagePort
from slack_common.testing import FakeClock, FakeConsumer, FakeMessage, FakeProducer


class FakePartition:
    """Fake TopicPartition."""

    def __init__(self, topic: str, partition: int) -> None:
        self.topic = topic
        self.partition = partition


class PausableFakeConsumer(FakeConsumer):
    """Fake consumer that tracks pause and resume calls."""

    def __init__(self) -> None:
        super().__init__()
        self.paused_partitions: list[Any] = []
        self.resumed_partitions: list[Any] = []

    def pause(self, partitions: list[Any]) -> None:
        """Record paused partitions."""
        self.paused_partitions.extend(partitions)

    def resume(self, partitions: list[Any]) -> None:
        """Record resumed partitions."""
        self.resumed_partitions.extend(partitions)


class DummyVectorReader:
    def search(self, **kwargs: Any) -> list[Any]:
        del kwargs
        return []


class DummyQueryEmbedder:
    def embed(self, *, text: str) -> list[float]:
        del text
        return [0.1, 0.2]


class DummySlackClient:
    def add_reaction(self, **kwargs: Any) -> None:
        del kwargs

    def get_thread_context(self, **kwargs: Any) -> Any:
        del kwargs
        return None

    def post_reply(self, **kwargs: Any) -> str:
        del kwargs
        return "123.456"

    def has_correlated_reply(self, **kwargs: Any) -> bool:
        del kwargs
        return False

    def post_apology(self, **kwargs: Any) -> str:
        del kwargs
        return "123.457"


def test_concurrency_cap_pauses_and_resumes_consumption() -> None:
    consumer = PausableFakeConsumer()
    lease_port = InMemoryLeaseAdapter()
    dlq_publisher = QuestionDLQPublisher(producer=FakeProducer())

    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=lease_port,
        slack_client=DummySlackClient(),
        dlq_publisher=dlq_publisher,
        llm=lambda prompt: "Answer",
    )

    offset_tracker = PartitionOffsetTracker()
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        offset_tracker=offset_tracker,
        max_concurrency=2,
        poll_timeout=0.01,
    )

    p0 = FakePartition("slack.questions", 0)
    service._on_assign(consumer, [p0])

    # Simulate pause check when 2 tasks are in flight
    class DummyFuture:
        def add_done_callback(self, _cb: Any) -> None:
            pass

    f1: Any = DummyFuture()
    f2: Any = DummyFuture()
    with service._lock:
        service._in_flight.add(f1)
        service._in_flight.add(f2)

    service._check_and_update_pause_state()
    assert service._is_paused is True
    assert p0 in consumer.paused_partitions

    # Rebalance while paused re-pauses newly assigned partitions
    p1 = FakePartition("slack.questions", 1)
    service._on_assign(consumer, [p1])
    assert p1 in consumer.paused_partitions

    # Simulate tasks finishing -> resumes consumption
    with service._lock:
        service._in_flight.clear()

    service._check_and_update_pause_state()
    assert service._is_paused is False
    assert len(consumer.resumed_partitions) > 0


def test_on_revoke_and_on_lost_rebalance_callbacks() -> None:
    consumer = PausableFakeConsumer()
    lease_port = InMemoryLeaseAdapter()
    dlq_publisher = QuestionDLQPublisher(producer=FakeProducer())

    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=lease_port,
        slack_client=DummySlackClient(),
        dlq_publisher=dlq_publisher,
        llm=lambda prompt: "Answer",
    )

    offset_tracker = PartitionOffsetTracker()
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        offset_tracker=offset_tracker,
        max_concurrency=2,
    )

    p0 = FakePartition("slack.questions", 0)
    offset_tracker.register(topic="slack.questions", partition=0, offset=10)
    offset_tracker.mark_complete(topic="slack.questions", partition=0, offset=10)

    service._on_assign(consumer, [p0])
    service._on_revoke(consumer, [p0])

    # Partition removed from assigned
    assert p0 not in service._assigned_partitions

    # On lost callback
    p1 = FakePartition("slack.questions", 1)
    service._on_assign(consumer, [p1])
    service._on_lost(consumer, [p1])
    assert p1 not in service._assigned_partitions


def test_process_question_message_and_heartbeat_loop() -> None:
    consumer = PausableFakeConsumer()
    lease_port = InMemoryLeaseAdapter()
    dlq_publisher = QuestionDLQPublisher(producer=FakeProducer())

    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=lease_port,
        slack_client=DummySlackClient(),
        dlq_publisher=dlq_publisher,
        llm=lambda prompt: "Answer",
    )

    offset_tracker = PartitionOffsetTracker()
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        offset_tracker=offset_tracker,
        max_concurrency=2,
    )

    event_data = {
        "schema_version": 1,
        "team_id": "T1",
        "channel_id": "C0123ABC",
        "channel_type": "channel",
        "user_id": "U1",
        "message_ts": "100.0",
        "thread_ts": "100.0",
        "question_text": "What is the answer?",
    }
    msg = FakeMessage(
        topic_name="slack.questions",
        partition_number=0,
        offset_number=5,
        key_bytes=b"T1:C1:100.0",
        value_bytes=json.dumps(event_data).encode("utf-8"),
    )

    offset_tracker.register(topic="slack.questions", partition=0, offset=5)
    service._dispatch_message(msg)

    # Drain executor; workers only enqueue the watermark, the poll thread commits it
    service._executor.shutdown(wait=True)
    assert consumer.commits == []
    service._drain_commits()

    assert len(consumer.commits) == 1
    assert consumer.commits[0] == ("slack.questions", 0, 6)

    # Test start and stop
    assert service.is_alive()
    status = service()
    assert status.healthy is True


def test_answerer_service_poll_error_and_exception(caplog: pytest.LogCaptureFixture) -> None:
    class ErrorConsumer(PausableFakeConsumer):
        def __init__(self) -> None:
            super().__init__()
            self._call_count = 0

        def poll(self, timeout: float = -1) -> MessagePort | None:
            del timeout
            self._call_count += 1
            if self._call_count == 1:
                return FakeMessage(topic_name="slack.questions", kafka_error="partition EOF")
            if self._call_count == 2:
                raise RuntimeError(
                    "temporary poll failure postgresql://slack:secretpw@db:5432/slack"  # pragma: allowlist secret
                )
            service.request_stop()
            return None

    consumer = ErrorConsumer()
    lease_port = InMemoryLeaseAdapter()
    dlq_publisher = QuestionDLQPublisher(producer=FakeProducer())

    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=lease_port,
        slack_client=DummySlackClient(),
        dlq_publisher=dlq_publisher,
        llm=lambda prompt: "Answer",
    )

    offset_tracker = PartitionOffsetTracker()
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        offset_tracker=offset_tracker,
        poll_timeout=0.001,
    )

    with caplog.at_level("WARNING"):
        service.start()
    service.stop()

    assert consumer._call_count >= 3
    assert consumer.closed is True
    assert "secretpw" not in caplog.text


def _build_service(
    *, consumer: PausableFakeConsumer, producer: FakeProducer | None = None, max_concurrency: int = 4
) -> tuple[SlackAnswererService, PartitionOffsetTracker]:
    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=InMemoryLeaseAdapter(),
        slack_client=DummySlackClient(),
        dlq_publisher=QuestionDLQPublisher(producer=producer or FakeProducer()),
        llm=lambda prompt: "Answer",
    )
    tracker = PartitionOffsetTracker()
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        offset_tracker=tracker,
        max_concurrency=max_concurrency,
        poll_timeout=0.01,
    )
    return service, tracker


def _question(*, offset: int, partition: int = 0, value: bytes | None = None) -> FakeMessage:
    event = {
        "schema_version": 1,
        "team_id": "T1",
        "channel_id": "C0123ABC",
        "channel_type": "channel",
        "user_id": "U1",
        "message_ts": f"100.{offset}",
        "thread_ts": f"100.{offset}",
        "question_text": "What is the answer?",
    }
    return FakeMessage(
        topic_name="slack.questions",
        partition_number=partition,
        offset_number=offset,
        key_bytes=b"k",
        value_bytes=json.dumps(event).encode("utf-8") if value is None else value,
    )


def _wait_idle(service: SlackAnswererService) -> None:
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        with service._lock:
            if not service._in_flight:
                return
        time.sleep(0.005)
    raise AssertionError("workers did not finish")


class _GatedAnswerService:
    """Answer service whose per-offset completion a test releases explicitly."""

    def __init__(self) -> None:
        self.gates: dict[int, threading.Event] = {}
        self.started: dict[int, threading.Event] = {}

    def handle_question_record(self, *, message: MessagePort) -> bool:
        offset = int(message.offset() or 0)
        self.started[offset].set()
        assert self.gates[offset].wait(timeout=5.0)
        return True


def test_out_of_order_completion_commits_the_contiguous_watermark_plus_one_from_the_poll_thread() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer, max_concurrency=2)
    gated = _GatedAnswerService()
    gated.gates = {5: threading.Event(), 6: threading.Event()}
    gated.started = {5: threading.Event(), 6: threading.Event()}
    service._answer_service = gated  # type: ignore[assignment]

    service._dispatch_message(_question(offset=5))
    service._dispatch_message(_question(offset=6))
    assert gated.started[5].wait(timeout=5.0)
    assert gated.started[6].wait(timeout=5.0)

    # Offset 6 finishes first: nothing may be committed past the unfinished offset 5.
    gated.gates[6].set()
    time.sleep(0.05)
    service._drain_commits()
    assert consumer.commits == []

    # Offset 5 finishes: the watermark jumps over both, committing offset 6 + 1 in one call.
    gated.gates[5].set()
    _wait_idle(service)
    assert consumer.commits == []  # workers never commit; the poll thread does
    service._drain_commits()
    assert consumer.commits == [("slack.questions", 0, 7)]


def test_a_dead_letter_publication_failure_leaves_the_offset_uncommitted_and_blocks_later_offsets() -> None:
    consumer = PausableFakeConsumer()
    service, tracker = _build_service(consumer=consumer, producer=FakeProducer(mode="error"))

    service._dispatch_message(_question(offset=5, value=b"{not json"))
    _wait_idle(service)
    service._dispatch_message(_question(offset=6))
    _wait_idle(service)
    service._drain_commits()

    assert consumer.commits == []
    assert tracker.get_committable_offset(topic="slack.questions", partition=0) is None


def test_revoke_commits_completed_offsets_synchronously_and_leaves_unfinished_ones() -> None:
    consumer = PausableFakeConsumer()
    service, tracker = _build_service(consumer=consumer)
    p0 = FakePartition("slack.questions", 0)
    tracker.register(topic="slack.questions", partition=0, offset=10)
    tracker.mark_complete(topic="slack.questions", partition=0, offset=10)
    tracker.register(topic="slack.questions", partition=0, offset=11)  # still in flight

    service._on_assign(consumer, [p0])
    service._on_revoke(consumer, [p0])

    assert consumer.commits == [("slack.questions", 0, 11)]


def test_late_completions_for_a_revoked_partition_are_not_committed_until_it_is_reassigned() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer)
    p0 = FakePartition("slack.questions", 0)
    service._on_assign(consumer, [p0])
    service._on_revoke(consumer, [p0])

    service._pending_commits.put(("slack.questions", 0, 20))
    service._drain_commits()
    assert consumer.commits == []

    service._on_assign(consumer, [p0])
    service._pending_commits.put(("slack.questions", 0, 21))
    service._drain_commits()
    assert consumer.commits == [("slack.questions", 0, 22)]


def test_lost_partitions_are_never_committed() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer)
    p0 = FakePartition("slack.questions", 0)
    service._on_assign(consumer, [p0])
    service._on_lost(consumer, [p0])
    service._pending_commits.put(("slack.questions", 0, 3))
    service._drain_commits()
    assert consumer.commits == []


def test_a_failed_commit_is_logged_and_does_not_stop_the_poll_loop(caplog: pytest.LogCaptureFixture) -> None:
    consumer = PausableFakeConsumer()
    consumer.commit_error = RuntimeError("broker unreachable at secret-host:9092")
    service, _ = _build_service(consumer=consumer)
    service._pending_commits.put(("slack.questions", 0, 1))

    with caplog.at_level("DEBUG"):
        service._drain_commits()

    assert "secret-host" not in caplog.text
    assert "RuntimeError" in caplog.text


def test_stop_commits_what_finished_before_closing_the_consumer() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer)
    service._dispatch_message(_question(offset=0))

    service.stop()

    assert consumer.commits == [("slack.questions", 0, 1)]
    assert consumer.closed is True


def test_request_stop_ends_the_poll_loop_without_closing_the_consumer() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer)

    def poll(timeout: float = -1) -> MessagePort | None:
        del timeout
        service.request_stop()
        return None

    consumer.poll = poll  # type: ignore[method-assign]
    service.start()

    assert consumer.closed is False
    service.stop()
    assert consumer.closed is True


def test_fast_completing_future_before_add_done_callback_does_not_deadlock() -> None:
    """Regression test: a task finishing before ``add_done_callback`` must not deadlock ``self._lock``."""

    class ImmediateExecutor:
        def submit(self, fn: Any) -> Future[Any]:
            fut: Future[Any] = Future()
            fn()
            fut.set_result(None)
            return fut

        def shutdown(self, *, wait: bool = True) -> None:
            del wait

    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer)
    service._executor.shutdown(wait=True)
    service._executor = ImmediateExecutor()  # type: ignore[assignment]

    service._dispatch_message(_question(offset=1))

    with service._lock:
        assert len(service._in_flight) == 0
    service._drain_commits()
    assert consumer.commits == [("slack.questions", 0, 2)]


def test_cooperative_sticky_incremental_assign_and_tuple_keyed_revoke() -> None:
    consumer = PausableFakeConsumer()
    service, _ = _build_service(consumer=consumer, max_concurrency=1)

    p0 = FakePartition("slack.questions", 0)
    p1 = FakePartition("slack.questions", 1)
    service._on_assign(consumer, [p0])
    service._on_assign(consumer, [p1])

    assert len(service._assigned_partitions) == 2

    # Pause pauses BOTH incrementally assigned partitions
    dummy_future: Any = Future()
    with service._lock:
        service._in_flight.add(dummy_future)
    service._check_and_update_pause_state()
    assert {(p.topic, p.partition) for p in consumer.paused_partitions} == {
        ("slack.questions", 0),
        ("slack.questions", 1),
    }

    # Resume resumes BOTH partitions
    with service._lock:
        service._in_flight.clear()
    service._check_and_update_pause_state()
    assert {(p.topic, p.partition) for p in consumer.resumed_partitions} == {
        ("slack.questions", 0),
        ("slack.questions", 1),
    }

    # Revoking a distinct TopicPartition object matching (topic, partition) removes only p0
    service._on_revoke(consumer, [FakePartition("slack.questions", 0)])
    assert [(p.topic, p.partition) for p in service._assigned_partitions] == [("slack.questions", 1)]


def test_liveness_becomes_unhealthy_during_prolonged_poll_errors_and_pruner_runs_in_background() -> None:
    clock = FakeClock()
    pruned_event = threading.Event()

    class CountingPruner(LeasePruner):
        def prune_once(self, *, now: Any = None) -> int:
            del now
            pruned_event.set()
            return 0

    consumer = PausableFakeConsumer()
    calls = 0

    def poll(timeout: float = -1) -> MessagePort | None:
        nonlocal calls
        del timeout
        calls += 1
        if calls == 1:
            return FakeMessage(topic_name="slack.questions", kafka_error="broker error")
        # Wait for the background pruner thread to fire while the poll loop is still active.
        assert pruned_event.wait(timeout=2.0)
        clock.advance(70.0)
        service.request_stop()
        return FakeMessage(topic_name="slack.questions", kafka_error="broker error")

    consumer.poll = poll  # type: ignore[method-assign]
    answer_service = AnswerService(
        vector_reader=DummyVectorReader(),
        query_embedder=DummyQueryEmbedder(),
        lease_port=InMemoryLeaseAdapter(),
        slack_client=DummySlackClient(),
        dlq_publisher=QuestionDLQPublisher(producer=FakeProducer()),
        llm=lambda prompt: "Answer",
    )
    service = SlackAnswererService(
        consumer=consumer,
        answer_service=answer_service,
        pruner=CountingPruner(lease_port=InMemoryLeaseAdapter()),
        prune_interval_seconds=1.0,
        unhealthy_after_seconds=60.0,
        clock=clock,
        poll_timeout=0.001,
    )
    service._prune_interval_seconds = 0.01

    assert service.is_alive() is True
    service.start()
    assert pruned_event.wait(timeout=2.0)
    assert service.is_alive() is False
    assert service().healthy is False
    service.stop()
