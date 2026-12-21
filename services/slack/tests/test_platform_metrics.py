"""Task 6.2 and 6.3: every platform metric is exported by a local run of the services over their fakes."""

import json
import urllib.request
from collections.abc import Sequence
from typing import Any, ClassVar

import pytest
from confluent_kafka import KafkaException
from slack_sdk.errors import SlackApiError

from slack_answerer.adapters.dlq_publisher import QuestionDLQPublisher
from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.adapters.slack_client import SlackThreadClient
from slack_answerer.application.answer_service import AnswerService
from slack_answerer.domain.models import ReplyKind, RetrievedChunk, ThreadContext
from slack_bridge.testing import Harness as BridgeHarness
from slack_bridge.testing import live_envelope
from slack_common.health import HealthServer, HealthStatus
from slack_common.lag import LagMonitor, LagTarget
from slack_common.metric_names import (
    METRIC_BRIDGE_DELIVERY_FAILURES,
    METRIC_BRIDGE_PRODUCE_ERRORS,
    METRIC_BRIDGE_PRODUCE_LATENCY,
    METRIC_BRIDGE_RECONNECTS,
    METRIC_CONSUMER_LAG,
    METRIC_DEAD_LETTER_DEPTH,
    METRIC_HELP,
    METRIC_LAG_SAMPLE_ERRORS,
    METRIC_ROUTER_DELIVERY_FAILURES,
    METRIC_SLACK_429,
    METRIC_STAGE_DURATION,
    STAGES_ANSWERER,
    STAGES_REPLAY,
    STAGES_ROUTER,
)
from slack_common.metrics import MetricsRegistry
from slack_common.testing import FakeMessage, FakeProducer
from slack_kafka_contracts import ChannelTypeLookupError
from slack_replay.application.replay_service import IngestDLQReplayService
from slack_replay.application.supersession_scanner import SupersessionScanner
from slack_router.channel_type import ChannelTypeResolver
from slack_router.gap_fill import GapFillJob, GapFillSettings
from slack_router.service import BotIdentity
from slack_router.testing import BOT_ID, BOT_USER, TEAM, FakeSlack, Harness, message_event, question_serializer
from slack_router.testing import rate_limit_error as slack_rate_limit_error


class _Offsets:
    """Offsets of a single partition: 3 retained records on ``topic``, 1 committed by the group."""

    fail = False

    def partitions(self, *, topic: str) -> list[int]:
        if self.fail:
            raise KafkaException("broker unreachable")
        return [0]

    def watermarks(self, *, topic: str, partition: int) -> tuple[int, int]:
        return 0, 3

    def committed(self, *, topic: str, partition: int) -> int | None:
        return 1


class _Reader:
    def search(
        self, *, collection: str, channel_id: str, vector: Sequence[float], top_k: int = 5, min_score: float = 0.0
    ) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(
                pk="pk-1",
                channel_id=channel_id,
                message_ts="1700000000.000050",
                thread_ts="",
                content="excerpt",
                permalink="",
                score=0.9,
            )
        ]


class _Embedder:
    def embed(self, *, text: str) -> list[float]:
        return [0.1, 0.2]


class _Client:
    def add_reaction(self, *, channel_id: str, timestamp: str, name: str = "eyes") -> None:
        return None

    def get_thread_context(self, **kwargs: Any) -> ThreadContext:
        return ThreadContext(parent=None, replies=[], truncated=False)

    def post_reply(self, *, text: str, **kwargs: Any) -> str:
        return "1.1"

    def has_correlated_reply(self, **kwargs: Any) -> bool:
        return False


class _Llm:
    def generate(self, *, prompt: str, **kwargs: Any) -> str:
        return "answer"


def _answer_one(metrics: MetricsRegistry) -> None:
    service = AnswerService(
        vector_reader=_Reader(),
        query_embedder=_Embedder(),
        lease_port=InMemoryLeaseAdapter(),
        slack_client=_Client(),
        dlq_publisher=QuestionDLQPublisher(producer=FakeProducer()),
        llm=_Llm(),
        metrics=metrics,
    )
    payload = {
        "schema_version": 1,
        "team_id": "T1",
        "channel_id": "C1",
        "channel_type": "channel",
        "user_id": "U1",
        "message_ts": "1700000000.000100",
        "thread_ts": "1700000000.000100",
        "question_text": "what is it?",
    }
    message = FakeMessage(topic_name="slack.questions", value_bytes=json.dumps(payload).encode("utf-8"))
    assert service.handle_question_record(message=message) is True


def test_bridge_records_a_produce_latency_histogram_and_counts_reconnects() -> None:
    harness = BridgeHarness()
    harness.socket.connected = True
    harness.service.tick()
    harness.send(live_envelope())
    harness.clock.advance(0.2)  # the broker confirms 0.2 seconds after receipt
    harness.service.tick()
    count, total = harness.metrics.histogram(METRIC_BRIDGE_PRODUCE_LATENCY)
    assert count == 1
    assert total >= 0.0
    harness.socket.connected = False
    harness.service.tick()
    harness.socket.connected = True
    harness.service.tick()
    assert harness.metrics.value(METRIC_BRIDGE_RECONNECTS) == 1


def test_router_times_classify_deliver_and_commit() -> None:
    harness = Harness()
    harness.feed(message_event())
    harness.run()
    for stage in STAGES_ROUTER:
        count, _ = harness.metrics.histogram(METRIC_STAGE_DURATION, labels={"service": "router", "stage": stage})
        assert count == 1, stage


def test_answerer_times_every_stage_of_a_question() -> None:
    metrics = MetricsRegistry()
    _answer_one(metrics)
    for stage in STAGES_ANSWERER:
        count, _ = metrics.histogram(METRIC_STAGE_DURATION, labels={"service": "answerer", "stage": stage})
        assert count == 1, stage


def test_replay_times_the_scan_and_the_produce_stage() -> None:
    class NotSuperseded(SupersessionScanner):
        def __init__(self) -> None:
            super().__init__(scan_consumer=None)

        def is_superseded(self, **kwargs: Any) -> bool:
            return False

    metrics = MetricsRegistry()
    service = IngestDLQReplayService(producer=FakeProducer(), scanner=NotSuperseded(), metrics=metrics)
    message = FakeMessage(
        topic_name="docpipe.input.dlq",
        key_bytes=b"T1:C1:1.0",
        value_bytes=b"{}",
        header_list=[("x-source-topic", b"docpipe.input"), ("x-source-partition", b"0"), ("x-source-offset", b"4")],
    )
    assert service.handle_dlq_record(message=message) is True
    for stage in STAGES_REPLAY:
        count, _ = metrics.histogram(METRIC_STAGE_DURATION, labels={"service": "replay", "stage": stage})
        assert count == 1, stage


def test_a_slack_429_is_counted_by_component() -> None:
    # gap fill
    harness = Harness()
    slack = FakeSlack(clock=harness.clock)
    slack.history["C1"] = [{"type": "message", "user": "U1", "text": "hi", "ts": "1700000001.000100"}]
    slack.errors.append(slack_rate_limit_error(retry_after="1"))
    job = GapFillJob(
        settings=GapFillSettings(
            channels=("C1",),
            oldest="1600000000.000000",
            latest="1800000000.000000",
            input_topic="docpipe-input",
            requests_per_second=100.0,
        ),
        slack=slack,
        producer=FakeProducer(),
        serializer=question_serializer(),
        resolver=ChannelTypeResolver(slack=slack, metrics=harness.metrics, cache_size=5),
        bot=BotIdentity(user_id=BOT_USER, bot_id=BOT_ID, team_id=TEAM),
        clock=harness.clock,
        metrics=harness.metrics,
    )
    job.run()
    assert harness.metrics.value(METRIC_SLACK_429, labels={"component": "gap_fill"}) == 1
    # channel type lookup
    lookup = FakeSlack(clock=harness.clock)
    lookup.info_error = slack_rate_limit_error()
    resolver = ChannelTypeResolver(slack=lookup, metrics=harness.metrics, cache_size=5)
    with pytest.raises(ChannelTypeLookupError):
        resolver.resolve(channel_id="G123", envelope_channel_type="")
    assert harness.metrics.value(METRIC_SLACK_429, labels={"component": "channel_type"}) == 1
    # answerer client
    metrics = MetricsRegistry()

    class Response:
        status_code = 429
        headers: ClassVar[dict[str, str]] = {}

        def get(self, key: str, default: Any = None) -> Any:
            return "ratelimited" if key == "error" else default

    def limited() -> SlackApiError:
        return SlackApiError("ratelimited", Response())  # type: ignore[no-untyped-call]

    class Web:
        def conversations_replies(self, **kwargs: Any) -> Any:
            raise limited()

        def reactions_add(self, **kwargs: Any) -> Any:
            raise limited()

        def chat_postMessage(self, **kwargs: Any) -> Any:  # noqa: N802 - the SDK's method name
            raise limited()

    client = SlackThreadClient(client=Web(), metrics=metrics)
    client.add_reaction(channel_id="C1", timestamp="1.0")
    with pytest.raises(SlackApiError):
        client.has_correlated_reply(channel_id="C1", thread_ts="1.0", question_ts="2.0")
    client.get_thread_context(channel_id="C1", thread_ts="1.0", question_ts="2.0")
    with pytest.raises(SlackApiError):
        client.post_reply(channel_id="C1", thread_ts="1.0", text="x", question_ts="2.0", reply_kind=ReplyKind.ANSWER)
    assert metrics.value(METRIC_SLACK_429, labels={"component": "answerer"}) >= 4


def _scrape(metrics: MetricsRegistry) -> str:
    """Serve ``metrics`` the way a service does and read ``/metrics`` over HTTP like Prometheus would."""
    server = HealthServer(host="127.0.0.1", port=0, liveness=lambda: HealthStatus(healthy=True), metrics=metrics)
    server.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/metrics", timeout=5) as response:
            return str(response.read().decode("utf-8"))
    finally:
        server.stop()


def test_every_platform_metric_appears_on_the_metrics_endpoint_of_a_local_run() -> None:
    """A local run of each service over its fakes, scraped over HTTP; together they export every metric."""
    exported: set[str] = set()

    # bridge: produce latency and reconnects
    bridge = BridgeHarness()
    bridge.socket.connected = True
    bridge.service.tick()
    bridge.send(live_envelope())
    bridge.service.tick()
    bridge.socket.connected = False
    bridge.service.tick()
    bridge.socket.connected = True
    bridge.service.tick()
    bridge.producer.produce_error = BufferError("queue full")
    bridge.send(live_envelope(envelope_id="env-3"))
    bridge.producer.produce_error = None
    bridge.producer.mode = "error"
    bridge.send(live_envelope(envelope_id="env-2"))
    bridge.service.tick()
    text = _scrape(bridge.metrics)
    assert f"{METRIC_BRIDGE_PRODUCE_LATENCY}_count 1" in text
    assert f"{METRIC_BRIDGE_RECONNECTS} 1" in text
    assert f'{METRIC_BRIDGE_DELIVERY_FAILURES}{{error="_MSG_TIMED_OUT"}} 1' in text
    assert f'{METRIC_BRIDGE_PRODUCE_ERRORS}{{reason="BufferError"}} 1' in text
    exported |= _names(text)

    # router: stage durations, delivery failures, a Slack 429, and lag
    router = Harness()
    router.feed(message_event())
    router.run()
    router.producer.mode = "error"
    router.feed(message_event(ts="1700000001.000100"))
    router.run(polls=1)
    slack = FakeSlack(clock=router.clock)
    slack.info_error = slack_rate_limit_error()
    with pytest.raises(ChannelTypeLookupError):
        ChannelTypeResolver(slack=slack, metrics=router.metrics, cache_size=2).resolve(
            channel_id="G1", envelope_channel_type=""
        )
    LagMonitor(
        readers={"slack-router": _Offsets()},
        targets=[LagTarget("slack-router", "slack.raw")],
        dead_letter_topics=[],
        depth_reader=None,
        metrics=router.metrics,
    ).sample()
    text = _scrape(router.metrics)
    for stage in STAGES_ROUTER:
        assert f'{METRIC_STAGE_DURATION}_count{{service="router",stage="{stage}"}}' in text
    assert f'{METRIC_CONSUMER_LAG}{{group="slack-router",topic="slack.raw"}} 2' in text
    assert f'{METRIC_SLACK_429}{{component="channel_type"}} 1' in text
    assert f'{METRIC_ROUTER_DELIVERY_FAILURES}{{topic="docpipe-input"}} 1' in text
    exported |= _names(text)

    # answerer: stage durations
    answerer = MetricsRegistry()
    _answer_one(answerer)
    text = _scrape(answerer)
    for stage in STAGES_ANSWERER:
        assert f'{METRIC_STAGE_DURATION}_count{{service="answerer",stage="{stage}"}} 1' in text
    exported |= _names(text)

    # replay: dead-letter depth
    replay = MetricsRegistry()
    LagMonitor(
        readers={"slack-replay-consumer": _Offsets()},
        targets=[],
        dead_letter_topics=["docpipe.input.dlq"],
        depth_reader=_Offsets(),
        metrics=replay,
    ).sample()
    broken = _Offsets()
    broken.fail = True
    LagMonitor(
        readers={"slack-replay-consumer": broken},
        targets=[],
        dead_letter_topics=["docpipe.input.dlq"],
        depth_reader=broken,
        metrics=replay,
    ).sample()
    text = _scrape(replay)
    assert f'{METRIC_DEAD_LETTER_DEPTH}{{topic="docpipe.input.dlq"}} 3' in text
    assert f"{METRIC_LAG_SAMPLE_ERRORS} 1" in text
    exported |= _names(text)

    assert {METRIC_CONSUMER_LAG, METRIC_DEAD_LETTER_DEPTH, METRIC_SLACK_429, METRIC_STAGE_DURATION} <= exported
    assert exported >= set(METRIC_HELP)


def _names(text: str) -> set[str]:
    """Return the metric family names of an exposition text (``# TYPE`` lines)."""
    return {line.split()[2] for line in text.splitlines() if line.startswith("# TYPE ")}
