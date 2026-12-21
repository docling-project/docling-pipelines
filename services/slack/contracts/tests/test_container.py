# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Container-level checks for tasks 2.2, 3.2 and 3.4.

They need a container engine (docker, or podman through ``CONTAINER_ENGINE=podman``) and pull small public images, so
they are skipped when none is usable or when ``SLACK_SKIP_CONTAINER_TESTS=1``. The static overlay tests cover the same
wiring without an engine.
"""

import os
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator

import pytest

from .conftest import FAKE_APP_TOKEN, GUARD_SCRIPT, KAFKA_INIT_SCRIPT

KAFKA_IMAGE = "docker.io/apache/kafka:4.4.0"
PYTHON_IMAGE = "docker.io/library/python:3.12-slim"
WEEK_MS = "604800000"
FORTNIGHT_MS = "1209600000"
KAFKA_BIN = "/opt/kafka/bin"


def _engine() -> str | None:
    if os.environ.get("SLACK_SKIP_CONTAINER_TESTS") == "1":
        return None
    for candidate in (os.environ.get("CONTAINER_ENGINE"), "docker", "podman"):
        path = shutil.which(candidate) if candidate else None
        if path and subprocess.run([path, "info"], capture_output=True, check=False, timeout=60).returncode == 0:
            return path
    return None


pytestmark = [pytest.mark.container]


@pytest.fixture(scope="module")
def container_engine() -> str:
    engine = _engine()
    if engine is None:
        pytest.skip("no usable container engine (docker or podman)")
    return engine


def _engine_run(*args: str, engine: str, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run([engine, *args], capture_output=True, text=True, check=False, timeout=timeout)


def _guard_container(*env: str, engine: str) -> subprocess.CompletedProcess[str]:
    env_args = [part for pair in env for part in ("-e", pair)]
    return _engine_run(
        "run",
        "--rm",
        *env_args,
        "-v",
        f"{GUARD_SCRIPT}:/opt/slack/guard_no_xapp.py:ro",
        "--entrypoint",
        "python",
        PYTHON_IMAGE,
        "/opt/slack/guard_no_xapp.py",
        "--",
        "echo",
        "worker-started",
        engine=engine,
    )


def test_worker_container_refuses_an_environment_with_the_app_token(container_engine: str) -> None:
    result = _guard_container(f"SLACK_APP_TOKEN={FAKE_APP_TOKEN}", engine=container_engine)
    assert result.returncode == 78
    assert "worker-started" not in result.stdout
    assert "SLACK_APP_TOKEN" in result.stderr
    assert FAKE_APP_TOKEN not in result.stdout + result.stderr


def test_worker_container_starts_without_the_app_token(container_engine: str) -> None:
    result = _guard_container("SLACK_BOT_TOKEN=xoxb-not-an-app-token", engine=container_engine)
    assert result.returncode == 0, result.stderr
    assert "worker-started" in result.stdout


@pytest.fixture
def kafka(container_engine: str) -> Iterator[str]:
    name = f"slack-contracts-kafka-{uuid.uuid4().hex[:8]}"
    started = _engine_run("run", "-d", "--rm", "--name", name, KAFKA_IMAGE, engine=container_engine)
    assert started.returncode == 0, started.stderr
    try:
        for _ in range(30):
            try:
                probe = _engine_run(
                    "exec",
                    name,
                    f"{KAFKA_BIN}/kafka-broker-api-versions.sh",
                    "--bootstrap-server",
                    "localhost:9092",
                    engine=container_engine,
                    timeout=20,
                )
            except subprocess.TimeoutExpired:
                continue
            if probe.returncode == 0:
                break
            time.sleep(2)
        else:
            pytest.fail("kafka broker did not become ready")
        yield name
    finally:
        _engine_run("rm", "-f", name, engine=container_engine)


def _describe(*, engine: str, container: str, topic: str) -> str:
    result = _engine_run(
        "exec",
        container,
        f"{KAFKA_BIN}/kafka-topics.sh",
        "--bootstrap-server",
        "localhost:9092",
        "--describe",
        "--topic",
        topic,
        engine=engine,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def _list_topics(*, engine: str, container: str) -> set[str]:
    result = _engine_run(
        "exec",
        container,
        f"{KAFKA_BIN}/kafka-topics.sh",
        "--bootstrap-server",
        "localhost:9092",
        "--list",
        engine=engine,
    )
    assert result.returncode == 0, result.stderr
    return set(result.stdout.split())


def test_kafka_topics_describe_shows_the_default_retention(container_engine: str, kafka: str) -> None:
    # Stand in for the core kafka-init: the input topic (no explicit retention) and its 14-day dead-letter topic.
    for topic, extra in (("docpipe.input", []), ("docpipe.input.dlq", ["--config", f"retention.ms={FORTNIGHT_MS}"])):
        created = _engine_run(
            "exec",
            kafka,
            f"{KAFKA_BIN}/kafka-topics.sh",
            "--bootstrap-server",
            "localhost:9092",
            "--create",
            "--topic",
            topic,
            *extra,
            engine=container_engine,
        )
        assert created.returncode == 0, created.stderr
    assert not {topic for topic in _list_topics(engine=container_engine, container=kafka) if topic.startswith("slack.")}

    script = _engine_run("cp", str(KAFKA_INIT_SCRIPT), f"{kafka}:/kafka-init-slack.sh", engine=container_engine)
    assert script.returncode == 0, script.stderr
    for _ in range(2):  # the second run proves the script is idempotent
        init = _engine_run(
            "exec",
            "-e",
            "KAFKA_INPUT_TOPIC=docpipe.input",
            "-e",
            "KAFKA_BOOTSTRAP_SERVER=localhost:9092",
            kafka,
            "/bin/sh",
            "/kafka-init-slack.sh",
            engine=container_engine,
        )
        assert init.returncode == 0, init.stdout + init.stderr

    expected = {
        "slack.raw": WEEK_MS,
        "slack.questions": WEEK_MS,
        "slack.questions.dlq": FORTNIGHT_MS,
        "docpipe.input": WEEK_MS,
        "docpipe.input.dlq": FORTNIGHT_MS,
    }
    for topic, retention in expected.items():
        description = _describe(engine=container_engine, container=kafka, topic=topic)
        assert re.search(rf"\bretention\.ms={retention}\b", description), (topic, description)
        assert "compact" not in description, topic
