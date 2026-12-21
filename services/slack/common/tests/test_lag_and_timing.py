"""Task 6.2: histograms, stage timers, consumer lag and dead-letter depth, and Slack 429 counting."""

import threading
from types import SimpleNamespace
from typing import Any

import pytest
from confluent_kafka import KafkaException

from slack_common.lag import KafkaOffsetsReader, LagMonitor, LagSampler, LagTarget, build_lag_sampler
from slack_common.metric_names import (
    METRIC_CONSUMER_LAG,
    METRIC_DEAD_LETTER_DEPTH,
    METRIC_LAG_SAMPLE_ERRORS,
    METRIC_SLACK_429,
    METRIC_STAGE_DURATION,
)
from slack_common.metrics import MetricsRegistry
from slack_common.settings import KafkaSettings
from slack_common.slack_errors import count_rate_limit, is_rate_limited
from slack_common.testing import FakeClock
from slack_common.timing import stage_timer


class FakeOffsets:
    """An :class:`OffsetsPort` over scripted partitions: ``{topic: {partition: (low, high)}}``."""

    def __init__(self, *, marks: dict[str, dict[int, tuple[int, int]]], committed: dict[tuple[str, int], int]) -> None:
        self.marks = marks
        self.offsets = committed
        self.error: BaseException | None = None

    def partitions(self, *, topic: str) -> list[int]:
        if self.error is not None:
            raise self.error
        return sorted(self.marks.get(topic, {}))

    def watermarks(self, *, topic: str, partition: int) -> tuple[int, int]:
        return self.marks[topic][partition]

    def committed(self, *, topic: str, partition: int) -> int | None:
        return self.offsets.get((topic, partition))


def test_histogram_renders_cumulative_buckets_sum_and_count() -> None:
    metrics = MetricsRegistry()
    metrics.describe(name="slack_h_seconds", text="a histogram")
    metrics.observe("slack_h_seconds", value=0.01, labels={"stage": "a"}, buckets=(0.1, 1.0))
    metrics.observe("slack_h_seconds", value=0.5, labels={"stage": "a"}, buckets=(0.1, 1.0))
    metrics.observe("slack_h_seconds", value=5.0, labels={"stage": "a"}, buckets=(0.1, 1.0))
    metrics.observe("slack_plain_seconds", value=2.0, buckets=(1.0,))
    text = metrics.render()
    assert "# HELP slack_h_seconds a histogram" in text
    assert "# TYPE slack_h_seconds histogram" in text
    assert 'slack_h_seconds_bucket{stage="a",le="0.1"} 1' in text
    assert 'slack_h_seconds_bucket{stage="a",le="1"} 2' in text
    assert 'slack_h_seconds_bucket{stage="a",le="+Inf"} 3' in text
    assert 'slack_h_seconds_sum{stage="a"} 5.51' in text
    assert 'slack_h_seconds_count{stage="a"} 3' in text
    assert 'slack_plain_seconds_bucket{le="1"} 0' in text
    assert "slack_plain_seconds_count 1" in text
    count, total = metrics.histogram("slack_h_seconds", labels={"stage": "a"})
    assert count == 3
    assert total == pytest.approx(5.51)
    assert metrics.histogram("slack_missing") == (0, 0.0)
    assert {"slack_h_seconds", "slack_plain_seconds"} <= metrics.names()


def test_stage_timer_records_the_elapsed_seconds_even_when_the_block_raises() -> None:
    metrics = MetricsRegistry()
    clock = FakeClock()
    with stage_timer(metrics=metrics, service="router", stage="deliver", clock=clock):
        clock.advance(0.5)

    def failing() -> None:
        with stage_timer(metrics=metrics, service="router", stage="deliver", clock=clock):
            clock.advance(1.5)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        failing()
    count, total = metrics.histogram(METRIC_STAGE_DURATION, labels={"service": "router", "stage": "deliver"})
    assert count == 2
    assert total == pytest.approx(2.0)


def test_stage_timer_defaults_to_the_system_clock() -> None:
    metrics = MetricsRegistry()
    with stage_timer(metrics=metrics, service="replay", stage="scan"):
        pass
    assert metrics.histogram(METRIC_STAGE_DURATION, labels={"service": "replay", "stage": "scan"})[0] == 1


def test_lag_is_summed_per_group_and_topic_and_counts_from_the_low_watermark_without_a_commit() -> None:
    reader = FakeOffsets(
        marks={"slack.raw": {0: (0, 10), 1: (5, 20)}, "slack.questions": {0: (0, 4)}},
        committed={("slack.raw", 0): 7, ("slack.raw", 1): 3},  # partition 1's commit is below the low watermark
    )
    other = FakeOffsets(marks={"slack.questions": {0: (0, 4)}}, committed={})  # nothing committed yet
    metrics = MetricsRegistry()
    monitor = LagMonitor(
        readers={"slack-router": reader, "slack-answerer": other},
        targets=[LagTarget("slack-router", "slack.raw"), LagTarget("slack-answerer", "slack.questions")],
        dead_letter_topics=[],
        depth_reader=None,
        metrics=metrics,
    )
    assert monitor.sample() is True
    assert metrics.value(METRIC_CONSUMER_LAG, labels={"group": "slack-router", "topic": "slack.raw"}) == 3 + 15
    assert metrics.value(METRIC_CONSUMER_LAG, labels={"group": "slack-answerer", "topic": "slack.questions"}) == 4
    reader.offsets[("slack.raw", 0)] = 10
    reader.offsets[("slack.raw", 1)] = 20
    monitor.sample()
    assert metrics.value(METRIC_CONSUMER_LAG, labels={"group": "slack-router", "topic": "slack.raw"}) == 0


def test_dead_letter_depth_is_the_retained_record_count() -> None:
    reader = FakeOffsets(marks={"docpipe.input.dlq": {0: (2, 9), 1: (0, 3)}}, committed={})
    metrics = MetricsRegistry()
    monitor = LagMonitor(
        readers={"g": reader},
        targets=[],
        dead_letter_topics=["docpipe.input.dlq", "slack.questions.dlq"],  # the second topic does not exist yet
        depth_reader=reader,
        metrics=metrics,
    )
    assert monitor.sample() is True
    assert metrics.value(METRIC_DEAD_LETTER_DEPTH, labels={"topic": "docpipe.input.dlq"}) == 7 + 3
    assert metrics.value(METRIC_DEAD_LETTER_DEPTH, labels={"topic": "slack.questions.dlq"}) == 0


def test_a_failed_sample_is_counted_and_keeps_the_last_gauge_value() -> None:
    reader = FakeOffsets(marks={"t": {0: (0, 5)}}, committed={})
    metrics = MetricsRegistry()
    monitor = LagMonitor(
        readers={"g": reader},
        targets=[LagTarget("g", "t")],
        dead_letter_topics=["t"],
        depth_reader=reader,
        metrics=metrics,
    )
    assert monitor.sample() is True
    reader.error = KafkaException("broker down")
    assert monitor.sample() is False
    assert metrics.value(METRIC_LAG_SAMPLE_ERRORS) == 2  # the lag query and the depth query both failed
    assert metrics.value(METRIC_CONSUMER_LAG, labels={"group": "g", "topic": "t"}) == 5


def test_depth_needs_a_reader() -> None:
    with pytest.raises(ValueError, match="depth_reader"):
        LagMonitor(readers={}, targets=[], dead_letter_topics=["x"], depth_reader=None, metrics=MetricsRegistry())


def test_the_sampler_samples_immediately_and_stops_promptly() -> None:
    sampled = threading.Event()

    class Counting:
        calls = 0

        def sample(self) -> bool:
            Counting.calls += 1
            sampled.set()
            return True

    sampler = LagSampler(monitor=Counting(), interval_seconds=3600)  # type: ignore[arg-type]
    sampler.start()
    assert sampled.wait(5)
    sampler.stop()
    assert Counting.calls == 1


def test_kafka_offsets_reader_maps_the_client_calls() -> None:
    topic_metadata = SimpleNamespace(error=None, partitions={1: object(), 0: object()})
    committed: list[Any] = [SimpleNamespace(offset=-1001)]

    class Client:
        def __init__(self) -> None:
            self.closed = False

        def list_topics(self, *, topic: str, timeout: float) -> Any:
            return SimpleNamespace(topics={"t": topic_metadata})

        def get_watermark_offsets(self, partition: Any, *, timeout: float, cached: bool) -> tuple[int, int]:
            assert partition.topic == "t"
            assert cached is False
            return 2, 9

        def committed(self, partitions: list[Any], *, timeout: float) -> list[Any]:
            return committed

        def close(self) -> None:
            self.closed = True

    client = Client()
    reader = KafkaOffsetsReader(consumer=client)
    assert reader.partitions(topic="t") == [0, 1]
    assert reader.partitions(topic="missing") == []
    assert reader.watermarks(topic="t", partition=0) == (2, 9)
    assert reader.committed(topic="t", partition=0) is None
    committed[0] = SimpleNamespace(offset=6)
    assert reader.committed(topic="t", partition=0) == 6
    topic_metadata.error = object()
    assert reader.partitions(topic="t") == []
    reader.close()
    assert client.closed is True


def test_build_lag_sampler_is_off_at_zero_and_builds_metadata_consumers_otherwise() -> None:
    kafka = KafkaSettings(bootstrap_servers="127.0.0.1:1")
    targets = [LagTarget("slack-router", "slack.raw")]
    kwargs: dict[str, Any] = {
        "kafka": kafka,
        "targets": targets,
        "dead_letter_topics": [],
        "metrics": MetricsRegistry(),
        "client_id": "slack-router",
    }
    assert build_lag_sampler(interval_seconds=0, **kwargs) is None
    assert build_lag_sampler(interval_seconds=15, **{**kwargs, "targets": []}) is None
    sampler = build_lag_sampler(interval_seconds=15, **kwargs)
    assert isinstance(sampler, LagSampler)  # nothing connects until started
    sampler.stop()


def test_rate_limit_detection_and_counting() -> None:
    limited = SimpleNamespace(response=SimpleNamespace(status_code=429))
    other = SimpleNamespace(response=SimpleNamespace(status_code=500))
    assert is_rate_limited(limited)  # type: ignore[arg-type]
    assert not is_rate_limited(other)  # type: ignore[arg-type]
    assert not is_rate_limited(RuntimeError("no response"))
    metrics = MetricsRegistry()
    count_rate_limit(metrics=metrics, component="gap_fill")
    count_rate_limit(metrics=metrics, component="gap_fill")
    assert metrics.value(METRIC_SLACK_429, labels={"component": "gap_fill"}) == 2
