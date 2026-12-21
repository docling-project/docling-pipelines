# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Dependency-free Kafka contract helpers shared by the Slack bridge, router, and answerer.

This package must not import ``docpipe`` and ``docpipe`` must not import it.
"""

import json
from importlib import resources
from typing import Any

from slack_kafka_contracts.channel_type import ChannelTypeLookupError, derive_channel_type
from slack_kafka_contracts.constants import (
    APP_TOKEN_PREFIX,
    CANONICAL_BOT_REPLY_FOOTER,
    CHANNEL_TYPES,
    DLQ_HEADER_NAMES,
    OPERATIONS,
    QUESTION_SCHEMA_VERSION,
    RAW_HEADER_NAMES,
    ROUTING_KEY_DELETE,
    ROUTING_KEY_INGEST,
    TOPIC_SLACK_QUESTIONS,
    TOPIC_SLACK_QUESTIONS_DLQ,
    TOPIC_SLACK_RAW,
    ChannelType,
    Operation,
    RoutingKey,
)
from slack_kafka_contracts.headers import build_raw_headers, format_received_at
from slack_kafka_contracts.identity import (
    REFERENCE_EVENT_ID,
    REFERENCE_EVENT_NAME,
    SLACK_INGEST_NAMESPACE,
    derive_event_id,
    event_name,
)
from slack_kafka_contracts.keys import derived_record_key, raw_record_key, resolve_team_id
from slack_kafka_contracts.routing import routing_key_for_operation
from slack_kafka_contracts.xapp_guard import AppTokenConfiguredError, assert_no_app_token, find_app_token_keys

QUESTION_SCHEMA_RESOURCE = "schemas/question_event.v1.json"


def load_question_schema() -> dict[str, Any]:
    """Return the packaged question-event JSON schema (version 1) as a dictionary.

    Returns:
        Parsed JSON Schema dictionary loaded from :data:`QUESTION_SCHEMA_RESOURCE`.
    """
    text = resources.files("slack_kafka_contracts").joinpath(QUESTION_SCHEMA_RESOURCE).read_text(encoding="utf-8")
    schema: dict[str, Any] = json.loads(text)
    return schema


__all__ = [
    "APP_TOKEN_PREFIX",
    "CANONICAL_BOT_REPLY_FOOTER",
    "CHANNEL_TYPES",
    "DLQ_HEADER_NAMES",
    "OPERATIONS",
    "QUESTION_SCHEMA_RESOURCE",
    "QUESTION_SCHEMA_VERSION",
    "RAW_HEADER_NAMES",
    "REFERENCE_EVENT_ID",
    "REFERENCE_EVENT_NAME",
    "ROUTING_KEY_DELETE",
    "ROUTING_KEY_INGEST",
    "SLACK_INGEST_NAMESPACE",
    "TOPIC_SLACK_QUESTIONS",
    "TOPIC_SLACK_QUESTIONS_DLQ",
    "TOPIC_SLACK_RAW",
    "AppTokenConfiguredError",
    "ChannelType",
    "ChannelTypeLookupError",
    "Operation",
    "RoutingKey",
    "assert_no_app_token",
    "build_raw_headers",
    "derive_channel_type",
    "derive_event_id",
    "derived_record_key",
    "event_name",
    "find_app_token_keys",
    "format_received_at",
    "load_question_schema",
    "raw_record_key",
    "resolve_team_id",
    "routing_key_for_operation",
]
