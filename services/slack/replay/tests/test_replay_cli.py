# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for ``slack-replay-consumer`` CLI entry point and settings."""

import os
import signal
from typing import Any

import pytest

from slack_common.startup import EXIT_APP_TOKEN_CONFIGURED
from slack_common.testing import FAKE_APP_TOKEN, FakeConsumer, FakeProducer
from slack_replay.cli import (
    EXIT_CONFIG,
    EXIT_OK,
    build_kafka_consumer,
    build_kafka_producer,
    build_scan_consumer,
    main,
    run_service,
)
from slack_replay.service import SlackReplayConsumerService
from slack_replay.settings import ReplaySettings


def test_refuses_an_app_level_token_without_echoing_it(capsys: pytest.CaptureFixture[str]) -> None:
    """CLI refuses to run when SLACK_APP_TOKEN is configured."""
    with pytest.raises(SystemExit) as exit_info:
        main([], env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED
    assert FAKE_APP_TOKEN not in capsys.readouterr().err


def test_cli_handles_invalid_settings() -> None:
    """CLI exits with EXIT_CONFIG when invalid settings are provided."""
    exit_code = main([], env={"SLACK_REPLAY_MAX_REPLAYS": "invalid_int"})
    assert exit_code == EXIT_CONFIG


def test_replay_settings_from_environment() -> None:
    """Test loading replay settings from environment variables."""
    settings = ReplaySettings.from_environment(
        env={
            "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
            "KAFKA_INPUT_TOPIC": "custom.input",
            "DOCPIPE_EVENT_DLQ_TOPIC": "custom.input.dlq",
            "SLACK_REPLAY_MAX_REPLAYS": "5",
            "SLACK_REPLAY_RATE_PER_SECOND": "25.0",
        }
    )
    assert settings.input_topic == "custom.input"
    assert settings.dlq_topic == "custom.input.dlq"
    assert settings.max_replays == 5
    assert settings.rate_per_second == 25.0


def test_builders_and_run_service() -> None:
    """Test builders and run_service with fake consumer, producer, and scan consumer."""
    settings = ReplaySettings.from_environment(
        env={"SLACK_HEALTH_PORT": "0", "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092"}
    )
    consumer = build_kafka_consumer(settings)
    producer = build_kafka_producer(settings)
    scan_consumer = build_scan_consumer(settings)
    consumer.close()
    scan_consumer.close()
    producer.flush(0)

    fake_consumer = FakeConsumer()
    fake_producer = FakeProducer()
    fake_scan_consumer = FakeConsumer()

    original_poll = fake_consumer.poll

    def poll(timeout: float = -1) -> Any:
        msg = original_poll(timeout)
        if msg is None:
            os.kill(os.getpid(), signal.SIGTERM)
        return msg

    fake_consumer.poll = poll  # type: ignore[method-assign]

    previous = signal.getsignal(signal.SIGTERM)
    try:
        exit_code = run_service(
            settings=settings,
            consumer=fake_consumer,
            producer=fake_producer,
            scan_consumer=fake_scan_consumer,
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    assert exit_code == EXIT_OK
    assert fake_consumer.closed is True
    assert fake_scan_consumer.closed is True
    assert fake_producer.flushes == [5.0]


def test_the_scan_consumer_uses_the_group_that_the_acl_file_grants(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scanner reads with the replay group id, the only group `acl/kafka-acls.yaml` grants Read on."""
    captured: dict[str, Any] = {}
    monkeypatch.setattr("slack_replay.cli.build_consumer", lambda *, config: captured.update(config) or FakeConsumer())
    settings = ReplaySettings.from_environment(env={"KAFKA_BOOTSTRAP_SERVERS": "localhost:9092"})

    build_scan_consumer(settings)

    assert captured["group.id"] == settings.group_id == "slack-replay-consumer"


def test_the_replay_input_topic_defaults_to_the_core_ingest_default() -> None:
    settings = ReplaySettings.from_environment(env={"KAFKA_BOOTSTRAP_SERVERS": "localhost:9092"})

    assert settings.input_topic == "docpipe-input"
    assert settings.dlq_topic == "docpipe-input.dlq"


def test_signals_only_flag_a_stop_and_the_shutdown_happens_after_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = ReplaySettings.from_environment(
        env={"SLACK_HEALTH_PORT": "0", "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092"}
    )
    consumer = FakeConsumer()
    original_poll = consumer.poll
    state: dict[str, bool] = {"in_poll": False, "stopped_in_poll": True}

    def poll(timeout: float = -1) -> Any:
        state["in_poll"] = True
        try:
            msg = original_poll(timeout)
            if msg is None:
                os.kill(os.getpid(), signal.SIGTERM)
            return msg
        finally:
            state["in_poll"] = False

    consumer.poll = poll  # type: ignore[method-assign]
    original_stop = SlackReplayConsumerService.stop

    def stop(self: SlackReplayConsumerService) -> None:
        state["stopped_in_poll"] = state["in_poll"]
        original_stop(self)

    monkeypatch.setattr(SlackReplayConsumerService, "stop", stop)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        exit_code = run_service(
            settings=settings, consumer=consumer, producer=FakeProducer(), scan_consumer=FakeConsumer()
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    assert exit_code == EXIT_OK
    assert state["stopped_in_poll"] is False
    assert consumer.closed is True
