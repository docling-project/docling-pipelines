"""Task 1.3 / 2.2: bridge settings and the producer configuration they imply."""

import pytest

from slack_bridge.settings import MAX_DELIVERY_TIMEOUT_MS, SLACK_ACK_WINDOW_MS, BridgeSettings
from slack_common.kafka import producer_config
from slack_common.settings import SettingsError
from slack_common.testing import FAKE_APP_TOKEN

ENV = {"KAFKA_BOOTSTRAP_SERVERS": "broker:9092", "SLACK_APP_TOKEN": FAKE_APP_TOKEN}


def test_defaults_and_secret_exclusion() -> None:
    settings = BridgeSettings.from_environment(env=ENV)
    assert settings.raw_topic == "slack.raw"
    assert settings.delivery_timeout_ms == 2000
    assert FAKE_APP_TOKEN not in repr(settings)
    assert settings.health.port == 8081


def test_delivery_timeout_must_fit_inside_the_slack_window() -> None:
    assert MAX_DELIVERY_TIMEOUT_MS < SLACK_ACK_WINDOW_MS
    settings = BridgeSettings.from_environment(env={**ENV, "SLACK_BRIDGE_DELIVERY_TIMEOUT_MS": "2500"})
    assert settings.delivery_timeout_ms == 2500
    with pytest.raises(SettingsError, match="SLACK_BRIDGE_DELIVERY_TIMEOUT_MS must be between 100 and 2500"):
        BridgeSettings.from_environment(env={**ENV, "SLACK_BRIDGE_DELIVERY_TIMEOUT_MS": "3000"})


def test_missing_token_is_rejected_by_name() -> None:
    with pytest.raises(SettingsError, match="SLACK_APP_TOKEN is required"):
        BridgeSettings.from_environment(env={"KAFKA_BOOTSTRAP_SERVERS": "b:9092"})


def test_wrong_token_kind_is_rejected_without_echoing_it() -> None:
    bot_token = "xoxb-" + "0000000000-" + "f" * 24  # pragma: allowlist secret
    with pytest.raises(SettingsError) as info:
        BridgeSettings.from_environment(env={**ENV, "SLACK_APP_TOKEN": bot_token})
    assert bot_token not in str(info.value)
    assert "app-level token" in str(info.value)


def test_token_can_come_from_a_mounted_file(tmp_path: pytest.TempPathFactory) -> None:
    token_file = tmp_path / "token"  # type: ignore[operator]
    token_file.write_text(FAKE_APP_TOKEN + "\n", encoding="utf-8")
    env = {"KAFKA_BOOTSTRAP_SERVERS": "b:9092", "SLACK_APP_TOKEN_FILE": str(token_file)}
    assert BridgeSettings.from_environment(env=env).app_token == FAKE_APP_TOKEN


def test_producer_configuration_is_durable_and_bounded() -> None:
    settings = BridgeSettings.from_environment(env=ENV)
    config = producer_config(settings=settings.kafka, overrides=settings.producer_overrides(), client_id="slack-bridge")
    assert config["acks"] == "all"
    assert config["enable.idempotence"] is True
    assert config["delivery.timeout.ms"] == 2000
    assert config["delivery.timeout.ms"] < SLACK_ACK_WINDOW_MS
    assert config["request.timeout.ms"] <= config["delivery.timeout.ms"]
