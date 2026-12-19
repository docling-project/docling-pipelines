# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Task 1.3: settings validation."""

from pathlib import Path

import pytest

from slack_common.settings import (
    EnvReader,
    HealthSettings,
    KafkaSettings,
    SchemaRegistrySettings,
    SettingsError,
)

PASSWORD = "p4ss-" + "w0rd-value"  # pragma: allowlist secret


def _kafka(**extra: str) -> KafkaSettings:
    return KafkaSettings.from_environment(env={"KAFKA_BOOTSTRAP_SERVERS": "broker:9092", **extra})


def test_kafka_settings_defaults_to_plaintext_without_security_properties() -> None:
    settings = _kafka()
    assert settings.bootstrap_servers == "broker:9092"
    assert settings.security_protocol == "PLAINTEXT"
    assert settings.security_config() == {}


def test_kafka_bootstrap_servers_are_required() -> None:
    with pytest.raises(SettingsError, match="KAFKA_BOOTSTRAP_SERVERS is required"):
        KafkaSettings.from_environment(env={})


def test_kafka_settings_use_the_ingest_worker_variable_names() -> None:
    settings = _kafka(
        KAFKA_SECURITY_PROTOCOL="sasl_ssl",
        KAFKA_SASL_MECHANISM="scram-sha-512",
        KAFKA_SASL_USERNAME="svc",
        KAFKA_SASL_PASSWORD=PASSWORD,
        KAFKA_SSL_CA_LOCATION="/etc/ca.pem",
    )
    assert settings.security_config() == {
        "security.protocol": "SASL_SSL",
        "ssl.ca.location": "/etc/ca.pem",
        "sasl.mechanism": "SCRAM-SHA-512",
        "sasl.username": "svc",
        "sasl.password": PASSWORD,
    }


def test_ssl_without_sasl_only_sets_the_ca() -> None:
    settings = _kafka(KAFKA_SECURITY_PROTOCOL="SSL", KAFKA_SSL_CA_LOCATION="/etc/ca.pem")
    assert settings.security_config() == {"security.protocol": "SSL", "ssl.ca.location": "/etc/ca.pem"}


def test_unsupported_protocol_and_mechanism_are_rejected_without_echoing_values() -> None:
    with pytest.raises(SettingsError, match="KAFKA_SECURITY_PROTOCOL must be one of") as protocol:
        _kafka(KAFKA_SECURITY_PROTOCOL="CARRIER_PIGEON")
    assert "CARRIER_PIGEON" not in str(protocol.value)
    with pytest.raises(SettingsError, match="KAFKA_SASL_MECHANISM must be one of"):
        _kafka(
            KAFKA_SECURITY_PROTOCOL="SASL_PLAINTEXT",
            KAFKA_SASL_MECHANISM="MAGIC",
            KAFKA_SASL_USERNAME="u",
            KAFKA_SASL_PASSWORD=PASSWORD,
        )


def test_sasl_requires_username_and_password() -> None:
    with pytest.raises(SettingsError, match="KAFKA_SASL_USERNAME, KAFKA_SASL_PASSWORD"):
        _kafka(KAFKA_SECURITY_PROTOCOL="SASL_PLAINTEXT")


def test_password_is_not_in_the_repr() -> None:
    settings = _kafka(KAFKA_SECURITY_PROTOCOL="SASL_PLAINTEXT", KAFKA_SASL_USERNAME="svc", KAFKA_SASL_PASSWORD=PASSWORD)
    assert PASSWORD not in repr(settings)
    assert "svc" in repr(settings)


def test_secret_can_come_from_a_file(tmp_path: Path) -> None:
    secret_file = tmp_path / "password"
    secret_file.write_text(PASSWORD + "\n", encoding="utf-8")
    settings = _kafka(
        KAFKA_SECURITY_PROTOCOL="SASL_PLAINTEXT", KAFKA_SASL_USERNAME="svc", KAFKA_SASL_PASSWORD_FILE=str(secret_file)
    )
    assert settings.sasl_password == PASSWORD


def test_unreadable_secret_file_names_the_variable_only(tmp_path: Path) -> None:
    missing = tmp_path / "nope" / "secret"
    with pytest.raises(SettingsError, match="KAFKA_SASL_PASSWORD_FILE does not point to a readable file") as error:
        _kafka(KAFKA_SASL_PASSWORD_FILE=str(missing))
    assert str(missing) not in str(error.value)


def test_schema_registry_settings() -> None:
    settings = SchemaRegistrySettings.from_environment(
        env={"SCHEMA_REGISTRY_URL": "http://sr:8081", "SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO": "u:" + PASSWORD}
    )
    assert settings.client_config() == {
        "url": "http://sr:8081",
        "basic.auth.user.info": "u:" + PASSWORD,
        "basic.auth.credentials.source": "USER_INFO",
    }
    assert PASSWORD not in repr(settings)
    plain = SchemaRegistrySettings.from_environment(
        env={"SCHEMA_REGISTRY_URL": "https://sr", "KAFKA_SSL_CA_LOCATION": "/ca.pem"}
    )
    assert plain.client_config() == {"url": "https://sr", "ssl.ca.location": "/ca.pem"}
    with pytest.raises(SettingsError, match="SCHEMA_REGISTRY_URL is required"):
        SchemaRegistrySettings.from_environment(env={})


def test_health_settings() -> None:
    assert HealthSettings.from_environment(default_port=8081, env={}) == HealthSettings(host="0.0.0.0", port=8081)
    custom = HealthSettings.from_environment(
        default_port=8081, env={"SLACK_HEALTH_HOST": "127.0.0.1", "SLACK_HEALTH_PORT": "0"}
    )
    assert custom == HealthSettings(host="127.0.0.1", port=0)
    with pytest.raises(SettingsError, match="SLACK_HEALTH_PORT must be between 0 and 65535"):
        HealthSettings.from_environment(default_port=8081, env={"SLACK_HEALTH_PORT": "70000"})


def test_env_reader_integer_number_and_flag_validation() -> None:
    reader = EnvReader({"I": "5", "BAD_I": "x", "LOW": "0", "N": "2.5", "BAD_N": "abc", "ZERO": "0", "INF": "inf"})
    assert reader.integer("I", default=1) == 5
    assert reader.integer("MISSING", default=7) == 7
    with pytest.raises(SettingsError, match="BAD_I must be an integer"):
        reader.integer("BAD_I", default=1)
    with pytest.raises(SettingsError, match="LOW must be >= 1"):
        reader.integer("LOW", default=1)
    assert reader.number("N", default=1.0) == 2.5
    assert reader.number("MISSING", default=1.5) == 1.5
    for name in ("BAD_N", "ZERO", "INF"):
        with pytest.raises(SettingsError, match=f"{name} must be a number"):
            reader.number(name, default=1.0)


@pytest.mark.parametrize(("raw", "expected"), [("true", True), ("ON", True), ("0", False), ("No", False), ("", True)])
def test_env_reader_flag(raw: str, expected: bool) -> None:
    assert EnvReader({"F": raw}).flag("F", default=True) is expected


def test_env_reader_flag_rejects_garbage_and_defaults_to_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SettingsError, match="F must be a boolean"):
        EnvReader({"F": "maybe"}).flag("F", default=True)
    monkeypatch.setenv("SLACK_TEST_ONLY_VARIABLE", " value ")
    assert EnvReader().get("SLACK_TEST_ONLY_VARIABLE") == "value"
