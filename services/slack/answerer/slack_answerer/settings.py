# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Environment settings for the ``slack-answerer`` service."""

import os
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field

from slack_common.settings import (
    GROUP_ID_ANSWERER,
    EnvReader,
    HealthSettings,
    KafkaSettings,
    SettingsError,
)
from slack_kafka_contracts.constants import (
    TOPIC_SLACK_QUESTIONS,
    TOPIC_SLACK_QUESTIONS_DLQ,
)

DEFAULT_HEALTH_PORT = 8083
VECTOR_DB_PROVIDER_MILVUS = "milvus"
SUPPORTED_VECTOR_DB_PROVIDERS = frozenset({VECTOR_DB_PROVIDER_MILVUS})
DEFAULT_LLM_PROVIDER = "watsonx"
DEFAULT_LLM_MODEL_ID = "ibm/granite-3-8b-instruct"


def default_holder_id() -> str:
    """Return a per-replica default lease holder identifier (``<hostname>-<pid>``)."""
    return f"{socket.gethostname()}-{os.getpid()}"


@dataclass(frozen=True)
class AnswererSettings:
    """Settings required to run ``slack-answerer``."""

    kafka: KafkaSettings
    health: HealthSettings
    bot_token: str = field(repr=False)
    group_id: str = GROUP_ID_ANSWERER
    questions_topic: str = TOPIC_SLACK_QUESTIONS
    questions_dlq_topic: str = TOPIC_SLACK_QUESTIONS_DLQ
    collection_name: str = "slack_messages"
    milvus_uri: str = "./data/milvus/slack_rag.db"
    database_url: str = field(default="", repr=False)
    vector_db_provider: str = VECTOR_DB_PROVIDER_MILVUS
    llm_provider: str = DEFAULT_LLM_PROVIDER
    llm_model_id: str = DEFAULT_LLM_MODEL_ID
    docpipe_api_url: str = ""
    docpipe_api_token: str = field(default="", repr=False)
    max_concurrency: int = 4
    lease_ttl_seconds: float = 120.0
    min_score: float = 0.5
    top_k: int = 5
    max_retries: int = 3
    token_budget: int = 3000
    holder_id: str = field(default_factory=default_holder_id)

    @classmethod
    def from_environment(
        cls,
        *,
        env: Mapping[str, str] | None = None,
        require_bot_token: bool = True,
    ) -> "AnswererSettings":
        """Load and validate all answerer settings from the environment."""
        reader = EnvReader(env)
        vector_db_provider = reader.get("SLACK_VECTOR_DB_PROVIDER", default=VECTOR_DB_PROVIDER_MILVUS).lower()
        if vector_db_provider not in SUPPORTED_VECTOR_DB_PROVIDERS:
            supported = ", ".join(sorted(SUPPORTED_VECTOR_DB_PROVIDERS))
            msg = (
                f"SLACK_VECTOR_DB_PROVIDER names an unsupported vector database provider {vector_db_provider!r} "
                f"(supported: {supported})"
            )
            raise SettingsError(msg)
        bot_token = reader.secret("SLACK_BOT_TOKEN")
        if require_bot_token and not bot_token:
            msg = "SLACK_BOT_TOKEN is required"
            raise SettingsError(msg)
        return cls(
            kafka=KafkaSettings.from_environment(env=env),
            health=HealthSettings.from_environment(default_port=DEFAULT_HEALTH_PORT, env=env),
            bot_token=bot_token,
            group_id=reader.get("SLACK_ANSWERER_GROUP_ID", default=GROUP_ID_ANSWERER),
            questions_topic=reader.get("SLACK_QUESTIONS_TOPIC", default=TOPIC_SLACK_QUESTIONS),
            questions_dlq_topic=reader.get("SLACK_QUESTIONS_DLQ_TOPIC", default=TOPIC_SLACK_QUESTIONS_DLQ),
            collection_name=reader.get("SLACK_COLLECTION_NAME", default="slack_messages"),
            milvus_uri=reader.get("MILVUS_URI", default="./data/milvus/slack_rag.db"),
            database_url=reader.secret("DATABASE_URL") or reader.secret("POSTGRES_URL"),
            max_concurrency=reader.integer("SLACK_ANSWERER_MAX_CONCURRENCY", default=4, minimum=1, maximum=64),
            lease_ttl_seconds=reader.number("SLACK_ANSWERER_LEASE_TTL_SECONDS", default=120.0, minimum=1.0),
            min_score=reader.number("SLACK_ANSWERER_MIN_SCORE", default=0.5, minimum=0.0),
            top_k=reader.integer("SLACK_ANSWERER_TOP_K", default=5, minimum=1, maximum=50),
            max_retries=reader.integer("SLACK_ANSWERER_MAX_RETRIES", default=3, minimum=1, maximum=10),
            token_budget=reader.integer("SLACK_ANSWERER_TOKEN_BUDGET", default=3000, minimum=100),
            holder_id=reader.get("SLACK_ANSWERER_HOLDER_ID") or default_holder_id(),
            vector_db_provider=vector_db_provider,
            llm_provider=reader.get("SLACK_LLM_PROVIDER", default=DEFAULT_LLM_PROVIDER).lower(),
            llm_model_id=reader.get("SLACK_LLM_MODEL_ID", default=DEFAULT_LLM_MODEL_ID),
            docpipe_api_url=reader.get("DOCPIPE_API_URL"),
            docpipe_api_token=reader.secret("DOCPIPE_API_TOKEN"),
        )
