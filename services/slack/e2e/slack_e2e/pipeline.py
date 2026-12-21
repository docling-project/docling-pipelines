# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The services wired together for the end-to-end cases: real Kafka, real Schema Registry, real services.

``Pipeline`` runs, in this process and on threads, the bridge (over a fake Socket Mode connection), the router, the
answerer and the replay consumer exactly as their ``cli`` modules wire them, plus the real docpipe Kafka listener. The
Slack Web API is the HTTP ``FakeSlack``; the vector store is Milvus Lite. Everything between the services is a real
Kafka topic with a real Schema Registry subject, so wire formats, keys, headers, consumer groups and commit behaviour
are the production ones.
"""

import copy
import dataclasses
import json
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from confluent_kafka import Consumer, ConsumerGroupTopicPartitions, KafkaException, TopicPartition
from confluent_kafka.admin import AdminClient
from confluent_kafka.schema_registry import Schema, SchemaRegistryClient
from pymilvus import MilvusClient  # type: ignore[import-untyped]
from slack_sdk.web import WebClient

from slack_answerer.adapters.dlq_publisher import QuestionDLQPublisher
from slack_answerer.adapters.flow_resolver import DocpipeApiFlowResolver
from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.adapters.milvus_reader import MilvusVectorReadAdapter
from slack_answerer.adapters.slack_client import SlackThreadClient
from slack_answerer.application.answer_service import AnswerService
from slack_answerer.application.embedding_cache import EmbeddingClientCache
from slack_answerer.cli import build_kafka_consumer as build_answerer_consumer
from slack_answerer.cli import build_kafka_producer as build_answerer_producer
from slack_answerer.domain.ports import QuestionLeasePort
from slack_answerer.service import SlackAnswererService
from slack_answerer.settings import AnswererSettings
from slack_bridge.cli import build_kafka_producer as build_bridge_producer
from slack_bridge.cli import build_service as build_bridge_service
from slack_bridge.settings import BridgeSettings
from slack_bridge.testing import FakeSocket
from slack_common.clock import SystemClock
from slack_common.metrics import MetricsRegistry
from slack_common.registry import strip_wire_format
from slack_common.testing import FAKE_APP_TOKEN, FAKE_BOT_TOKEN
from slack_e2e.containers import KafkaStack, kafka_stack, wait_until
from slack_e2e.docpipe_side import (
    REPO_ROOT,
    SAMPLE_FLOWS,
    DocpipeApiHandle,
    build_dispatcher,
    build_listener,
    docpipe_api,
)
from slack_e2e.fake_slack import BOT_USER_ID, FakeSlack
from slack_kafka_contracts import (
    TOPIC_SLACK_QUESTIONS as TOPIC_SLACK_QUESTIONS,
)
from slack_kafka_contracts import (
    TOPIC_SLACK_QUESTIONS_DLQ,
    load_question_schema,
)
from slack_kafka_contracts import (
    TOPIC_SLACK_RAW as TOPIC_SLACK_RAW,
)
from slack_replay.application.replay_service import IngestDLQReplayService
from slack_replay.application.supersession_scanner import SupersessionScanner
from slack_replay.cli import build_kafka_consumer as build_replay_consumer
from slack_replay.cli import build_kafka_producer as build_replay_producer
from slack_replay.cli import build_scan_consumer
from slack_replay.service import SlackReplayConsumerService
from slack_replay.settings import ReplaySettings
from slack_router.cli import build_kafka_consumer as build_router_consumer
from slack_router.cli import build_kafka_producer as build_router_producer
from slack_router.cli import build_serializer
from slack_router.cli import build_service as build_router_service
from slack_router.settings import RouterSettings

INPUT_TOPIC = "docpipe.input"
INPUT_DLQ_TOPIC = "docpipe.input.dlq"
INPUT_SCHEMA_PATH = REPO_ROOT / "deployments" / "docker" / "event-streaming" / "schemas" / "event_schema.json"
INGEST_FLOW_PATH = SAMPLE_FLOWS / "slack_rag_kafka_milvus.json"
COLLECTION = "slack_messages"
LISTENER_GROUP = "docpipe-e2e-ingest"
TEAM = "T123"


# --- Kafka helpers -------------------------------------------------------------------------------------------------


def register_schemas(*, kafka: KafkaStack) -> None:
    """Register the input-event and question-event schemas under their ``<topic>-value`` subjects."""
    client = SchemaRegistryClient({"url": kafka.registry_url})
    client.register_schema(f"{INPUT_TOPIC}-value", Schema(INPUT_SCHEMA_PATH.read_text(encoding="utf-8"), "JSON"))
    client.register_schema(f"{TOPIC_SLACK_QUESTIONS}-value", Schema(json.dumps(load_question_schema()), "JSON"))


def create_topics(*, kafka: KafkaStack, partitions: int = 1) -> None:
    """Create every topic of the stack (the broker has automatic creation turned off)."""
    kafka.create_topics(
        [TOPIC_SLACK_RAW, TOPIC_SLACK_QUESTIONS, TOPIC_SLACK_QUESTIONS_DLQ, INPUT_TOPIC, INPUT_DLQ_TOPIC],
        partitions=partitions,
    )


@dataclass(frozen=True)
class Record:
    """One record read back from a topic: coordinates, key, headers and the raw value."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    headers: dict[str, bytes]
    value: bytes | None

    def json_value(self) -> dict[str, Any]:
        """Decode the value as JSON, dropping the 5-byte Schema Registry framing when present."""
        assert self.value is not None
        body = strip_wire_format(self.value)
        decoded = json.loads(body)
        assert isinstance(decoded, dict)
        return decoded


def _as_bytes(value: str | bytes | None) -> bytes:
    """Return a header value as bytes (confluent-kafka hands back bytes, or None for an empty header)."""
    if value is None:
        return b""
    return value.encode() if isinstance(value, str) else value


def _header_map(raw: Any) -> dict[str, bytes]:
    """Return the headers of a consumed message as a name to bytes mapping."""
    pairs = raw.items() if isinstance(raw, dict) else raw or []
    return {str(name): _as_bytes(value) for name, value in pairs}


def read_topic(*, kafka: KafkaStack, topic: str, partitions: int = 1, idle_seconds: float = 2.0) -> list[Record]:
    """Read every record currently in ``topic`` with a throw-away consumer (it never joins a real group)."""
    consumer = Consumer(
        {
            "bootstrap.servers": kafka.bootstrap,
            "group.id": f"e2e-reader-{uuid.uuid4().hex}",
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
        }
    )
    try:
        consumer.assign([TopicPartition(topic, partition, 0) for partition in range(partitions)])
        records: list[Record] = []
        waited = 0.0
        while waited < idle_seconds:
            message = consumer.poll(0.5)
            if message is None:
                waited += 0.5
                continue
            if message.error():
                continue
            waited = 0.0
            records.append(
                Record(
                    topic=str(message.topic()),
                    partition=int(message.partition() or 0),
                    offset=int(message.offset() or 0),
                    key=message.key(),
                    headers=_header_map(message.headers()),
                    value=message.value(),
                )
            )
        return records
    finally:
        consumer.close()


def reset_group_offsets(*, kafka: KafkaStack, group: str, topic: str, partitions: int = 1) -> None:
    """Move a stopped group back to the start of ``topic`` (what a replay of old records needs)."""
    admin = AdminClient({"bootstrap.servers": kafka.bootstrap})
    request = ConsumerGroupTopicPartitions(group, [TopicPartition(topic, p, 0) for p in range(partitions)])
    for future in admin.alter_consumer_group_offsets([request]).values():
        future.result(timeout=30)


def group_lag(*, kafka: KafkaStack, group: str, topic: str, partitions: int = 1) -> int:
    """Return the records of ``topic`` the group has not committed yet (a group with no commit lags the whole log)."""
    consumer = Consumer({"bootstrap.servers": kafka.bootstrap, "group.id": group, "enable.auto.commit": False})
    try:
        committed = consumer.committed([TopicPartition(topic, p) for p in range(partitions)], timeout=30)
        lag = 0
        for partition in committed:
            low, high = consumer.get_watermark_offsets(TopicPartition(topic, partition.partition), timeout=30)
            lag += high - (partition.offset if partition.offset >= 0 else low)
        return lag
    finally:
        consumer.close()


def group_member_count(*, kafka: KafkaStack, group: str) -> int:
    """Return how many members the consumer group currently has."""
    admin = AdminClient({"bootstrap.servers": kafka.bootstrap})
    try:
        description = admin.describe_consumer_groups([group])[group].result(timeout=30)
    except KafkaException:
        return 0
    return len(description.members)


# --- Slack envelopes -----------------------------------------------------------------------------------------------


def message_envelope(
    *,
    envelope_id: str,
    channel: str = "C1",
    ts: str,
    text: str,
    thread_ts: str | None = None,
    user: str = "U1",
    files: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """A live-shaped ``events_api`` envelope for a new message (the team id is only in ``payload.team_id``)."""
    event: dict[str, Any] = {
        "type": "message",
        "channel": channel,
        "ts": ts,
        "user": user,
        "text": text,
        "channel_type": "channel",
    }
    if thread_ts:
        event["thread_ts"] = thread_ts
    if files:
        event["files"] = [{"id": file_id, "name": name} for file_id, name in files]
    return _wrap(envelope_id=envelope_id, event=event)


def edit_envelope(
    *,
    envelope_id: str,
    channel: str = "C1",
    ts: str,
    old_text: str,
    new_text: str,
    old_files: Sequence[tuple[str, str]] = (),
    new_files: Sequence[tuple[str, str]] = (),
    user: str = "U1",
) -> dict[str, Any]:
    """A ``message_changed`` envelope."""

    def _message(text: str, files: Sequence[tuple[str, str]]) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "message", "user": user, "ts": ts, "text": text}
        if files:
            message["files"] = [{"id": file_id, "name": name} for file_id, name in files]
        return message

    event = {
        "type": "message",
        "subtype": "message_changed",
        "channel": channel,
        "channel_type": "channel",
        "ts": f"{float(ts) + 1:.6f}",
        "event_ts": f"{float(ts) + 1:.6f}",
        "message": {**_message(new_text, new_files), "edited": {"user": user, "ts": f"{float(ts) + 1:.6f}"}},
        "previous_message": _message(old_text, old_files),
    }
    return _wrap(envelope_id=envelope_id, event=event)


def delete_envelope(
    *, envelope_id: str, channel: str = "C1", ts: str, old_text: str, user: str = "U1"
) -> dict[str, Any]:
    """A ``message_deleted`` envelope."""
    event = {
        "type": "message",
        "subtype": "message_deleted",
        "channel": channel,
        "channel_type": "channel",
        "ts": f"{float(ts) + 1:.6f}",
        "deleted_ts": ts,
        "previous_message": {"type": "message", "user": user, "ts": ts, "text": old_text},
    }
    return _wrap(envelope_id=envelope_id, event=event)


def _wrap(*, envelope_id: str, event: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "envelope_id": envelope_id,
        "type": "events_api",
        "accepts_response_payload": False,
        "payload": {
            "token": "legacy",
            "team_id": TEAM,
            "api_app_id": "A1",
            "type": "event_callback",
            "event": copy.deepcopy(dict(event)),
        },
    }


def mention_text(question: str) -> str:
    """The text of a message that asks the bot ``question``."""
    return f"<@{BOT_USER_ID}> {question}"


# --- Service runners -----------------------------------------------------------------------------------------------


class ServiceThread:
    """Runs a blocking service ``run`` on a daemon thread and stops it with a callable."""

    def __init__(self, *, name: str, run: Callable[[], Any], stop: Callable[[], Any]) -> None:
        self._stop_service = stop
        self._thread = threading.Thread(target=run, name=name, daemon=True)

    @property
    def alive(self) -> bool:
        """Whether the thread is still running."""
        return self._thread.is_alive()

    def start(self) -> None:
        """Start the thread."""
        self._thread.start()

    def stop(self, *, timeout: float = 60.0) -> None:
        """Ask the service to stop and wait for its thread."""
        self._stop_service()
        self._thread.join(timeout=timeout)


@dataclass
class AnswerRecorder:
    """The stand-in language model: records every prompt and answers with a fixed text."""

    answer: str = "The deployment freeze starts on Friday."
    prompts: list[str] = field(default_factory=list)

    def __call__(self, prompt: str) -> str:
        """Record the prompt and return the answer."""
        self.prompts.append(prompt)
        return self.answer


class Pipeline:
    """Every service and the docpipe listener, started individually so a case can stop and restart parts."""

    def __init__(
        self,
        *,
        kafka: KafkaStack,
        slack: FakeSlack,
        slack_base_url: str,
        docpipe: DocpipeApiHandle,
        partitions: int = 1,
    ) -> None:
        self.kafka = kafka
        self.slack = slack
        self.slack_base_url = slack_base_url
        self.docpipe = docpipe
        self.partitions = partitions
        self.llm = AnswerRecorder()
        self.leases: QuestionLeasePort = InMemoryLeaseAdapter()
        self.socket = FakeSocket()
        self.bridge_metrics = MetricsRegistry()
        self.router_metrics: list[MetricsRegistry] = []
        self.answerer_metrics = MetricsRegistry()
        self.milvus = MilvusClient(uri=docpipe.milvus_uri)
        self._bridge: ServiceThread | None = None
        self._listener: Any = None
        self._answerer: ServiceThread | None = None
        self._replay: ServiceThread | None = None
        self._routers: list[ServiceThread] = []
        self._kafka_env = {
            "KAFKA_BOOTSTRAP_SERVERS": kafka.bootstrap,
            "SCHEMA_REGISTRY_URL": kafka.registry_url,
            "KAFKA_INPUT_TOPIC": INPUT_TOPIC,
        }

    # --- lifecycle -------------------------------------------------------------------------------------------

    def start_bridge(self) -> None:
        """Start the bridge over the fake Socket Mode connection."""
        settings = BridgeSettings.from_environment(env={**self._kafka_env, "SLACK_APP_TOKEN": FAKE_APP_TOKEN})
        service = build_bridge_service(
            settings=settings,
            producer=build_bridge_producer(settings),
            socket=self.socket,
            clock=SystemClock(),
            metrics=self.bridge_metrics,
        )
        self._bridge = ServiceThread(name="bridge", run=service.run, stop=service.request_stop)
        self._bridge.start()
        assert wait_until(self.socket.is_connected, seconds=30), "the bridge did not connect"

    def start_router(self, *, ingest_only: bool = False) -> ServiceThread:
        """Start one router in the fixed ``slack-router`` group; call again for a second member."""
        settings = RouterSettings.from_environment(
            env={**self._kafka_env, "SLACK_BOT_TOKEN": FAKE_BOT_TOKEN}, ingest_only=ingest_only
        )
        metrics = MetricsRegistry()
        self.router_metrics.append(metrics)
        service = build_router_service(
            settings=settings,
            consumer=build_router_consumer(settings),
            producer=build_router_producer(settings),
            serializer=build_serializer(settings),
            slack=WebClient(token=FAKE_BOT_TOKEN, base_url=self.slack_base_url + "/"),
            clock=SystemClock(),
            metrics=metrics,
        )
        runner = ServiceThread(name=f"router-{len(self._routers)}", run=service.run, stop=service.request_stop)
        self._routers.append(runner)
        runner.start()
        return runner

    def stop_routers(self) -> None:
        """Stop every router."""
        for runner in self._routers:
            runner.stop()
        self._routers.clear()

    def start_listener(self, *, execution_timeout_seconds: float = 240.0) -> None:
        """Start the real docpipe Kafka listener on the input topic."""
        listener = build_listener(
            dispatcher=build_dispatcher(handle=self.docpipe),
            bootstrap=self.kafka.bootstrap,
            registry_url=self.kafka.registry_url,
            topic=INPUT_TOPIC,
            group_id=LISTENER_GROUP,
            dlq_topic=INPUT_DLQ_TOPIC,
        )
        # The listener has no public setter for its timeouts and the first run loads the embedding model.
        listener._connection_settings = dataclasses.replace(
            listener._connection_settings,
            execution_timeout_seconds=execution_timeout_seconds,
            stop_timeout_seconds=execution_timeout_seconds + 30.0,
        )
        listener.start()
        self._listener = listener

    def stop_listener(self) -> None:
        """Stop the listener and wait for its thread (the public ``stop`` is a coroutine)."""
        if self._listener is not None:
            self._listener._stop_event.set()
            thread = self._listener._thread
            if thread is not None:
                thread.join(timeout=60)
            self._listener = None

    def start_answerer(self) -> None:
        """Start the answerer with the stand-in language model and the embedding of the mapped ingest flow."""
        settings = AnswererSettings.from_environment(
            env={
                **self._kafka_env,
                "SLACK_BOT_TOKEN": FAKE_BOT_TOKEN,
                "SLACK_ANSWERER_MIN_SCORE": "0.3",
                "SLACK_ANSWERER_LEASE_TTL_SECONDS": "60",
            }
        )
        answer_service = AnswerService(
            vector_reader=MilvusVectorReadAdapter(client=self.milvus, metrics=self.answerer_metrics),
            query_embedder=EmbeddingClientCache(flow_resolver=DocpipeApiFlowResolver(base_url=self.docpipe.url)),
            lease_port=self.leases,
            slack_client=SlackThreadClient(
                client=WebClient(token=FAKE_BOT_TOKEN, base_url=self.slack_base_url + "/"),
                metrics=self.answerer_metrics,
            ),
            dlq_publisher=QuestionDLQPublisher(
                producer=build_answerer_producer(settings), dlq_topic=settings.questions_dlq_topic
            ),
            llm=self.llm,
            collection=settings.collection_name,
            holder_id=settings.holder_id,
            lease_ttl_seconds=settings.lease_ttl_seconds,
            min_score=settings.min_score,
            top_k=settings.top_k,
            max_retries=settings.max_retries,
            metrics=self.answerer_metrics,
        )
        service = SlackAnswererService(
            consumer=build_answerer_consumer(settings),
            answer_service=answer_service,
            metrics=self.answerer_metrics,
            topic=settings.questions_topic,
            max_concurrency=settings.max_concurrency,
        )
        self._answerer = ServiceThread(name="answerer", run=service.start, stop=service.stop)
        self._answerer.start()

    def stop_answerer(self) -> None:
        """Stop the answerer."""
        if self._answerer is not None:
            self._answerer.stop()
            self._answerer = None

    def start_replay(self) -> None:
        """Start the dead-letter replay consumer on ``docpipe.input.dlq``."""
        settings = ReplaySettings.from_environment(env={**self._kafka_env, "SLACK_REPLAY_RATE_PER_SECOND": "50"})
        replay_service = IngestDLQReplayService(
            producer=build_replay_producer(settings),
            scanner=SupersessionScanner(scan_consumer=build_scan_consumer(settings)),
            metrics=MetricsRegistry(),
            clock=SystemClock(),
            input_topic=settings.input_topic,
            max_replays=settings.max_replays,
            rate_per_second=settings.rate_per_second,
        )
        service = SlackReplayConsumerService(
            consumer=build_replay_consumer(settings), replay_service=replay_service, dlq_topic=settings.dlq_topic
        )
        self._replay = ServiceThread(name="replay", run=service.start, stop=service.stop)
        self._replay.start()

    def stop_replay(self) -> None:
        """Stop the replay consumer."""
        if self._replay is not None:
            self._replay.stop()
            self._replay = None

    def stop_all(self) -> None:
        """Stop everything that is running."""
        self.stop_routers()
        self.stop_answerer()
        self.stop_replay()
        self.stop_listener()
        if self._bridge is not None:
            self._bridge.stop()
            self._bridge = None
        self.milvus.close()

    # --- driving and observing -------------------------------------------------------------------------------

    def send(self, envelope: Mapping[str, Any]) -> None:
        """Deliver one envelope to the bridge as Slack would over Socket Mode."""
        self.socket.deliver(dict(envelope))

    def indexed_rows(self, *, source_id: str | None = None) -> list[dict[str, Any]]:
        """Return the rows of the Slack collection (optionally of one source), or none before it exists."""
        if not self.milvus.has_collection(COLLECTION):
            return []
        expression = f'source_id == "{source_id}"' if source_id else ""
        rows: list[dict[str, Any]] = self.milvus.query(
            COLLECTION,
            filter=expression,
            output_fields=["pk", "source_id", "channel_id", "message_ts", "thread_ts", "text"],
            limit=1000,
        )
        return rows

    def wait_for_rows(self, *, source_id: str, count: int, seconds: float = 240.0) -> bool:
        """Wait until exactly ``count`` rows of ``source_id`` are indexed."""
        return wait_until(lambda: len(self.indexed_rows(source_id=source_id)) == count, seconds=seconds, step=1.0)

    def wait_caught_up(self, *, group: str, topic: str, seconds: float = 240.0) -> bool:
        """Wait until ``group`` has committed everything in ``topic`` (and the topic is not empty)."""
        partitions = self.partitions
        return wait_until(
            lambda: (
                bool(self.records(topic=topic))
                and group_lag(kafka=self.kafka, group=group, topic=topic, partitions=partitions) == 0
            ),
            seconds=seconds,
            step=2.0,
        )

    def records(self, *, topic: str) -> list[Record]:
        """Read every record of a topic."""
        return read_topic(kafka=self.kafka, topic=topic, partitions=self.partitions)


def make_workdir(parent: Path) -> Path:
    """Return a fresh work directory under ``parent``."""
    path = parent / f"e2e-{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True)
    return path


@contextmanager
def running_pipeline(*, workdir: Path, partitions: int = 1) -> Iterator[Pipeline]:
    """Start Kafka, Schema Registry, the fake Slack and the docpipe API, then yield an idle ``Pipeline``.

    Nothing of the services runs yet: a case starts the parts it needs. Every resource is released on exit.
    """
    slack = FakeSlack()
    base_url = slack.start()
    try:
        with kafka_stack(prefix="slack-e2e") as kafka:
            register_schemas(kafka=kafka)
            create_topics(kafka=kafka, partitions=partitions)
            with docpipe_api(workdir=workdir, slack_base_url=base_url) as handle:
                pipeline = Pipeline(
                    kafka=kafka, slack=slack, slack_base_url=base_url, docpipe=handle, partitions=partitions
                )
                try:
                    yield pipeline
                finally:
                    pipeline.stop_all()
    finally:
        slack.stop()
