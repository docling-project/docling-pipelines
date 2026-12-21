# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Literal values shared by the Slack Kafka contract helpers."""

from typing import Final, Literal

# Topic names that are fixed by the contract. The ingest input topic and its dead-letter topic are NOT listed
# here: every component takes them from KAFKA_INPUT_TOPIC (and DOCPIPE_EVENT_DLQ_TOPIC).
TOPIC_SLACK_RAW: Final = "slack.raw"
TOPIC_SLACK_QUESTIONS: Final = "slack.questions"
TOPIC_SLACK_QUESTIONS_DLQ: Final = "slack.questions.dlq"

# Ingest operations, identical to the docpipe InputEvent operation values.
Operation = Literal["create", "update", "delete"]
OPERATION_CREATE: Final[Operation] = "create"
OPERATION_UPDATE: Final[Operation] = "update"
OPERATION_DELETE: Final[Operation] = "delete"
OPERATIONS: tuple[Operation, ...] = (OPERATION_CREATE, OPERATION_UPDATE, OPERATION_DELETE)

# Ingest routing keys. "create" and "update" select the ingest flow, "delete" selects the delete flow.
RoutingKey = Literal["slack.ingest", "slack.delete"]
ROUTING_KEY_INGEST: Final[RoutingKey] = "slack.ingest"
ROUTING_KEY_DELETE: Final[RoutingKey] = "slack.delete"

# The four channel types a question record may carry.
ChannelType = Literal["channel", "group", "im", "mpim"]
CHANNEL_TYPE_CHANNEL: Final[ChannelType] = "channel"
CHANNEL_TYPE_GROUP: Final[ChannelType] = "group"
CHANNEL_TYPE_IM: Final[ChannelType] = "im"
CHANNEL_TYPE_MPIM: Final[ChannelType] = "mpim"
CHANNEL_TYPES: tuple[ChannelType, ...] = (CHANNEL_TYPE_CHANNEL, CHANNEL_TYPE_GROUP, CHANNEL_TYPE_IM, CHANNEL_TYPE_MPIM)

# Raw-envelope key and header literals.
TEAM_ID_UNKNOWN = "unknown"
SYSTEM_KEY_SEGMENT = "system"
RAW_HEADER_NAMES: tuple[str, ...] = ("envelope_id", "team_id", "received_at", "retry_num", "retry_reason")

# Headers on a slack.questions.dlq record, published by the answerer (not by docpipe helpers). Names are shared with
# the dead-letter replay consumer so the literals are defined once.
DLQ_HEADER_NAMES: tuple[str, ...] = (
    "x-source-topic",
    "x-source-partition",
    "x-source-offset",
    "x-failed-at",
    "x-error-class",
    "x-error-message",
)

# Slack app-level token prefix. Only the bridge may hold such a token.
APP_TOKEN_PREFIX = "xapp-"  # pragma: allowlist secret

# Version of the question-event schema shipped in schemas/question_event.v1.json.
QUESTION_SCHEMA_VERSION = 1

# The one reply footer shared by the answerer (appends it), the router (drops any message carrying it) and the sample
# flow's exclude patterns, so the three cannot drift.
CANONICAL_BOT_REPLY_FOOTER = "_Answered by docpipe from this channel's indexed messages_"
