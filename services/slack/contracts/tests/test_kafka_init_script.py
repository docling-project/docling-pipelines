# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tasks 3.2 and 3.4 (script level): which topics and settings kafka-init-slack.sh asks the broker for."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

from .conftest import CORE_COMPOSE, KAFKA_INIT_SCRIPT, REPO_ROOT

STUB = """#!/bin/sh
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$KAFKA_CALL_LOG"
"""
WEEK_MS = "604800000"
FORTNIGHT_MS = "1209600000"


@pytest.fixture
def kafka_bin(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("kafka-topics.sh", "kafka-configs.sh"):
        stub = bin_dir / tool
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return bin_dir


def _run(*, kafka_bin: Path, tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    log = tmp_path / "calls.log"
    full_env = {
        "PATH": os.environ["PATH"],
        "KAFKA_BIN": str(kafka_bin),
        "KAFKA_CALL_LOG": str(log),
        "KAFKA_INPUT_TOPIC": "docpipe.input",
        **env,
    }
    result = subprocess.run(
        ["/bin/sh", str(KAFKA_INIT_SCRIPT)], capture_output=True, text=True, env=full_env, check=False
    )
    return result, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def test_creates_the_three_slack_topics_with_default_retention(kafka_bin: Path, tmp_path: Path) -> None:
    result, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path)
    assert result.returncode == 0, result.stderr
    creates = [call for call in calls if " --create " in call]
    assert len(creates) == 3
    by_topic = {call.split("--topic ")[1].split()[0]: call for call in creates}
    assert set(by_topic) == {"slack.raw", "slack.questions", "slack.questions.dlq"}
    assert f"retention.ms={WEEK_MS}" in by_topic["slack.raw"]
    assert f"retention.ms={WEEK_MS}" in by_topic["slack.questions"]
    assert f"retention.ms={FORTNIGHT_MS}" in by_topic["slack.questions.dlq"]


def test_raw_topic_never_uses_compaction(kafka_bin: Path, tmp_path: Path) -> None:
    _, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path)
    assert all("compact" not in call for call in calls)
    assert all("cleanup.policy=delete" in call for call in calls if "slack.raw" in call)


def test_retention_is_reapplied_to_existing_topics_and_core_topics(kafka_bin: Path, tmp_path: Path) -> None:
    _, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path)
    alters = {call.split("--entity-name ")[1].split()[0]: call for call in calls if "--alter" in call}
    assert set(alters) == {
        "slack.raw",
        "slack.questions",
        "slack.questions.dlq",
        "docpipe.input",
        "docpipe.input.dlq",
    }
    assert f"retention.ms={WEEK_MS}" in alters["docpipe.input"]
    assert f"retention.ms={FORTNIGHT_MS}" in alters["docpipe.input.dlq"]


def test_retention_and_partitions_are_configurable(kafka_bin: Path, tmp_path: Path) -> None:
    _, calls = _run(
        kafka_bin=kafka_bin,
        tmp_path=tmp_path,
        SLACK_WORKING_RETENTION_MS="3600000",
        SLACK_DLQ_RETENTION_MS="7200000",
        SLACK_TOPIC_PARTITIONS="3",
        DOCPIPE_EVENT_DLQ_TOPIC="custom.dlq",
    )
    raw = next(call for call in calls if " --create " in call and "--topic slack.raw" in call)
    assert "retention.ms=3600000" in raw
    assert "--partitions 3" in raw
    assert any("--entity-name custom.dlq" in call and "retention.ms=7200000" in call for call in calls)


SETTINGS = ["SLACK_WORKING_RETENTION_MS", "SLACK_DLQ_RETENTION_MS", "SLACK_TOPIC_PARTITIONS"]


@pytest.mark.parametrize("setting", SETTINGS)
@pytest.mark.parametrize("value", ["7d", "-1", "1.5", "0", "00", "000"])
def test_non_positive_or_non_numeric_settings_are_rejected(
    kafka_bin: Path, tmp_path: Path, setting: str, value: str
) -> None:
    result, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path, **{setting: value})
    assert result.returncode == 1
    assert "must be positive integers" in result.stderr
    assert calls == []


@pytest.mark.parametrize("setting", SETTINGS)
@pytest.mark.parametrize("value", ["1", "10", "007"])
def test_positive_integer_settings_are_accepted(kafka_bin: Path, tmp_path: Path, setting: str, value: str) -> None:
    result, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path, **{setting: value})
    assert result.returncode == 0, result.stderr
    assert calls != []


def test_input_topic_is_required(kafka_bin: Path, tmp_path: Path) -> None:
    result, _ = _run(kafka_bin=kafka_bin, tmp_path=tmp_path, KAFKA_INPUT_TOPIC="")
    assert result.returncode != 0


@pytest.mark.parametrize("var", ["KAFKA_INPUT_TOPIC", "DOCPIPE_EVENT_DLQ_TOPIC"])
@pytest.mark.parametrize("bad_topic", ["--flag", ".leading-dot", "bad topic", "wild*card"])
def test_invalid_topic_names_are_rejected(kafka_bin: Path, tmp_path: Path, var: str, bad_topic: str) -> None:
    result, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path, **{var: bad_topic})
    assert result.returncode == 1
    assert "valid Kafka identifier" in result.stderr
    assert calls == []


@pytest.mark.parametrize("var", ["KAFKA_BOOTSTRAP_SERVERS", "KAFKA_BOOTSTRAP_SERVER"])
def test_bootstrap_server_env_vars_are_honored(kafka_bin: Path, tmp_path: Path, var: str) -> None:
    result, calls = _run(kafka_bin=kafka_bin, tmp_path=tmp_path, **{var: "broker.local:9092"})
    assert result.returncode == 0, result.stderr
    assert calls
    assert all("--bootstrap-server broker.local:9092" in call for call in calls)


def test_core_init_script_creates_no_slack_topic() -> None:
    core_init = (CORE_COMPOSE.parent / "scripts" / "kafka-init.sh").read_text(encoding="utf-8")
    assert "slack" not in core_init.lower()
    assert core_init.count("--create") == 2  # the input topic and its dead-letter topic only


def test_core_files_contain_no_slack_content() -> None:
    event_streaming = REPO_ROOT / "deployments" / "docker" / "event-streaming"
    for path in event_streaming.rglob("*"):
        if path.is_file() and path.suffix in {".yml", ".yaml", ".sh", ".json", ".py", ".example", ".md", ""}:
            assert "slack" not in path.read_text(encoding="utf-8").lower(), path
