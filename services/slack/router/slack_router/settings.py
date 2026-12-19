# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Environment settings of the router. The router never holds the Slack app-level token."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from slack_common.settings import (
    GROUP_ID_ROUTER,
    EnvReader,
    HealthSettings,
    KafkaSettings,
    SchemaRegistrySettings,
    SettingsError,
)
from slack_kafka_contracts import TOPIC_SLACK_QUESTIONS, TOPIC_SLACK_RAW


@dataclass(frozen=True)
class RouterSettings:
    """Router configuration; the bot token is excluded from ``repr``."""

    kafka: KafkaSettings
    schema_registry: SchemaRegistrySettings
    health: HealthSettings
    bot_token: str = field(repr=False)
    input_topic: str
    raw_topic: str = TOPIC_SLACK_RAW
    questions_topic: str = TOPIC_SLACK_QUESTIONS
    group_id: str = GROUP_ID_ROUTER
    ingest_only: bool = False
    delivery_timeout_seconds: float = 30.0
    retry_backoff_seconds: float = 1.0
    unhealthy_after_seconds: float = 120.0
    recent_question_keys: int = 10_000
    channel_cache_size: int = 10_000
    log_level: str = "INFO"

    @classmethod
    def from_environment(cls, *, env: Mapping[str, str] | None = None, ingest_only: bool = False) -> "RouterSettings":
        """Load and validate the router variables (messages name variables, never values).

        ``ingest_only`` (the ``--ingest-only`` flag) can also be set with ``SLACK_ROUTER_INGEST_ONLY``.
        """
        reader = EnvReader(env)
        bot_token = reader.secret("SLACK_BOT_TOKEN")
        if not bot_token:
            msg = "SLACK_BOT_TOKEN is required"
            raise SettingsError(msg)
        return cls(
            kafka=KafkaSettings.from_environment(env=env),
            schema_registry=SchemaRegistrySettings.from_environment(env=env),
            health=HealthSettings.from_environment(default_port=8082, env=env),
            bot_token=bot_token,
            input_topic=reader.get("KAFKA_INPUT_TOPIC", default="docpipe-input"),
            ingest_only=ingest_only or reader.flag("SLACK_ROUTER_INGEST_ONLY", default=False),
            delivery_timeout_seconds=reader.number("SLACK_ROUTER_DELIVERY_TIMEOUT_SECONDS", default=30.0),
            retry_backoff_seconds=reader.number("SLACK_ROUTER_RETRY_BACKOFF_SECONDS", default=1.0),
            unhealthy_after_seconds=reader.number("SLACK_ROUTER_UNHEALTHY_AFTER_SECONDS", default=120.0),
            recent_question_keys=reader.integer("SLACK_ROUTER_RECENT_QUESTION_KEYS", default=10_000),
            channel_cache_size=reader.integer("SLACK_ROUTER_CHANNEL_CACHE_SIZE", default=10_000),
            log_level=reader.get("SLACK_LOG_LEVEL", default="INFO").upper(),
        )
