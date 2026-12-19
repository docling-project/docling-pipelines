"""Task 1.4 and the router wiring: the app-token guard, settings, and the command line."""

import os
import signal
from typing import Any

import pytest

from slack_common.settings import SettingsError
from slack_common.startup import EXIT_APP_TOKEN_CONFIGURED
from slack_common.testing import FAKE_APP_TOKEN, FAKE_BOT_TOKEN, FakeConsumer, FakeProducer
from slack_router.cli import (
    EXIT_CONFIG,
    build_kafka_consumer,
    build_kafka_producer,
    build_serializer,
    build_slack,
    main,
    parse_arguments,
)
from slack_router.settings import RouterSettings
from slack_router.testing import ENV, FakeSlack, envelope_of, message_event, question_serializer, raw_record


def test_exits_with_an_error_that_does_not_echo_the_token(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([], env={**ENV, "SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED
    output = capsys.readouterr().err + caplog.text + str(exit_info.value)
    assert FAKE_APP_TOKEN not in output
    assert "SLACK_APP_TOKEN" in caplog.text  # the variable name is reported


def test_the_guard_runs_before_any_other_setting_is_read() -> None:
    with pytest.raises(SystemExit):
        main(["--ingest-only"], env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})  # no Kafka or bot token configured


def test_the_guard_also_covers_an_app_token_under_another_name() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main([], env={**ENV, "SOMETHING_ELSE": FAKE_APP_TOKEN})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED


def test_settings_defaults_and_the_fixed_consumer_group() -> None:
    settings = RouterSettings.from_environment(env=ENV)
    assert settings.group_id == "slack-router"
    assert settings.raw_topic == "slack.raw"
    assert settings.questions_topic == "slack.questions"
    assert settings.input_topic == "docpipe-input"
    assert settings.health.port == 8082
    assert not settings.ingest_only


def test_settings_overrides() -> None:
    settings = RouterSettings.from_environment(
        env={
            **ENV,
            "KAFKA_INPUT_TOPIC": "custom-input",
            "SLACK_ROUTER_INGEST_ONLY": "true",
            "SLACK_ROUTER_DELIVERY_TIMEOUT_SECONDS": "5",
            "SLACK_LOG_LEVEL": "debug",
        }
    )
    assert settings.input_topic == "custom-input"
    assert settings.ingest_only
    assert settings.delivery_timeout_seconds == 5.0
    assert settings.log_level == "DEBUG"


def test_settings_require_the_bot_token_and_never_show_it() -> None:
    env = {key: value for key, value in ENV.items() if key != "SLACK_BOT_TOKEN"}
    with pytest.raises(SettingsError, match="SLACK_BOT_TOKEN is required"):
        RouterSettings.from_environment(env=env)
    settings = RouterSettings.from_environment(env=ENV)
    assert FAKE_BOT_TOKEN not in repr(settings)
    assert settings.bot_token == FAKE_BOT_TOKEN


def test_settings_read_the_bot_token_from_a_file(tmp_path: Any) -> None:
    secret = tmp_path / "bot-token"
    secret.write_text(FAKE_BOT_TOKEN + "\n", encoding="utf-8")
    env = {key: value for key, value in ENV.items() if key != "SLACK_BOT_TOKEN"}
    assert RouterSettings.from_environment(env={**env, "SLACK_BOT_TOKEN_FILE": str(secret)}).bot_token == FAKE_BOT_TOKEN


def test_the_command_line_accepts_ingest_only() -> None:
    assert parse_arguments(["--ingest-only"]).ingest_only
    assert not parse_arguments([]).ingest_only


def test_invalid_configuration_exits_with_the_config_status(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([], env={"KAFKA_BOOTSTRAP_SERVERS": "broker:9092"}) == EXIT_CONFIG
    assert "SLACK_BOT_TOKEN is required" in capsys.readouterr().err


class _CliRig:
    """The CLI over fakes; the consumer asks the process to stop (SIGTERM) once its queue is drained."""

    def __init__(self) -> None:
        self.slack = FakeSlack()
        self.consumer = FakeConsumer()
        self.producer = FakeProducer()
        self.settings: list[RouterSettings] = []

    def run(self, argv: list[str], **env: str) -> int:
        return main(
            argv,
            env={**ENV, "SLACK_HEALTH_PORT": "0", "SLACK_HEALTH_HOST": "127.0.0.1", **env},
            slack_factory=lambda settings: self.slack,
            consumer_factory=self._consumer,
            producer_factory=lambda settings: self.producer,
            serializer_factory=lambda settings: question_serializer(),
            lag_sampler_factory=lambda settings, metrics: None,
        )

    def _consumer(self, settings: RouterSettings) -> FakeConsumer:
        self.settings.append(settings)
        original_poll = self.consumer.poll

        def poll(timeout: float = -1) -> Any:
            message = original_poll(timeout)
            if message is None:
                os.kill(os.getpid(), signal.SIGTERM)
            return message

        self.consumer.poll = poll  # type: ignore[method-assign]
        return self.consumer


def test_cli_runs_the_service_with_ingest_only_and_stops_on_sigterm() -> None:
    rig = _CliRig()
    rig.consumer.add(raw_record(envelope_of(message_event(text="<@UBOT> a question?"))))
    rig.consumer.add(raw_record(envelope_of(message_event(ts="1700000009.000100")), offset=1))
    previous = signal.getsignal(signal.SIGTERM)
    try:
        code = rig.run(["--ingest-only"])
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)
    assert code == 0
    assert rig.settings[0].ingest_only
    assert rig.settings[0].group_id == "slack-router"
    assert [record.topic for record in rig.producer.records] == ["docpipe-input"]  # the mention made no question
    assert rig.consumer.closed
    assert [commit[2] for commit in rig.consumer.commits] == [1, 2]


def test_real_builders_create_clients_without_connecting() -> None:
    settings = RouterSettings.from_environment(env={**ENV, "KAFKA_BOOTSTRAP_SERVERS": "localhost:1"})
    consumer = build_kafka_consumer(settings)
    producer = build_kafka_producer(settings)
    consumer.close()
    assert producer.flush(0) == 0
    assert build_slack(settings) is not None


def test_serializer_needs_a_reachable_schema_registry() -> None:
    settings = RouterSettings.from_environment(env={**ENV, "SCHEMA_REGISTRY_URL": "http://127.0.0.1:1"})
    with pytest.raises(Exception, match=r"."):
        build_serializer(settings)
