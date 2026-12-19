# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Environment-driven settings shared by the Slack services.

Kafka and Schema Registry variable names follow the docpipe ingest worker (``KAFKA_BOOTSTRAP_SERVERS``,
``KAFKA_SECURITY_PROTOCOL``, ``KAFKA_SASL_*``, ``KAFKA_SSL_CA_LOCATION``, ``SCHEMA_REGISTRY_*``) so one set of
connection variables works for every component. Validation errors name the variable and never its value, because a
value may be a secret.
"""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_SECURITY_PROTOCOLS = frozenset({"PLAINTEXT", "SSL", "SASL_PLAINTEXT", "SASL_SSL"})
SUPPORTED_SASL_MECHANISMS = frozenset({"PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512", "GSSAPI", "OAUTHBEARER"})

GROUP_ID_ROUTER = "slack-router"
GROUP_ID_ANSWERER = "slack-answerer"
GROUP_ID_REPLAY = "slack-replay-consumer"

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


class SettingsError(ValueError):
    """Raised when the environment is missing a required variable or holds an invalid value (name only, no value)."""


class EnvReader:
    """Typed, validating access to a mapping of environment variables (the process environment by default)."""

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        self._env: Mapping[str, str] = os.environ if env is None else env

    def get(self, name: str, *, default: str = "") -> str:
        """Return the stripped value of ``name`` or ``default`` when it is unset or blank."""
        value = self._env.get(name, "").strip()
        return value or default

    def require(self, name: str) -> str:
        """Return the stripped value of ``name`` or raise :class:`SettingsError` when it is unset or blank."""
        value = self.get(name)
        if not value:
            msg = f"{name} is required"
            raise SettingsError(msg)
        return value

    def integer(self, name: str, *, default: int, minimum: int = 1, maximum: int | None = None) -> int:
        """Return ``name`` parsed as an integer within ``[minimum, maximum]``, or ``default`` when it is unset."""
        raw = self.get(name)
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            msg = f"{name} must be an integer"
            raise SettingsError(msg) from None
        if value < minimum or (maximum is not None and value > maximum):
            bound = f">= {minimum}" if maximum is None else f"between {minimum} and {maximum}"
            msg = f"{name} must be {bound}"
            raise SettingsError(msg)
        return value

    def number(self, name: str, *, default: float, minimum: float = 0.0) -> float:
        """Return ``name`` parsed as a finite float greater than ``minimum``, or ``default`` when it is unset."""
        raw = self.get(name)
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            msg = f"{name} must be a number"
            raise SettingsError(msg) from None
        if not math.isfinite(value) or value <= minimum:
            msg = f"{name} must be a number greater than {minimum:g}"
            raise SettingsError(msg)
        return value

    def flag(self, name: str, *, default: bool) -> bool:
        """Return ``name`` parsed as a boolean (``true/false``, ``1/0``, ``yes/no``, ``on/off``)."""
        raw = self.get(name).lower()
        if not raw:
            return default
        if raw in _TRUE_VALUES:
            return True
        if raw in _FALSE_VALUES:
            return False
        msg = f"{name} must be a boolean"
        raise SettingsError(msg)

    def secret(self, name: str) -> str:
        """Return the secret in ``name`` or, when ``<name>_FILE`` is set, the stripped content of that file.

        The file form lets a container platform mount the secret instead of putting it in the environment. A missing
        or unreadable file raises :class:`SettingsError` naming the variable only.
        """
        file_name = f"{name}_FILE"
        path = self.get(file_name)
        if not path:
            return self.get(name)
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            msg = f"{file_name} does not point to a readable file"
            raise SettingsError(msg) from None


@dataclass(frozen=True)
class KafkaSettings:
    """Kafka connection and security settings (secrets are excluded from ``repr``)."""

    bootstrap_servers: str
    security_protocol: str = "PLAINTEXT"
    sasl_mechanism: str = "PLAIN"
    sasl_username: str = ""
    sasl_password: str = field(default="", repr=False)
    ssl_ca_location: str = ""

    @classmethod
    def from_environment(cls, *, env: Mapping[str, str] | None = None) -> "KafkaSettings":
        """Load and validate the Kafka connection variables shared with the ingest worker."""
        reader = EnvReader(env)
        protocol = reader.get("KAFKA_SECURITY_PROTOCOL", default="PLAINTEXT").upper()
        if protocol not in SUPPORTED_SECURITY_PROTOCOLS:
            msg = f"KAFKA_SECURITY_PROTOCOL must be one of {', '.join(sorted(SUPPORTED_SECURITY_PROTOCOLS))}"
            raise SettingsError(msg)
        mechanism = reader.get("KAFKA_SASL_MECHANISM", default="PLAIN").upper()
        username = reader.get("KAFKA_SASL_USERNAME")
        password = reader.secret("KAFKA_SASL_PASSWORD")
        if protocol.startswith("SASL"):
            if mechanism not in SUPPORTED_SASL_MECHANISMS:
                msg = f"KAFKA_SASL_MECHANISM must be one of {', '.join(sorted(SUPPORTED_SASL_MECHANISMS))}"
                raise SettingsError(msg)
            missing = [
                name
                for name, value in (("KAFKA_SASL_USERNAME", username), ("KAFKA_SASL_PASSWORD", password))
                if not value
            ]
            if missing:
                msg = f"Kafka SASL configuration requires: {', '.join(missing)}"
                raise SettingsError(msg)
        return cls(
            bootstrap_servers=reader.require("KAFKA_BOOTSTRAP_SERVERS"),
            security_protocol=protocol,
            sasl_mechanism=mechanism,
            sasl_username=username,
            sasl_password=password,
            ssl_ca_location=reader.get("KAFKA_SSL_CA_LOCATION"),
        )

    def security_config(self) -> dict[str, str]:
        """Return the librdkafka security properties (empty for plaintext)."""
        config: dict[str, str] = {}
        if self.security_protocol != "PLAINTEXT":
            config["security.protocol"] = self.security_protocol
        if self.security_protocol in {"SSL", "SASL_SSL"} and self.ssl_ca_location:
            config["ssl.ca.location"] = self.ssl_ca_location
        if self.security_protocol.startswith("SASL"):
            config["sasl.mechanism"] = self.sasl_mechanism
            config["sasl.username"] = self.sasl_username
            config["sasl.password"] = self.sasl_password
        return config


@dataclass(frozen=True)
class SchemaRegistrySettings:
    """Schema Registry connection settings used to frame the router's JSON values (secrets excluded from ``repr``)."""

    url: str
    basic_auth_user_info: str = field(default="", repr=False)
    ssl_ca_location: str = ""

    @classmethod
    def from_environment(cls, *, env: Mapping[str, str] | None = None) -> "SchemaRegistrySettings":
        """Load the Schema Registry variables shared with the ingest worker."""
        reader = EnvReader(env)
        return cls(
            url=reader.require("SCHEMA_REGISTRY_URL"),
            basic_auth_user_info=reader.secret("SCHEMA_REGISTRY_BASIC_AUTH_USER_INFO"),
            ssl_ca_location=reader.get("KAFKA_SSL_CA_LOCATION"),
        )

    def client_config(self) -> dict[str, str]:
        """Return the ``SchemaRegistryClient`` configuration."""
        config = {"url": self.url}
        if self.basic_auth_user_info:
            config["basic.auth.user.info"] = self.basic_auth_user_info
            config["basic.auth.credentials.source"] = "USER_INFO"
        if self.ssl_ca_location:
            config["ssl.ca.location"] = self.ssl_ca_location
        return config


@dataclass(frozen=True)
class HealthSettings:
    """Where a service exposes ``/healthz`` and ``/metrics``, and how often broker offsets are sampled."""

    host: str
    port: int
    lag_sample_seconds: int = 15

    @classmethod
    def from_environment(cls, *, default_port: int, env: Mapping[str, str] | None = None) -> "HealthSettings":
        """Load ``SLACK_HEALTH_HOST``, ``SLACK_HEALTH_PORT`` (port 0 picks a free port) and the lag sample interval.

        ``SLACK_LAG_SAMPLE_SECONDS`` is how often consumer lag and dead-letter depth are read from the broker; 0 turns
        the sampling off.
        """
        reader = EnvReader(env)
        return cls(
            host=reader.get("SLACK_HEALTH_HOST", default="0.0.0.0"),
            port=reader.integer("SLACK_HEALTH_PORT", default=default_port, minimum=0, maximum=65535),
            lag_sample_seconds=reader.integer("SLACK_LAG_SAMPLE_SECONDS", default=15, minimum=0, maximum=3600),
        )
