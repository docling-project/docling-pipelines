# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Environment settings of the bridge. The bridge is the only service that may hold the Slack app-level token."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from slack_common.settings import EnvReader, HealthSettings, KafkaSettings, SettingsError
from slack_kafka_contracts import APP_TOKEN_PREFIX, TOPIC_SLACK_RAW

# Slack redelivers an envelope that is not acknowledged within three seconds, so a delivery that has not been
# confirmed by then is useless; the producer gives up a little earlier so the failure surfaces inside the window.
SLACK_ACK_WINDOW_MS = 3000
DEFAULT_DELIVERY_TIMEOUT_MS = 2000
MAX_DELIVERY_TIMEOUT_MS = 2500


@dataclass(frozen=True)
class BridgeSettings:
    """Bridge configuration; the app token is excluded from ``repr``."""

    kafka: KafkaSettings
    health: HealthSettings
    app_token: str = field(repr=False)
    raw_topic: str = TOPIC_SLACK_RAW
    delivery_timeout_ms: int = DEFAULT_DELIVERY_TIMEOUT_MS
    connection_lost_seconds: float = 60.0
    delivery_failure_seconds: float = 120.0
    shutdown_flush_seconds: float = 10.0
    log_level: str = "INFO"

    @classmethod
    def from_environment(cls, *, env: Mapping[str, str] | None = None) -> "BridgeSettings":
        """Load and validate the bridge variables (messages name variables, never values)."""
        reader = EnvReader(env)
        app_token = reader.secret("SLACK_APP_TOKEN")
        if not app_token:
            msg = "SLACK_APP_TOKEN is required"
            raise SettingsError(msg)
        if not app_token.startswith(APP_TOKEN_PREFIX):
            msg = f"SLACK_APP_TOKEN must be a Slack app-level token ({APP_TOKEN_PREFIX}...)"
            raise SettingsError(msg)
        return cls(
            kafka=KafkaSettings.from_environment(env=env),
            health=HealthSettings.from_environment(default_port=8081, env=env),
            app_token=app_token,
            delivery_timeout_ms=reader.integer(
                "SLACK_BRIDGE_DELIVERY_TIMEOUT_MS",
                default=DEFAULT_DELIVERY_TIMEOUT_MS,
                minimum=100,
                maximum=MAX_DELIVERY_TIMEOUT_MS,
            ),
            connection_lost_seconds=reader.number("SLACK_BRIDGE_CONNECTION_LOST_SECONDS", default=60.0),
            delivery_failure_seconds=reader.number("SLACK_BRIDGE_DELIVERY_FAILURE_SECONDS", default=120.0),
            shutdown_flush_seconds=reader.number("SLACK_BRIDGE_SHUTDOWN_FLUSH_SECONDS", default=10.0),
            log_level=reader.get("SLACK_LOG_LEVEL", default="INFO").upper(),
        )

    def producer_overrides(self) -> dict[str, int]:
        """Return the producer properties that bound a delivery inside Slack's acknowledgement window."""
        return {
            "delivery.timeout.ms": self.delivery_timeout_ms,
            "request.timeout.ms": min(self.delivery_timeout_ms, 1000),
            "linger.ms": 5,
        }
