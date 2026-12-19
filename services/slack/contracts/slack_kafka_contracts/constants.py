# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Literal values shared by the Slack Kafka contract helpers."""

from typing import Literal

# Topic names that are fixed by the contract. The ingest input topic and its dead-letter topic are NOT listed
# here: every component takes them from KAFKA_INPUT_TOPIC (and DOCPIPE_EVENT_DLQ_TOPIC).
TOPIC_SLACK_RAW = "slack.raw"
TOPIC_SLACK_QUESTIONS = "slack.questions"
TOPIC_SLACK_QUESTIONS_DLQ = "slack.questions.dlq"

# Ingest operations, identical to the docpipe InputEvent operation values.
OPERATION_CREATE = "create"
OPERATION_UPDATE = "update"
OPERATION_DELETE = "delete"
OPERATIONS: tuple[str, ...] = (OPERATION_CREATE, OPERATION_UPDATE, OPERATION_DELETE)

# Ingest routing keys. "create" and "update" select the ingest flow, "delete" selects the delete flow.
ROUTING_KEY_INGEST = "slack.ingest"
ROUTING_KEY_DELETE = "slack.delete"

# The four channel types a question record may carry.
CHANNEL_TYPE_CHANNEL = "channel"
CHANNEL_TYPE_GROUP = "group"
CHANNEL_TYPE_IM = "im"
CHANNEL_TYPE_MPIM = "mpim"
CHANNEL_TYPES: tuple[str, ...] = (CHANNEL_TYPE_CHANNEL, CHANNEL_TYPE_GROUP, CHANNEL_TYPE_IM, CHANNEL_TYPE_MPIM)
ChannelType = Literal["channel", "group", "im", "mpim"]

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
