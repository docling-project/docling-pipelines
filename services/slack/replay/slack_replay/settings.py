# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Environment settings for the ``slack-replay-consumer`` service."""

from collections.abc import Mapping
from dataclasses import dataclass

from slack_common.settings import (
    GROUP_ID_REPLAY,
    EnvReader,
    HealthSettings,
    KafkaSettings,
)

DEFAULT_HEALTH_PORT = 8084


@dataclass(frozen=True)
class ReplaySettings:
    """Settings required to run ``slack-replay-consumer``."""

    kafka: KafkaSettings
    health: HealthSettings
    group_id: str = GROUP_ID_REPLAY
    input_topic: str = "docpipe-input"
    dlq_topic: str = "docpipe-input.dlq"
    max_replays: int = 3
    rate_per_second: float = 10.0

    @classmethod
    def from_environment(cls, *, env: Mapping[str, str] | None = None) -> "ReplaySettings":
        """Load and validate all replay consumer settings from the environment."""
        reader = EnvReader(env)
        input_topic = reader.get("KAFKA_INPUT_TOPIC", default="docpipe-input")
        dlq_topic = reader.get("DOCPIPE_EVENT_DLQ_TOPIC", default=f"{input_topic}.dlq")
        return cls(
            kafka=KafkaSettings.from_environment(env=env),
            health=HealthSettings.from_environment(default_port=DEFAULT_HEALTH_PORT, env=env),
            group_id=reader.get("SLACK_REPLAY_GROUP_ID", default=GROUP_ID_REPLAY),
            input_topic=input_topic,
            dlq_topic=dlq_topic,
            max_replays=reader.integer("SLACK_REPLAY_MAX_REPLAYS", default=3, minimum=1, maximum=20),
            rate_per_second=reader.number("SLACK_REPLAY_RATE_PER_SECOND", default=10.0, minimum=0.1),
        )
