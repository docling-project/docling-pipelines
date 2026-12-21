# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the slack-answerer CLI."""

import os
import signal
from typing import Any

import pytest

from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.adapters.postgres_lease import PostgresQuestionLeaseAdapter
from slack_answerer.cli import (
    EXIT_CONFIG,
    EXIT_OK,
    build_flow_resolver,
    build_kafka_consumer,
    build_kafka_producer,
    build_lease_adapter,
    build_llm,
    build_milvus_client,
    build_vector_reader,
    main,
    release_lease,
    run_service,
)
from slack_answerer.service import SlackAnswererService
from slack_answerer.settings import AnswererSettings
from slack_common.metrics import MetricsRegistry
from slack_common.settings import SettingsError
from slack_common.startup import EXIT_APP_TOKEN_CONFIGURED
from slack_common.testing import FAKE_APP_TOKEN, FakeConsumer, FakeProducer


def _flow_resolver(_routing_key: str) -> dict[str, Any] | None:
    return {
        "flow_name": "slack-rag-kafka-milvus",
        "flow": [
            {
                "type": "embeddings",
                "config": {"provider": "huggingface", "provider_config": {"model_id": "BAAI/bge-base-en-v1.5"}},
            }
        ],
    }


ENV = {"KAFKA_BOOTSTRAP_SERVERS": "localhost:9092", "SLACK_BOT_TOKEN": "xoxb-fake", "SLACK_HEALTH_PORT": "0"}


def test_exits_with_an_error_that_does_not_echo_the_token(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(argv=[], env={"SLACK_APP_TOKEN": FAKE_APP_TOKEN})
    assert exit_info.value.code == EXIT_APP_TOKEN_CONFIGURED
    output = capsys.readouterr().err + caplog.text + str(exit_info.value)
    assert FAKE_APP_TOKEN not in output
    assert "SLACK_APP_TOKEN" in caplog.text


def test_missing_required_settings_exits_with_config_error(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    code = main(argv=[], env={})
    assert code == EXIT_CONFIG
    output = capsys.readouterr().err + caplog.text
    assert "Configuration error" in output


def test_release_lease_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    lease_adapter = InMemoryLeaseAdapter()
    lease_adapter.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="h1", ttl_seconds=60.0)

    env = {
        "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
        "SLACK_BOT_TOKEN": "xoxb-fake",
    }
    settings = AnswererSettings.from_environment(env=env)

    code = release_lease(
        settings=settings,
        team_id="T1",
        channel_id="C1",
        message_ts="100.0",
        lease_port=lease_adapter,
    )
    assert code == EXIT_OK
    assert "Released lease for T1:C1:100.0" in capsys.readouterr().out

    # Releasing non-existent lease
    code2 = release_lease(
        settings=settings,
        team_id="T1",
        channel_id="C1",
        message_ts="999.0",
        lease_port=lease_adapter,
    )
    assert code2 == EXIT_OK
    assert "No active or completed lease found" in capsys.readouterr().out


def test_main_runs_release_lease_cli(capsys: pytest.CaptureFixture[str]) -> None:
    env = {
        "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
        "SLACK_BOT_TOKEN": "xoxb-fake",
    }
    code = main(
        argv=["release-lease", "--team", "T1", "--channel", "C1", "--message-ts", "100.0"],
        env=env,
    )
    assert code == EXIT_OK


def test_builders_and_run_service() -> None:
    env = {
        "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
        "SLACK_BOT_TOKEN": "xoxb-fake",
        "SLACK_HEALTH_PORT": "0",
    }
    settings = AnswererSettings.from_environment(env=env)

    consumer = build_kafka_consumer(settings)
    producer = build_kafka_producer(settings)
    consumer.close()
    producer.flush(0)
    lease_adapter = build_lease_adapter(settings)
    assert isinstance(lease_adapter, InMemoryLeaseAdapter)

    # Test postgres lease adapter builder with DB URL
    settings_pg = AnswererSettings.from_environment(env={**env, "DATABASE_URL": "sqlite:///:memory:"})
    lease_adapter_pg = build_lease_adapter(settings_pg)
    assert isinstance(lease_adapter_pg, PostgresQuestionLeaseAdapter)

    fake_consumer = FakeConsumer()
    fake_producer = FakeProducer()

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
            lease_port=lease_adapter,
            milvus_client=object(),
            flow_resolver=_flow_resolver,
            llm=lambda prompt: "Mock Answer",
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    assert exit_code == EXIT_OK


def test_the_default_flow_resolver_is_the_docpipe_api_and_needs_its_url() -> None:
    with pytest.raises(SettingsError, match="DOCPIPE_API_URL"):
        build_flow_resolver(settings=AnswererSettings.from_environment(env=ENV))

    settings = AnswererSettings.from_environment(env={**ENV, "DOCPIPE_API_URL": "http://docpipe:8080"})
    assert callable(build_flow_resolver(settings=settings))

    with pytest.raises(SettingsError, match="DOCPIPE_API_URL is invalid"):
        build_flow_resolver(settings=AnswererSettings.from_environment(env={**ENV, "DOCPIPE_API_URL": "ftp://x"}))


def test_startup_does_not_run_with_a_stub_flow_when_no_flow_lookup_is_configured() -> None:
    settings = AnswererSettings.from_environment(env=ENV)

    with pytest.raises(SettingsError, match="DOCPIPE_API_URL"):
        run_service(
            settings=settings,
            consumer=FakeConsumer(),
            producer=FakeProducer(),
            milvus_client=object(),
            llm=lambda prompt: "x",
        )


def test_main_turns_a_startup_failure_into_a_config_exit_without_echoing_secrets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(argv=["run"], env={**ENV, "DOCPIPE_API_URL": "http://127.0.0.1:9", "MILVUS_URI": "http://127.0.0.1:9"})

    assert code == EXIT_CONFIG
    output = capsys.readouterr().err
    assert "Startup failed" in output
    assert "xoxb-fake" not in output


def test_a_missing_flow_mapping_fails_startup_naming_the_routing_key() -> None:
    settings = AnswererSettings.from_environment(env=ENV)

    with pytest.raises(Exception, match=r"slack\.ingest"):
        run_service(
            settings=settings,
            consumer=FakeConsumer(),
            producer=FakeProducer(),
            milvus_client=object(),
            flow_resolver=lambda _key: None,
            llm=lambda prompt: "x",
        )


def test_a_llm_that_cannot_be_created_fails_startup_instead_of_posting_placeholder_answers() -> None:
    settings = AnswererSettings.from_environment(env={**ENV, "SLACK_LLM_PROVIDER": "no-such-provider"})

    with pytest.raises(SettingsError, match="no-such-provider"):
        build_llm(settings=settings)


def test_an_unreachable_milvus_fails_startup() -> None:
    settings = AnswererSettings.from_environment(env={**ENV, "MILVUS_URI": "/nonexistent-dir-for-test/milvus.db"})

    with pytest.raises(SettingsError, match="cannot connect to Milvus"):
        build_milvus_client(settings=settings)


def test_the_vector_reader_follows_the_configured_provider() -> None:
    settings = AnswererSettings.from_environment(env=ENV)
    assert build_vector_reader(settings=settings, milvus_client=object(), metrics=MetricsRegistry()) is not None

    unsupported = AnswererSettings(
        kafka=settings.kafka, health=settings.health, bot_token="x", vector_db_provider="weaviate"
    )
    with pytest.raises(SettingsError, match="weaviate"):
        build_vector_reader(settings=unsupported, milvus_client=object(), metrics=MetricsRegistry())


def test_an_unsupported_vector_db_provider_in_the_environment_fails_naming_the_provider() -> None:
    with pytest.raises(SettingsError, match="weaviate"):
        AnswererSettings.from_environment(env={**ENV, "SLACK_VECTOR_DB_PROVIDER": "Weaviate"})

    assert (
        AnswererSettings.from_environment(env={**ENV, "SLACK_VECTOR_DB_PROVIDER": "MILVUS"}).vector_db_provider
        == "milvus"
    )
    assert AnswererSettings.from_environment(env=ENV).vector_db_provider == "milvus"


def test_secrets_are_not_part_of_the_settings_repr() -> None:
    env = {
        **ENV,
        "DATABASE_URL": "postgresql://slack:pw-" + "q" * 8 + "@db/slack",  # pragma: allowlist secret
        "DOCPIPE_API_TOKEN": "tok-" + "q" * 8,
    }
    text = repr(AnswererSettings.from_environment(env=env))

    assert "xoxb-fake" not in text
    assert "pw-qqqqqqqq" not in text
    assert "tok-qqqqqqqq" not in text


def test_signals_only_flag_a_stop_and_the_shutdown_happens_after_the_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    consumer = FakeConsumer()
    original_poll = consumer.poll
    state = {"in_poll": False, "stopped_in_poll": None}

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
    original_stop = SlackAnswererService.stop

    def stop(self: SlackAnswererService) -> None:
        state["stopped_in_poll"] = state["in_poll"]
        original_stop(self)

    monkeypatch.setattr(SlackAnswererService, "stop", stop)
    settings = AnswererSettings.from_environment(env=ENV)
    previous = signal.getsignal(signal.SIGTERM)
    try:
        exit_code = run_service(
            settings=settings,
            consumer=consumer,
            producer=FakeProducer(),
            lease_port=InMemoryLeaseAdapter(),
            milvus_client=object(),
            flow_resolver=_flow_resolver,
            llm=lambda prompt: "x",
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    assert exit_code == EXIT_OK
    assert state["stopped_in_poll"] is False
    assert consumer.closed is True


def test_bot_token_is_required_for_run_but_not_for_release_lease(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SettingsError, match="SLACK_BOT_TOKEN"):
        AnswererSettings.from_environment(env={"KAFKA_BOOTSTRAP_SERVERS": "localhost:9092"})

    # release-lease operates with only DATABASE_URL (or even empty for in-memory) and without SLACK_BOT_TOKEN/Kafka
    code = main(
        argv=["release-lease", "--team", "T1", "--channel", "C1", "--message-ts", "100.0"],
        env={},
    )
    assert code == EXIT_OK
    assert "No active or completed lease found" in capsys.readouterr().out


def test_default_holder_id_includes_hostname_and_pid() -> None:
    import socket

    settings = AnswererSettings.from_environment(env=ENV)
    assert settings.holder_id == f"{socket.gethostname()}-{os.getpid()}"


def test_token_budget_is_wired_into_answer_service_and_resources_are_cleaned_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_budget: list[int] = []
    original_init = SlackAnswererService.__init__

    def spy_init(self: SlackAnswererService, **kwargs: Any) -> None:
        captured_budget.append(kwargs["answer_service"]._prompt_builder._max_tokens)
        original_init(self, **kwargs)

    monkeypatch.setattr(SlackAnswererService, "__init__", spy_init)

    consumer = FakeConsumer()
    producer = FakeProducer()

    def poll(timeout: float = -1) -> Any:
        del timeout
        os.kill(os.getpid(), signal.SIGTERM)
        return None

    consumer.poll = poll  # type: ignore[method-assign]
    settings = AnswererSettings.from_environment(env={**ENV, "SLACK_ANSWERER_TOKEN_BUDGET": "1234"})
    previous = signal.getsignal(signal.SIGTERM)
    try:
        code = run_service(
            settings=settings,
            consumer=consumer,
            producer=producer,
            lease_port=InMemoryLeaseAdapter(),
            milvus_client=object(),
            flow_resolver=_flow_resolver,
            llm=lambda prompt: "ok",
        )
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)

    assert code == EXIT_OK
    assert captured_budget == [1234]
    assert producer.flushes == [5.0]
