# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for dead-letter replay consumer service and supersession scanner."""

from collections.abc import Sequence
from typing import Any

from slack_common.metrics import MetricsRegistry
from slack_common.ports import MessagePort
from slack_common.testing import FakeClock, FakeConsumer, FakeMessage, FakeProducer
from slack_replay.application.replay_service import (
    METRIC_REPLAY_SKIPPED,
    METRIC_REPLAY_SUCCESS,
    METRIC_UNREPLAYED_DELETES,
    IngestDLQReplayService,
)
from slack_replay.application.supersession_scanner import SupersessionScanner
from slack_replay.domain.models import DLQRecordCoordinates
from slack_replay.service import SlackReplayConsumerService


class FakeScanConsumer:
    """Fake consumer simulating supersession scanning over a partition."""

    def __init__(self, messages: Sequence[MessagePort] | None = None) -> None:
        """Initialize with messages."""
        self._messages: list[MessagePort] = list(messages or [])
        self._index = 0
        self.assigned: list[Any] = []
        self.seeked: list[Any] = []

    def assign(self, partitions: list[Any]) -> None:
        """Record partition assignment."""
        self.assigned = partitions

    def seek(self, partition: Any) -> None:
        """Record seek."""
        self.seeked.append(partition)

    def poll(self, timeout: float = 0.1) -> MessagePort | None:
        """Return next message or None."""
        if self._index < len(self._messages):
            msg = self._messages[self._index]
            self._index += 1
            return msg
        return None


def test_dlq_record_coordinates_creation() -> None:
    """Test DLQRecordCoordinates dataclass attributes."""
    coords = DLQRecordCoordinates(
        topic="docpipe.input.dlq",
        partition=0,
        offset=10,
        key="team_1:chan_1:ts_1",
        source_topic="docpipe.input",
        source_partition=0,
        source_offset=5,
        replay_count=1,
        is_placeholder=False,
        is_delete=False,
        original_routing_key="slack.ingest",
        error_class="ValueError",
        error_message="bad payload",
    )
    assert coords.topic == "docpipe.input.dlq"
    assert coords.replay_count == 1
    assert not coords.is_placeholder
    assert not coords.is_delete


def test_supersession_scanner_no_consumer() -> None:
    """When consumer is None, supersession scanner returns False."""
    scanner = SupersessionScanner(scan_consumer=None)
    assert not scanner.is_superseded(
        input_topic="docpipe.input",
        partition=0,
        from_offset=10,
        target_key=b"team_1:chan_1:ts_1",
    )


def test_supersession_scanner_finds_matching_key() -> None:
    """Scanner detects matching key and aborts early."""
    messages = [
        FakeMessage(
            topic_name="docpipe.input", partition_number=0, offset_number=10, key_bytes=b"other_key", value_bytes=b"val"
        ),
        FakeMessage(
            topic_name="docpipe.input",
            partition_number=0,
            offset_number=11,
            key_bytes=b"target_key",
            value_bytes=b"val",
        ),
        FakeMessage(
            topic_name="docpipe.input",
            partition_number=0,
            offset_number=12,
            key_bytes=b"target_key",
            value_bytes=b"val2",
        ),
    ]
    scan_consumer = FakeScanConsumer(messages=messages)
    scanner = SupersessionScanner(scan_consumer=scan_consumer)  # type: ignore[arg-type]

    is_super = scanner.is_superseded(
        input_topic="docpipe.input",
        partition=0,
        from_offset=10,
        target_key=b"target_key",
    )
    assert is_super is True
    # Verify it stopped after encountering message 11 (2 polled messages)
    assert scan_consumer._index == 2


def test_supersession_scanner_not_found() -> None:
    """Scanner returns False when no newer matching record exists."""
    messages = [
        FakeMessage(
            topic_name="docpipe.input",
            partition_number=0,
            offset_number=10,
            key_bytes=b"other_key_1",
            value_bytes=b"val",
        ),
        FakeMessage(
            topic_name="docpipe.input",
            partition_number=0,
            offset_number=11,
            key_bytes=b"other_key_2",
            value_bytes=b"val",
        ),
    ]
    scan_consumer = FakeScanConsumer(messages=messages)
    scanner = SupersessionScanner(scan_consumer=scan_consumer)  # type: ignore[arg-type]

    is_super = scanner.is_superseded(
        input_topic="docpipe.input",
        partition=0,
        from_offset=10,
        target_key=b"target_key",
    )
    assert is_super is False


def test_supersession_scanner_time_budget_fails_closed() -> None:
    """Scanner fails closed (returns True) when time budget is exceeded."""
    clock_time = [0.0]

    def time_fn() -> float:
        clock_time[0] += 5.0
        return clock_time[0]

    messages = [
        FakeMessage(
            topic_name="docpipe.input", partition_number=0, offset_number=10, key_bytes=b"other_1", value_bytes=b"val"
        ),
        FakeMessage(
            topic_name="docpipe.input", partition_number=0, offset_number=11, key_bytes=b"other_2", value_bytes=b"val"
        ),
        FakeMessage(
            topic_name="docpipe.input", partition_number=0, offset_number=12, key_bytes=b"other_3", value_bytes=b"val"
        ),
    ]
    scan_consumer = FakeScanConsumer(messages=messages)
    scanner = SupersessionScanner(
        scan_consumer=scan_consumer,  # type: ignore[arg-type]
        max_scan_seconds=8.0,
        time_fn=time_fn,
    )

    is_super = scanner.is_superseded(
        input_topic="docpipe.input",
        partition=0,
        from_offset=10,
        target_key=b"target_key",
    )
    assert is_super is True


def test_replay_service_skips_placeholder_record() -> None:
    """Replay service skips placeholder records and commits offset."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)
    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=100,
        key_bytes=b"key1",
        value_bytes=b"placeholder",
        header_list=[("x-dlq-placeholder", b"true"), ("x-original-routing-key", b"slack.ingest")],
    )

    should_commit = service.handle_dlq_record(message=msg)
    assert should_commit is True
    assert len(producer.records) == 0
    assert metrics.value(METRIC_REPLAY_SKIPPED, labels={"reason": "placeholder"}) == 1.0


def test_replay_service_skips_max_replays_reached() -> None:
    """Replay service skips records that reached max replays."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)
    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
        max_replays=3,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=100,
        key_bytes=b"key1",
        value_bytes=b"content",
        header_list=[("x-replay-count", b"3")],
    )

    should_commit = service.handle_dlq_record(message=msg)
    assert should_commit is True
    assert len(producer.records) == 0
    assert metrics.value(METRIC_REPLAY_SKIPPED, labels={"reason": "max_replays"}) == 1.0


def test_replay_service_skips_superseded_record() -> None:
    """Replay service skips superseded records."""
    producer = FakeProducer()
    metrics = MetricsRegistry()

    # Scanner reports superseded
    messages = [
        FakeMessage(
            topic_name="docpipe.input", partition_number=0, offset_number=51, key_bytes=b"key1", value_bytes=b"newer"
        )
    ]
    scan_consumer = FakeScanConsumer(messages=messages)
    scanner = SupersessionScanner(scan_consumer=scan_consumer)  # type: ignore[arg-type]

    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=100,
        key_bytes=b"key1",
        value_bytes=b"old_content",
        header_list=[("x-source-topic", b"docpipe.input"), ("x-source-partition", b"0"), ("x-source-offset", b"50")],
    )

    should_commit = service.handle_dlq_record(message=msg)
    assert should_commit is True
    assert len(producer.records) == 0
    assert metrics.value(METRIC_REPLAY_SKIPPED, labels={"reason": "superseded"}) == 1.0


def test_replay_service_replays_eligible_record() -> None:
    """Replay service produces eligible record to input topic with incremented replay count."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    clock = FakeClock()
    scanner = SupersessionScanner(scan_consumer=None)

    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
        clock=clock,
        input_topic="docpipe.input",
        max_replays=3,
        rate_per_second=10.0,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=100,
        key_bytes=b"T1:C1:123.456",
        value_bytes=b'{"text": "replayed event"}',
        header_list=[("x-source-topic", b"docpipe.input"), ("x-source-partition", b"0"), ("x-source-offset", b"50")],
    )

    should_commit = service.handle_dlq_record(message=msg)
    assert should_commit is True
    assert len(producer.records) == 1

    produced_msg = producer.records[0]
    assert produced_msg.topic == "docpipe.input"
    assert produced_msg.key == b"T1:C1:123.456"
    assert produced_msg.value == b'{"text": "replayed event"}'

    headers_dict = dict(produced_msg.headers)
    assert headers_dict["x-replay-count"] == b"1"
    assert metrics.value(METRIC_REPLAY_SUCCESS) == 1.0


def test_replay_service_unreplayed_deletes_gauge() -> None:
    """Replay service tracks unreplayed deletes metric and decrements on completion."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)

    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=100,
        key_bytes=b"T1:C1:123.456",
        value_bytes=b'{"operation": "delete"}',
        header_list=[("x-original-routing-key", b"slack.delete")],
    )

    # When processed, unreplayed delete increments and then decrements back to 0
    should_commit = service.handle_dlq_record(message=msg)
    assert should_commit is True
    assert metrics.value(METRIC_UNREPLAYED_DELETES) == 0.0


def test_replay_service_pacing() -> None:
    """Replay service paces production between records."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    clock = FakeClock()
    scanner = SupersessionScanner(scan_consumer=None)

    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
        clock=clock,
        rate_per_second=2.0,  # interval = 0.5s
    )

    msg1 = FakeMessage(
        topic_name="docpipe.input.dlq", partition_number=0, offset_number=1, key_bytes=b"k1", value_bytes=b"v1"
    )
    msg2 = FakeMessage(
        topic_name="docpipe.input.dlq", partition_number=0, offset_number=2, key_bytes=b"k2", value_bytes=b"v2"
    )

    service.handle_dlq_record(message=msg1)
    service.handle_dlq_record(message=msg2)

    # Clock slept for interval
    assert sum(clock.sleeps) >= 0.5


def test_replay_consumer_service_loop() -> None:
    """SlackReplayConsumerService consumes DLQ messages and commits."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)

    replay_service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    consumer = FakeConsumer()
    consumer.add(
        FakeMessage(
            topic_name="docpipe.input.dlq", partition_number=0, offset_number=10, key_bytes=b"k1", value_bytes=b"v1"
        )
    )

    service = SlackReplayConsumerService(
        consumer=consumer,
        replay_service=replay_service,
        dlq_topic="docpipe.input.dlq",
    )

    assert service.is_alive()
    status = service()
    assert status.healthy is True

    # Pre-stop after starting
    service._running = True
    service._consumer.subscribe([service._dlq_topic])
    msg = service._consumer.poll()
    if msg:
        should_commit = service._replay_service.handle_dlq_record(message=msg)
        if should_commit:
            service._consumer.commit(message=msg)
    service.stop()

    assert len(producer.records) == 1
    assert len(consumer.commits) == 1


def test_replay_consumer_service_poll_error_and_exception() -> None:
    """Test replay consumer loop handling poll error and unexpected exception."""
    producer = FakeProducer()
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)

    replay_service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    class ErrorConsumer(FakeConsumer):
        def __init__(self) -> None:
            super().__init__()
            self._call_count = 0

        def poll(self, timeout: float = -1) -> MessagePort | None:
            self._call_count += 1
            if self._call_count == 1:
                return FakeMessage(topic_name="docpipe.input.dlq", kafka_error="partition EOF")
            if self._call_count == 2:
                raise RuntimeError("temporary poll failure")
            return None

    consumer = ErrorConsumer()
    service = SlackReplayConsumerService(
        consumer=consumer,
        replay_service=replay_service,
        poll_timeout=0.001,
    )

    # Run for 2 iterations in start()
    import threading

    def stop_later() -> None:
        import time

        time.sleep(0.05)
        service.stop()

    t = threading.Thread(target=stop_later)
    t.start()
    service.start()
    t.join()


def test_replay_service_production_error_does_not_commit() -> None:
    """When producer fails or delivery fails, handle_dlq_record returns False."""
    producer = FakeProducer(mode="error")
    metrics = MetricsRegistry()
    scanner = SupersessionScanner(scan_consumer=None)

    service = IngestDLQReplayService(
        producer=producer,
        scanner=scanner,
        metrics=metrics,
    )

    msg = FakeMessage(
        topic_name="docpipe.input.dlq", partition_number=0, offset_number=10, key_bytes=b"k1", value_bytes=b"v1"
    )
    assert service.handle_dlq_record(message=msg) is False

    # Also test producer raising directly
    producer.produce_error = RuntimeError("Kafka buffer full")
    assert service.handle_dlq_record(message=msg) is False


def _build_replay_loop(
    *, producer: FakeProducer, consumer: FakeConsumer
) -> tuple[SlackReplayConsumerService, IngestDLQReplayService, MetricsRegistry]:
    metrics = MetricsRegistry()
    replay_service = IngestDLQReplayService(
        producer=producer,
        scanner=SupersessionScanner(scan_consumer=None),
        metrics=metrics,
        clock=FakeClock(),
    )
    service = SlackReplayConsumerService(
        consumer=consumer,
        replay_service=replay_service,
        dlq_topic="docpipe.input.dlq",
        poll_timeout=0.001,
        retry_backoff_seconds=0.0,
    )
    return service, replay_service, metrics


def _dlq_record(*, offset: int, headers: list[tuple[str, bytes]] | None = None, value: bytes = b"v") -> FakeMessage:
    return FakeMessage(
        topic_name="docpipe.input.dlq",
        partition_number=0,
        offset_number=offset,
        key_bytes=b"k",
        value_bytes=value,
        header_list=headers or [],
    )


def test_a_failed_delivery_rewinds_the_consumer_so_the_record_is_read_again_and_never_skipped() -> None:
    producer = FakeProducer(mode="error")
    consumer = FakeConsumer()
    consumer.add(_dlq_record(offset=10))
    consumer.add(_dlq_record(offset=11))
    service, _, _ = _build_replay_loop(producer=producer, consumer=consumer)

    original_poll = consumer.poll

    def poll(timeout: float = -1) -> MessagePort | None:
        if consumer.seeks and producer.mode == "error":
            producer.mode = "success"  # the broker recovers after the first failure
        if len(consumer.commits) == 2:
            service.request_stop()
            return None
        return original_poll(timeout)

    consumer.poll = poll  # type: ignore[method-assign]
    service.start()

    assert consumer.seeks == [("docpipe.input.dlq", 0, 10)]
    # Offset 10 is committed only after it was produced; offset 11 never overtakes it.
    assert consumer.commits == [("docpipe.input.dlq", 0, 11), ("docpipe.input.dlq", 0, 12)]
    assert len(producer.records) == 3


def test_an_unexpected_error_while_handling_a_record_rewinds_instead_of_skipping_it() -> None:
    consumer = FakeConsumer()
    consumer.add(_dlq_record(offset=7))
    service, replay_service, _ = _build_replay_loop(producer=FakeProducer(), consumer=consumer)
    real_handle = replay_service.handle_dlq_record
    calls: list[int] = []

    def flaky(*, message: MessagePort) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("scanner exploded")
        return real_handle(message=message)

    replay_service.handle_dlq_record = flaky  # type: ignore[method-assign]
    original_poll = consumer.poll

    def poll(timeout: float = -1) -> MessagePort | None:
        if consumer.commits:
            service.request_stop()
            return None
        return original_poll(timeout)

    consumer.poll = poll  # type: ignore[method-assign]
    service.start()

    assert consumer.seeks == [("docpipe.input.dlq", 0, 7)]
    assert consumer.commits == [("docpipe.input.dlq", 0, 8)]


def test_a_failing_seek_is_logged_and_the_loop_keeps_running() -> None:
    consumer = FakeConsumer()
    consumer.add(_dlq_record(offset=1))

    def broken_seek(partition: Any) -> None:
        raise RuntimeError("seek failed")

    consumer.seek = broken_seek  # type: ignore[method-assign]
    service, _, _ = _build_replay_loop(producer=FakeProducer(mode="error"), consumer=consumer)
    original_poll = consumer.poll
    polls: list[int] = []

    def poll(timeout: float = -1) -> MessagePort | None:
        polls.append(1)
        if len(polls) > 2:
            service.request_stop()
            return None
        return original_poll(timeout)

    consumer.poll = poll  # type: ignore[method-assign]
    service.start()

    assert consumer.commits == []


def test_a_flush_timeout_is_not_a_confirmed_replay() -> None:
    producer = FakeProducer(mode="hold")
    _, replay_service, metrics = _build_replay_loop(producer=producer, consumer=FakeConsumer())

    assert replay_service.handle_dlq_record(message=_dlq_record(offset=3)) is False
    assert metrics.value(METRIC_REPLAY_SUCCESS) == 0.0


def _delete_record(*, offset: int, headers: list[tuple[str, bytes]] | None = None) -> FakeMessage:
    return _dlq_record(
        offset=offset,
        headers=[("x-original-routing-key", b"slack.delete"), *(headers or [])],
        value=b'{"operation": "delete"}',
    )


def test_unreplayed_deletes_gauge_counts_a_retried_delete_once_and_clears_it_when_replayed() -> None:
    producer = FakeProducer(mode="error")
    _, replay_service, metrics = _build_replay_loop(producer=producer, consumer=FakeConsumer())
    record = _delete_record(offset=5)

    assert replay_service.handle_dlq_record(message=record) is False
    assert replay_service.handle_dlq_record(message=record) is False
    assert replay_service.handle_dlq_record(message=record) is False
    assert metrics.value(METRIC_UNREPLAYED_DELETES) == 1.0

    producer.mode = "success"
    assert replay_service.handle_dlq_record(message=record) is True
    assert metrics.value(METRIC_UNREPLAYED_DELETES) == 0.0


def test_a_delete_that_stops_at_max_replays_stays_counted_as_unreplayed() -> None:
    _, replay_service, metrics = _build_replay_loop(producer=FakeProducer(), consumer=FakeConsumer())
    record = _delete_record(offset=9, headers=[("x-replay-count", b"3")])

    assert replay_service.handle_dlq_record(message=record) is True

    assert metrics.value(METRIC_UNREPLAYED_DELETES) == 1.0
    assert metrics.value(METRIC_REPLAY_SKIPPED, labels={"reason": "max_replays"}) == 1.0


def test_malformed_integer_headers_do_not_crash_the_replay() -> None:
    producer = FakeProducer()
    _, replay_service, _ = _build_replay_loop(producer=producer, consumer=FakeConsumer())
    record = _dlq_record(
        offset=2,
        headers=[
            ("x-source-partition", b"not-a-number"),
            ("x-source-offset", b"-4"),
            ("x-replay-count", b"1.5"),
        ],
    )

    assert replay_service.handle_dlq_record(message=record) is True
    assert producer.records[0].header_map()["x-replay-count"] == "1"
