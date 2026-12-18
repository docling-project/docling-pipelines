# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for event streaming connection settings builder and validation."""

import pytest

from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.core.event_streaming.connection import EventStreamingConnectionSettings


def test_connection_settings_from_environment_plaintext(monkeypatch) -> None:
    """Load plaintext Kafka connection settings."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")

    settings = EventStreamingConnectionSettings.from_environment()

    assert settings.bootstrap_servers == "kafka:9092"
    assert settings.topic == "my-input"
    assert settings.group_id == "my-group"
    assert settings.schema_registry_url == "http://registry:8081"
    assert settings.dlq_topic == "my-input.dlq"
    assert settings.security_protocol == "PLAINTEXT"
    assert settings.max_poll_interval_ms == 300000
    assert settings.execution_timeout_seconds == 240.0
    assert settings.stop_timeout_seconds == 270.0

    consumer_config = settings.get_consumer_config()
    assert consumer_config["bootstrap.servers"] == "kafka:9092"
    assert consumer_config["group.id"] == "my-group"
    assert consumer_config["partition.assignment.strategy"] == "cooperative-sticky"
    assert "security.protocol" not in consumer_config


def test_connection_settings_from_environment_tls_and_sasl(monkeypatch) -> None:
    """Load SASL_SSL configuration with custom DLQ topic, CA location, and basic auth."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "secure-kafka:9093")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "secure-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "secure-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "https://secure-registry:8081")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_DLQ_TOPIC, "custom.dlq")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, "SASL_SSL")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_MECHANISM, "SCRAM-SHA-512")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_USERNAME, "alice")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_PASSWORD, "secret123")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SSL_CA_LOCATION, "/certs/ca.pem")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO, "user:pass")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS, "600000")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS, "400.0")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS, "450.0")

    settings = EventStreamingConnectionSettings.from_environment()

    assert settings.dlq_topic == "custom.dlq"
    assert settings.security_protocol == "SASL_SSL"
    assert settings.sasl_mechanism == "SCRAM-SHA-512"
    assert settings.sasl_username == "alice"
    assert settings.sasl_password == "secret123"  # pragma: allowlist secret
    assert settings.ssl_ca_location == "/certs/ca.pem"
    assert settings.schema_registry_basic_auth_user_info == "user:pass"
    assert settings.max_poll_interval_ms == 600000
    assert settings.execution_timeout_seconds == 400.0
    assert settings.stop_timeout_seconds == 450.0

    consumer_config = settings.get_consumer_config()
    assert consumer_config["security.protocol"] == "SASL_SSL"
    assert consumer_config["sasl.mechanism"] == "SCRAM-SHA-512"
    assert consumer_config["sasl.username"] == "alice"
    assert consumer_config["sasl.password"] == "secret123"  # pragma: allowlist secret
    assert consumer_config["ssl.ca.location"] == "/certs/ca.pem"

    producer_config = settings.get_producer_config()
    assert producer_config["acks"] == "all"
    assert producer_config["enable.idempotence"] is True
    assert producer_config["security.protocol"] == "SASL_SSL"

    registry_config = settings.get_schema_registry_config()
    assert registry_config["url"] == "https://secure-registry:8081"
    assert registry_config["basic.auth.user.info"] == "user:pass"
    assert registry_config["basic.auth.credentials.source"] == "USER_INFO"
    assert registry_config["ssl.ca.location"] == "/certs/ca.pem"


def test_connection_settings_validation_missing_required(monkeypatch) -> None:
    """Fail startup if required settings are missing."""
    monkeypatch.delenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, raising=False)
    monkeypatch.delenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, raising=False)
    monkeypatch.delenv(EnvironmentVariables.KAFKA_GROUP_ID, raising=False)
    monkeypatch.delenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, raising=False)

    with pytest.raises(ValueError, match=r"Kafka event streaming requires:"):
        EventStreamingConnectionSettings.from_environment()


def test_connection_settings_validation_unsupported_protocol(monkeypatch) -> None:
    """Fail startup on unsupported security protocol."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, "KERBEROS_V5")

    with pytest.raises(ValueError, match=r"Unsupported KAFKA_SECURITY_PROTOCOL: 'KERBEROS_V5'"):
        EventStreamingConnectionSettings.from_environment()


def test_connection_settings_validation_missing_sasl_credentials(monkeypatch) -> None:
    """Fail startup if SASL protocol is selected but username or password is missing."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, "SASL_PLAINTEXT")
    monkeypatch.delenv(EnvironmentVariables.KAFKA_SASL_USERNAME, raising=False)
    monkeypatch.delenv(EnvironmentVariables.KAFKA_SASL_PASSWORD, raising=False)

    with pytest.raises(
        ValueError, match=r"Kafka SASL configuration requires: KAFKA_SASL_USERNAME, KAFKA_SASL_PASSWORD"
    ):
        EventStreamingConnectionSettings.from_environment()


def test_connection_settings_validation_unsupported_sasl_mechanism(monkeypatch) -> None:
    """Fail startup on unsupported SASL mechanism."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, "SASL_SSL")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_USERNAME, "alice")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_PASSWORD, "secret123")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_MECHANISM, "DIGEST-MD5")

    with pytest.raises(ValueError, match=r"Unsupported KAFKA_SASL_MECHANISM: 'DIGEST-MD5'"):
        EventStreamingConnectionSettings.from_environment()


def test_connection_settings_validation_timeouts(monkeypatch) -> None:
    """Validate ordering rules for max poll interval, execution timeout, and stop timeout."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")

    # Execution timeout >= max poll interval (in seconds)
    monkeypatch.setenv(EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS, "100000")  # 100s
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS, "120.0")

    with pytest.raises(ValueError, match=r"DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS.*must be strictly less than"):
        EventStreamingConnectionSettings.from_environment()

    # Stop timeout <= execution timeout
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS, "50.0")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS, "40.0")

    with pytest.raises(ValueError, match=r"DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS.*must be strictly greater than"):
        EventStreamingConnectionSettings.from_environment()


@pytest.mark.parametrize("invalid_val", ["inf", "-inf", "nan", "Infinity", "-Infinity", "NaN"])
def test_connection_settings_validation_non_finite_execution_timeout(monkeypatch, invalid_val: str) -> None:
    """Fail startup if execution timeout is non-finite (inf or nan)."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS, invalid_val)

    with pytest.raises(ValueError, match=r"Invalid DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS: must be a positive number"):
        EventStreamingConnectionSettings.from_environment()


@pytest.mark.parametrize("invalid_val", ["inf", "-inf", "nan", "Infinity", "-Infinity", "NaN"])
def test_connection_settings_validation_non_finite_stop_timeout(monkeypatch, invalid_val: str) -> None:
    """Fail startup if stop timeout is non-finite (inf or nan)."""
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS, invalid_val)

    with pytest.raises(ValueError, match=r"Invalid DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS: must be a positive number"):
        EventStreamingConnectionSettings.from_environment()


def test_connection_settings_password_never_leaked_in_error_message(monkeypatch) -> None:
    """Ensure sensitive credentials like passwords are not echoed in validation errors."""
    super_secret = "SUPER_SECRET_PASSWORD_12345"  # pragma: allowlist secret
    monkeypatch.setenv(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS, "kafka:9092")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_INPUT_TOPIC, "my-input")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_GROUP_ID, "my-group")
    monkeypatch.setenv(EnvironmentVariables.SCHEMA_REGISTRY_URL, "http://registry:8081")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, "SASL_PLAINTEXT")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_USERNAME, "alice")
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_PASSWORD, super_secret)
    monkeypatch.setenv(EnvironmentVariables.KAFKA_SASL_MECHANISM, "UNSUPPORTED_MECH")

    try:
        EventStreamingConnectionSettings.from_environment()
        pytest.fail("Expected ValueError on unsupported mechanism")
    except ValueError as exc:
        err_text = str(exc)
        assert super_secret not in err_text
        assert "UNSUPPORTED_MECH" in err_text
