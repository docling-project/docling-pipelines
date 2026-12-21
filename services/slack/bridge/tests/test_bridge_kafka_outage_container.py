"""Task 2.4 against a real broker: Kafka stopped and restarted under a running bridge.

This needs a container engine (docker, or podman through ``CONTAINER_ENGINE=podman``) and the ``apache/kafka`` image
the event-streaming stack uses. It is skipped when no engine works. The Slack side is a fake socket: no Slack account is
involved, so this proves the Kafka outage behavior only.
"""

import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator

import pytest
from confluent_kafka import Consumer

from slack_bridge.cli import build_service
from slack_bridge.testing import Harness, live_envelope
from slack_common.clock import SystemClock
from slack_common.kafka import build_producer, producer_config
from slack_common.metrics import MetricsRegistry

KAFKA_IMAGE = "docker.io/apache/kafka:4.4.0"
TOPIC = "slack.raw"


def _engine() -> str | None:
    if os.environ.get("SLACK_SKIP_CONTAINER_TESTS") == "1":
        return None
    for candidate in (os.environ.get("CONTAINER_ENGINE"), "docker", "podman"):
        path = shutil.which(candidate) if candidate else None
        if path and subprocess.run([path, "info"], capture_output=True, check=False, timeout=60).returncode == 0:
            return path
    return None


ENGINE = _engine()
pytestmark = [
    pytest.mark.container,
    pytest.mark.skipif(ENGINE is None, reason="no usable container engine (docker or podman)"),
]


def _run(*args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    assert ENGINE is not None
    return subprocess.run([ENGINE, *args], capture_output=True, text=True, check=False, timeout=timeout)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_until(condition: Callable[[], bool], *, seconds: float, step: float = 0.2) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(step)
    return condition()


class Broker:
    """A single-node Kafka container that can be stopped and started again."""

    def __init__(self) -> None:
        self.name = f"slack-bridge-outage-{uuid.uuid4().hex[:8]}"
        self.port = _free_port()
        self.bootstrap = f"127.0.0.1:{self.port}"

    def create(self) -> None:
        env = {
            "KAFKA_NODE_ID": "1",
            "KAFKA_PROCESS_ROLES": "broker,controller",
            "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
            "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
            "KAFKA_INTER_BROKER_LISTENER_NAME": "INTERNAL",
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,INTERNAL:PLAINTEXT,EXTERNAL:PLAINTEXT",
            "KAFKA_LISTENERS": "INTERNAL://:29092,CONTROLLER://:9093,EXTERNAL://:9092",
            "KAFKA_ADVERTISED_LISTENERS": f"INTERNAL://localhost:29092,EXTERNAL://127.0.0.1:{self.port}",
            "KAFKA_AUTO_CREATE_TOPICS_ENABLE": "true",
            "KAFKA_LOG_MESSAGE_TIMESTAMP_TYPE": "LogAppendTime",
            "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
        }
        flags = [part for key, value in env.items() for part in ("-e", f"{key}={value}")]
        started = _run("run", "-d", "--name", self.name, "-p", f"127.0.0.1:{self.port}:9092", *flags, KAFKA_IMAGE)
        assert started.returncode == 0, started.stderr

    def wait_ready(self) -> None:
        def _ready() -> bool:
            try:
                probe = _run(
                    "exec",
                    self.name,
                    "/opt/kafka/bin/kafka-broker-api-versions.sh",
                    "--bootstrap-server",
                    "localhost:29092",
                    timeout=20,
                )
            except subprocess.TimeoutExpired:
                return False
            return probe.returncode == 0

        assert _wait_until(_ready, seconds=120, step=2.0), "kafka broker did not become ready"

    def stop(self) -> None:
        assert _run("stop", "-t", "2", self.name).returncode == 0

    def start(self) -> None:
        assert _run("start", self.name).returncode == 0

    def remove(self) -> None:
        _run("rm", "-f", self.name)


@pytest.fixture
def broker() -> Iterator[Broker]:
    instance = Broker()
    instance.create()
    try:
        instance.wait_ready()
        yield instance
    finally:
        instance.remove()


def _read_envelope_ids(bootstrap: str, *, minimum: int) -> list[str]:
    consumer = Consumer(
        {"bootstrap.servers": bootstrap, "group.id": f"verify-{uuid.uuid4().hex[:6]}", "auto.offset.reset": "earliest"}
    )
    consumer.subscribe([TOPIC])
    seen: list[str] = []
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline and len(seen) < minimum:
            message = consumer.poll(1.0)
            value = message.value() if message is not None and not message.error() else None
            if value is None:
                continue
            seen.append(json.loads(value)["envelope_id"])
    finally:
        consumer.close()
    return seen


def _delivery_failures(metrics: MetricsRegistry) -> float:
    return sum(
        metrics.value("slack_bridge_delivery_failures_total", labels={"error": name})
        for name in ("_MSG_TIMED_OUT", "_TRANSPORT", "_ALL_BROKERS_DOWN", "_TIMED_OUT")
    )


def test_kafka_unreachable_then_restored_keeps_the_process_running_and_redelivered_envelopes_land(
    broker: Broker,
) -> None:
    harness = Harness(KAFKA_BOOTSTRAP_SERVERS=broker.bootstrap, SLACK_BRIDGE_DELIVERY_TIMEOUT_MS="2000")
    metrics = MetricsRegistry()
    producer = build_producer(
        config=producer_config(settings=harness.settings.kafka, overrides=harness.settings.producer_overrides())
    )
    service = build_service(
        settings=harness.settings, producer=producer, socket=harness.socket, clock=SystemClock(), metrics=metrics
    )
    service.tick()  # connects the fake socket

    def _acked(envelope_id: str) -> Callable[[], bool]:
        def _check() -> bool:
            service.tick()
            return envelope_id in harness.socket.acked

        return _check

    harness.send(live_envelope(envelope_id="before-outage"))
    assert _wait_until(_acked("before-outage"), seconds=60)

    broker.stop()
    harness.send(live_envelope(envelope_id="during-outage"))

    def _failed() -> bool:
        service.tick()
        return _delivery_failures(metrics) > 0

    # The delivery fails inside the acknowledgement window and Slack is never told the envelope was handled.
    assert _wait_until(_failed, seconds=30)
    assert "during-outage" not in harness.socket.acked
    service.tick()  # the process is still running and still serving callbacks
    assert harness.socket.connected

    broker.start()
    broker.wait_ready()
    # Slack redelivers the unacknowledged envelope (same id, higher retry attempt) once Kafka is back.
    harness.send(live_envelope(envelope_id="during-outage", retry_attempt=1, retry_reason="timeout"))
    assert _wait_until(_acked("during-outage"), seconds=60)
    assert service.shutdown() == 0

    assert set(_read_envelope_ids(broker.bootstrap, minimum=2)) >= {"before-outage", "during-outage"}
