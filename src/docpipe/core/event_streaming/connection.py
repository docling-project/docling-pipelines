# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Shared connection configuration and validation for Kafka and Schema Registry."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any

from docpipe.core.constants.constants import EnvironmentVariables
from docpipe.integrations.secrets.registry import register_secret
from docpipe.integrations.secrets.secret_provider import resolve_value
from docpipe.integrations.secrets.secret_value import SecretValue, reveal_value

SUPPORTED_SECURITY_PROTOCOLS = frozenset({"PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"})
SUPPORTED_SASL_MECHANISMS = frozenset({"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512", "GSSAPI", "OAUTHBEARER"})
PASSWORD_SASL_MECHANISMS = frozenset({"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512"})

DEFAULT_MAX_POLL_INTERVAL_MS = 300000
MIN_MAX_POLL_INTERVAL_MS = 45000


def _resolve_env_str(*, name: str, default: str = "") -> str:
    """Read a non-secret environment variable and resolve any vault reference."""
    val = os.getenv(name, default).strip()
    if val:
        resolved = resolve_value(val)
        return str(resolved).strip() if resolved is not None else ""
    return ""


def _wrap_and_register_secret(*, value: SecretValue | str | None, split_basic_auth: bool = False) -> SecretValue | None:
    """Wrap a non-empty credential in ``SecretValue`` and register it with the scrubber."""
    if value is None:
        return None
    raw = reveal_value(value) if isinstance(value, SecretValue) else value
    cleaned = str(raw).strip() if raw is not None else ""
    if not cleaned:
        return None

    register_secret(run_id=None, value=cleaned)
    if split_basic_auth and ":" in cleaned:
        _, _, password_part = cleaned.partition(":")
        if password_part:
            register_secret(run_id=None, value=password_part)

    return value if isinstance(value, SecretValue) else SecretValue(value=cleaned)


def _resolve_env_secret(*, name: str, split_basic_auth: bool = False) -> SecretValue | None:
    """Read a secret environment variable, resolve any vault reference, and keep it opaque."""
    val = os.getenv(name, "").strip()
    if not val:
        return None
    resolved = resolve_value(val)
    return _wrap_and_register_secret(value=resolved, split_basic_auth=split_basic_auth)


@dataclass(frozen=True)
class EventStreamingConnectionSettings:
    """Validated connection and execution settings for Kafka and Schema Registry."""

    bootstrap_servers: str
    topic: str
    group_id: str
    schema_registry_url: str
    dlq_topic: str
    security_protocol: str
    sasl_mechanism: str
    sasl_username: str
    sasl_password: SecretValue | str | None = field(default=None, repr=False)
    ssl_ca_location: str = ""
    schema_registry_basic_auth_user_info: SecretValue | str | None = field(default=None, repr=False)
    max_poll_interval_ms: int = DEFAULT_MAX_POLL_INTERVAL_MS
    execution_timeout_seconds: float = 0.80 * (DEFAULT_MAX_POLL_INTERVAL_MS / 1000.0)
    stop_timeout_seconds: float = (0.80 * (DEFAULT_MAX_POLL_INTERVAL_MS / 1000.0)) + 30.0

    def __post_init__(self) -> None:
        """Normalize credential fields into opaque ``SecretValue`` instances and register them."""
        object.__setattr__(
            self,
            "sasl_password",
            _wrap_and_register_secret(value=self.sasl_password),
        )
        object.__setattr__(
            self,
            "schema_registry_basic_auth_user_info",
            _wrap_and_register_secret(value=self.schema_registry_basic_auth_user_info, split_basic_auth=True),
        )

    @classmethod
    def from_environment(cls) -> EventStreamingConnectionSettings:
        """Load and validate Kafka and Schema Registry settings from environment variables.

        Returns:
            A validated ``EventStreamingConnectionSettings`` instance with credential fields
            stored as opaque ``SecretValue`` objects and registered with the secret scrubber.

        Raises:
            ValueError: If required settings are missing, security protocol or SASL mechanism
                is unsupported, SASL credentials are incomplete for a password-based mechanism,
                or poll/execution/stop timeout values violate ordering or finiteness rules.
        """
        bootstrap_servers = _resolve_env_str(name=EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS)
        topic = _resolve_env_str(name=EnvironmentVariables.KAFKA_INPUT_TOPIC)
        group_id = _resolve_env_str(name=EnvironmentVariables.KAFKA_GROUP_ID)
        schema_registry_url = _resolve_env_str(name=EnvironmentVariables.SCHEMA_REGISTRY_URL)

        missing_required = []
        if not bootstrap_servers:
            missing_required.append(EnvironmentVariables.KAFKA_BOOTSTRAP_SERVERS)
        if not topic:
            missing_required.append(EnvironmentVariables.KAFKA_INPUT_TOPIC)
        if not group_id:
            missing_required.append(EnvironmentVariables.KAFKA_GROUP_ID)
        if not schema_registry_url:
            missing_required.append(EnvironmentVariables.SCHEMA_REGISTRY_URL)

        if missing_required:
            raise ValueError(f"Kafka event streaming requires: {', '.join(missing_required)}")

        dlq_topic = _resolve_env_str(name=EnvironmentVariables.DOCPIPE_EVENT_DLQ_TOPIC) or f"{topic}.dlq"

        security_protocol = (
            _resolve_env_str(name=EnvironmentVariables.KAFKA_SECURITY_PROTOCOL, default="PLAINTEXT").upper()
            or "PLAINTEXT"
        )
        if security_protocol not in SUPPORTED_SECURITY_PROTOCOLS:
            raise ValueError(
                f"Unsupported {EnvironmentVariables.KAFKA_SECURITY_PROTOCOL}: '{security_protocol}'. "
                f"Supported protocols: {', '.join(sorted(SUPPORTED_SECURITY_PROTOCOLS))}"
            )

        sasl_mechanism = (
            _resolve_env_str(name=EnvironmentVariables.KAFKA_SASL_MECHANISM, default="PLAIN").upper() or "PLAIN"
        )
        sasl_username = _resolve_env_str(name=EnvironmentVariables.KAFKA_SASL_USERNAME)
        sasl_password = _resolve_env_secret(name=EnvironmentVariables.KAFKA_SASL_PASSWORD)
        ssl_ca_location = _resolve_env_str(name=EnvironmentVariables.KAFKA_SSL_CA_LOCATION)
        schema_registry_basic_auth_user_info = _resolve_env_secret(
            name=EnvironmentVariables.SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO,
            split_basic_auth=True,
        )

        if security_protocol in {"SASL_PLAINTEXT", "SASL_SSL"}:
            if sasl_mechanism not in SUPPORTED_SASL_MECHANISMS:
                raise ValueError(
                    f"Unsupported {EnvironmentVariables.KAFKA_SASL_MECHANISM}: '{sasl_mechanism}'. "
                    f"Supported mechanisms: {', '.join(sorted(SUPPORTED_SASL_MECHANISMS))}"
                )

            if sasl_mechanism in PASSWORD_SASL_MECHANISMS:
                missing_sasl = []
                if not sasl_username:
                    missing_sasl.append(EnvironmentVariables.KAFKA_SASL_USERNAME)
                if sasl_password is None:
                    missing_sasl.append(EnvironmentVariables.KAFKA_SASL_PASSWORD)
                if missing_sasl:
                    raise ValueError(f"Kafka SASL configuration requires: {', '.join(missing_sasl)}")

        # Max poll interval parsing & validation
        raw_max_poll = os.getenv(EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS, "").strip()
        if raw_max_poll:
            try:
                max_poll_interval_ms = int(raw_max_poll)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS}: must be a positive integer"
                ) from exc
            if max_poll_interval_ms < MIN_MAX_POLL_INTERVAL_MS:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS}: "
                    f"must be at least {MIN_MAX_POLL_INTERVAL_MS} ms (librdkafka default session.timeout.ms)"
                )
        else:
            max_poll_interval_ms = DEFAULT_MAX_POLL_INTERVAL_MS

        max_poll_seconds = max_poll_interval_ms / 1000.0

        # Execution timeout parsing & validation
        raw_exec_timeout = os.getenv(EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS, "").strip()
        if raw_exec_timeout:
            try:
                execution_timeout_seconds = float(raw_exec_timeout)
                if execution_timeout_seconds <= 0 or not math.isfinite(execution_timeout_seconds):
                    raise ValueError
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS}: must be a positive number"
                ) from exc

            if execution_timeout_seconds >= max_poll_seconds:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS}: "
                    f"{execution_timeout_seconds} must be strictly less than "
                    f"{EnvironmentVariables.KAFKA_MAX_POLL_INTERVAL_MS} in seconds ({max_poll_seconds})"
                )
        else:
            execution_timeout_seconds = 0.80 * max_poll_seconds

        # Stop timeout parsing & validation
        raw_stop_timeout = os.getenv(EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS, "").strip()
        if raw_stop_timeout:
            try:
                stop_timeout_seconds = float(raw_stop_timeout)
                if stop_timeout_seconds <= 0 or not math.isfinite(stop_timeout_seconds):
                    raise ValueError
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS}: must be a positive number"
                ) from exc

            if stop_timeout_seconds <= execution_timeout_seconds:
                raise ValueError(
                    f"Invalid {EnvironmentVariables.DOCPIPE_EVENT_STOP_TIMEOUT_SECONDS}: "
                    f"{stop_timeout_seconds} must be strictly greater than "
                    f"{EnvironmentVariables.DOCPIPE_EVENT_EXECUTION_TIMEOUT_SECONDS} ({execution_timeout_seconds})"
                )
        else:
            stop_timeout_seconds = execution_timeout_seconds + 30.0

        return cls(
            bootstrap_servers=bootstrap_servers,
            topic=topic,
            group_id=group_id,
            schema_registry_url=schema_registry_url,
            dlq_topic=dlq_topic,
            security_protocol=security_protocol,
            sasl_mechanism=sasl_mechanism,
            sasl_username=sasl_username,
            sasl_password=sasl_password,
            ssl_ca_location=ssl_ca_location,
            schema_registry_basic_auth_user_info=schema_registry_basic_auth_user_info,
            max_poll_interval_ms=max_poll_interval_ms,
            execution_timeout_seconds=execution_timeout_seconds,
            stop_timeout_seconds=stop_timeout_seconds,
        )

    def get_security_config(self) -> dict[str, Any]:
        """Build the librdkafka TLS/SASL security configuration dictionary.

        Reveals ``sasl_password`` only when constructing the client configuration.

        Returns:
            Dictionary of librdkafka security configuration keys.
        """
        config: dict[str, Any] = {}
        if self.security_protocol != "PLAINTEXT":
            config["security.protocol"] = self.security_protocol

        if self.security_protocol in {"SSL", "SASL_SSL"} and self.ssl_ca_location:
            config["ssl.ca.location"] = self.ssl_ca_location

        if self.security_protocol in {"SASL_PLAINTEXT", "SASL_SSL"}:
            config["sasl.mechanism"] = self.sasl_mechanism
            if self.sasl_username:
                config["sasl.username"] = self.sasl_username
            if self.sasl_password is not None:
                config["sasl.password"] = reveal_value(self.sasl_password)

        return config

    def get_consumer_config(self) -> dict[str, Any]:
        """Build the Kafka consumer configuration dictionary.

        Returns:
            librdkafka consumer config with manual commits, ``cooperative-sticky`` assignment,
            configured poll interval, and security settings.
        """
        config: dict[str, Any] = {
            "bootstrap.servers": self.bootstrap_servers,
            "group.id": self.group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
            "enable.auto.offset.store": False,
            "partition.assignment.strategy": "cooperative-sticky",
            "max.poll.interval.ms": self.max_poll_interval_ms,
        }
        config.update(self.get_security_config())
        return config

    def get_producer_config(self) -> dict[str, Any]:
        """Build the idempotent Kafka producer configuration for dead-letter publishing.

        Returns:
            librdkafka producer config with ``acks="all"``, idempotence enabled, and security settings.
        """
        config: dict[str, Any] = {
            "bootstrap.servers": self.bootstrap_servers,
            "acks": "all",
            "enable.idempotence": True,
        }
        config.update(self.get_security_config())
        return config

    def get_schema_registry_config(self) -> dict[str, Any]:
        """Build the Schema Registry client configuration dictionary.

        Reveals ``schema_registry_basic_auth_user_info`` only when constructing client config.

        Returns:
            Dictionary of Schema Registry client settings including URL, optional basic auth,
            and optional CA certificate location.
        """
        config: dict[str, Any] = {"url": self.schema_registry_url}
        if self.schema_registry_basic_auth_user_info is not None:
            config["basic.auth.user.info"] = reveal_value(self.schema_registry_basic_auth_user_info)
            config["basic.auth.credentials.source"] = "USER_INFO"
        if self.ssl_ca_location:
            config["ssl.ca.location"] = self.ssl_ca_location
        return config
