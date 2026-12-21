# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Throw-away Kafka, Schema Registry and Postgres containers for the end-to-end and container tests.

The functions use docker, or podman through ``CONTAINER_ENGINE``, and are skipped by their callers when
``container_engine()`` returns ``None`` (no usable engine, or ``SLACK_SKIP_CONTAINER_TESTS=1``). Images are the ones the
event-streaming stack already uses, so nothing extra is pulled.
"""

import os
import shutil
import socket
import subprocess  # nosec B404 - runs the container engine with an argument list, never a shell
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

KAFKA_IMAGE = "docker.io/apache/kafka:4.4.0"
REGISTRY_IMAGE = "docker.io/confluentinc/cp-schema-registry:8.2.5"
POSTGRES_IMAGE = "docker.io/library/postgres:17"
KAFKA_BIN = "/opt/kafka/bin"


def container_engine() -> str | None:
    """Return the path of a working container engine, or None when none is usable or tests are opted out."""
    if os.environ.get("SLACK_SKIP_CONTAINER_TESTS") == "1":
        return None
    for candidate in (os.environ.get("CONTAINER_ENGINE"), "docker", "podman"):
        path = shutil.which(candidate) if candidate else None
        if path and subprocess.run([path, "info"], capture_output=True, check=False, timeout=60).returncode == 0:  # nosec B603
            return path
    return None


def run_engine(*args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    """Run one engine command and return the finished process (the caller checks the return code)."""
    engine = container_engine()
    assert engine is not None, "no container engine"
    return subprocess.run([engine, *args], capture_output=True, text=True, check=False, timeout=timeout)  # nosec B603


def free_port() -> int:
    """Return a TCP port that is free on the loopback interface right now."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_until(condition: Callable[[], bool], *, seconds: float, step: float = 0.2) -> bool:
    """Poll ``condition`` until it is true or ``seconds`` pass; return its last value."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(step)
    return condition()


def _env_flags(env: dict[str, str]) -> list[str]:
    return [part for key, value in env.items() for part in ("-e", f"{key}={value}")]


@dataclass(frozen=True)
class KafkaStack:
    """Addresses of a running broker and Schema Registry, as seen from the host."""

    bootstrap: str
    registry_url: str
    broker_container: str
    network: str

    def create_topics(self, topics: Sequence[str], *, partitions: int = 1) -> None:
        """Create each topic that does not exist yet (the broker has automatic creation turned off)."""
        for topic in topics:
            created = run_engine(
                "exec",
                self.broker_container,
                f"{KAFKA_BIN}/kafka-topics.sh",
                "--bootstrap-server",
                "localhost:29092",
                "--create",
                "--if-not-exists",
                "--topic",
                topic,
                "--partitions",
                str(partitions),
                "--replication-factor",
                "1",
            )
            assert created.returncode == 0, created.stderr

    def stop_broker(self) -> None:
        """Stop the broker container (a consumer-visible outage)."""
        assert run_engine("stop", "-t", "2", self.broker_container).returncode == 0

    def start_broker(self) -> None:
        """Start the stopped broker container again."""
        assert run_engine("start", self.broker_container).returncode == 0


@contextmanager
def kafka_stack(*, prefix: str = "slack-e2e") -> Iterator[KafkaStack]:
    """Start a single-node Kafka broker and a Schema Registry on one network and remove both on exit."""
    suffix = uuid.uuid4().hex[:8]
    network = f"{prefix}-net-{suffix}"
    broker = f"{prefix}-kafka-{suffix}"
    registry = f"{prefix}-registry-{suffix}"
    kafka_port = free_port()
    registry_port = free_port()
    try:
        assert run_engine("network", "create", network).returncode == 0
        env = {
            "KAFKA_NODE_ID": "1",
            "KAFKA_PROCESS_ROLES": "broker,controller",
            "KAFKA_CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
            "KAFKA_CONTROLLER_LISTENER_NAMES": "CONTROLLER",
            "KAFKA_INTER_BROKER_LISTENER_NAME": "INTERNAL",
            "KAFKA_LISTENER_SECURITY_PROTOCOL_MAP": "CONTROLLER:PLAINTEXT,INTERNAL:PLAINTEXT,EXTERNAL:PLAINTEXT",
            "KAFKA_LISTENERS": f"INTERNAL://:29092,CONTROLLER://:9093,EXTERNAL://:{kafka_port}",
            "KAFKA_ADVERTISED_LISTENERS": f"INTERNAL://{broker}:29092,EXTERNAL://127.0.0.1:{kafka_port}",
            "KAFKA_AUTO_CREATE_TOPICS_ENABLE": "false",
            "KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR": "1",
            "KAFKA_TRANSACTION_STATE_LOG_MIN_ISR": "1",
            "KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS": "0",
        }
        started = run_engine(
            "run",
            "-d",
            "--name",
            broker,
            "--network",
            network,
            "-p",
            f"127.0.0.1:{kafka_port}:{kafka_port}",
            *_env_flags(env),
            KAFKA_IMAGE,
        )
        assert started.returncode == 0, started.stderr

        def broker_ready() -> bool:
            try:
                probe = run_engine(
                    "exec",
                    broker,
                    f"{KAFKA_BIN}/kafka-broker-api-versions.sh",
                    "--bootstrap-server",
                    "localhost:29092",
                    timeout=20,
                )
            except subprocess.TimeoutExpired:
                return False
            return probe.returncode == 0

        assert wait_until(broker_ready, seconds=120, step=2.0), "kafka broker did not become ready"

        registry_env = {
            "SCHEMA_REGISTRY_KAFKASTORE_BOOTSTRAP_SERVERS": f"PLAINTEXT://{broker}:29092",
            "SCHEMA_REGISTRY_HOST_NAME": registry,
            "SCHEMA_REGISTRY_LISTENERS": "http://0.0.0.0:8081",
        }
        started = run_engine(
            "run",
            "-d",
            "--name",
            registry,
            "--network",
            network,
            "-p",
            f"127.0.0.1:{registry_port}:8081",
            *_env_flags(registry_env),
            REGISTRY_IMAGE,
        )
        assert started.returncode == 0, started.stderr
        url = f"http://127.0.0.1:{registry_port}"

        def registry_ready() -> bool:
            from urllib.request import urlopen

            try:
                with urlopen(f"{url}/subjects", timeout=3) as response:  # nosec B310
                    return bool(response.status == 200)
            except OSError:
                return False

        assert wait_until(registry_ready, seconds=120, step=2.0), "schema registry did not become ready"
        yield KafkaStack(
            bootstrap=f"127.0.0.1:{kafka_port}", registry_url=url, broker_container=broker, network=network
        )
    finally:
        for name in (registry, broker):
            run_engine("rm", "-f", name)
        run_engine("network", "rm", network)


@dataclass(frozen=True)
class PostgresInstance:
    """A running Postgres container as seen from the host."""

    url: str
    container: str


@contextmanager
def postgres_instance(*, prefix: str = "slack-e2e") -> Iterator[PostgresInstance]:
    """Start a throw-away Postgres and yield a SQLAlchemy URL for it; remove the container on exit."""
    name = f"{prefix}-postgres-{uuid.uuid4().hex[:8]}"
    port = free_port()
    secret = uuid.uuid4().hex
    env = {"POSTGRES_DB": "slack", "POSTGRES_USER": "slack", "POSTGRES_PASSWORD": secret}
    try:
        started = run_engine(
            "run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5432", *_env_flags(env), POSTGRES_IMAGE
        )
        assert started.returncode == 0, started.stderr

        def ready() -> bool:
            probe = run_engine("exec", name, "pg_isready", "-U", "slack", "-d", "slack", timeout=20)
            return probe.returncode == 0

        assert wait_until(ready, seconds=90, step=1.0), "postgres did not become ready"
        # pg_isready answers before the init scripts finish; a real query proves the database accepts clients.
        assert wait_until(
            lambda: (
                run_engine("exec", name, "psql", "-U", "slack", "-d", "slack", "-c", "select 1", timeout=20).returncode
                == 0
            ),
            seconds=60,
            step=1.0,
        )
        yield PostgresInstance(url=f"postgresql+psycopg2://slack:{secret}@127.0.0.1:{port}/slack", container=name)
    finally:
        run_engine("rm", "-f", name)
