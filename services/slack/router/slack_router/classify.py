# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Classify one Slack event into ingest operations and an optional question.

This is the port of ``_classify_socket_message`` from ``examples/slack_rag_bot.py`` with the changes the change set
requires: the bot-mention check runs before the edit rule, ``thread_broadcast`` is allowed for mentions, a deleted
message becomes a ``delete``, an edit counts as a change when its text or its set of attached file ids differs (and is
emitted as a ``delete`` followed by an ``update``), and the question carries its own thread. The function is pure; it
does not know about direct messages or channel types, which the service resolves for events that produce output.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from slack_kafka_contracts import CANONICAL_BOT_REPLY_FOOTER
from slack_kafka_contracts.constants import OPERATION_CREATE, OPERATION_DELETE, OPERATION_UPDATE

# Footers of the in-process bot that is being retired. Its replies stay in channel history during the rollout and
# must not be ingested as content either.
LEGACY_BOT_REPLY_FOOTERS = ("_Answered via Milvus Lite + IBM Bob_", "_Answered via Milvus Lite + DAM_")
BOT_REPLY_FOOTERS = (CANONICAL_BOT_REPLY_FOOTER, *LEGACY_BOT_REPLY_FOOTERS)

INGESTED_SUBTYPES = frozenset({None, "thread_broadcast", "file_share"})
EDIT_SUBTYPE = "message_changed"
DELETE_SUBTYPE = "message_deleted"

REASON_NOT_A_MESSAGE = "not_a_message"
REASON_SUBTYPE = "subtype"
REASON_MISSING_FIELDS = "missing_fields"
REASON_OWN_MESSAGE = "own_message"
REASON_FOOTER = "bot_footer"
REASON_EDITED_MENTION = "edited_mention"
REASON_NO_CHANGE = "edit_without_change"
REASON_SYNC_COMMAND = "sync_command"
REASON_EMPTY_QUESTION = "empty_question"
REASON_NO_USER = "question_without_user"
REASON_DELETED_MENTION = "deleted_mention"


@dataclass(frozen=True)
class Decision:
    """What one event produces: ingest operations in emission order and/or a question, or why it produces nothing."""

    reason: str = ""
    operations: tuple[str, ...] = ()
    question_text: str = ""
    channel_id: str = ""
    message_ts: str = ""
    thread_ts: str = ""
    user_id: str = ""
    edit_ts: str = ""
    envelope_channel_type: str = ""

    @property
    def has_output(self) -> bool:
        """Return True when the decision emits at least one event."""
        return bool(self.operations or self.question_text)


def contains_bot_reply_footer(*, text: str) -> bool:
    """Return True when ``text`` carries a bot reply footer (canonical or legacy)."""
    return any(footer in text for footer in BOT_REPLY_FOOTERS)


def strip_slack_formatting(*, text: str) -> str:
    """Strip matching outer Slack formatting wrappers and quotes without altering inner text."""
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```") and len(stripped) >= 6:
        stripped = stripped[3:-3].strip()
    wrappers = ("`", "*", "_", "~", '"', "'")
    changed = True
    while changed and len(stripped) >= 2:
        changed = False
        for wrapper in wrappers:
            if stripped.startswith(wrapper) and stripped.endswith(wrapper) and len(stripped) > 2:
                stripped = stripped[1:-1].strip()
                changed = True
                break
    return stripped


def classify_event(*, event: Mapping[str, Any], bot_user_id: str, bot_id: str) -> Decision:
    """Classify one ``message`` or ``app_mention`` event; anything else produces nothing."""
    event_type = event.get("type")
    if event_type == "app_mention":
        return _question_decision(message=event, event=event, bot_user_id=bot_user_id, bot_id=bot_id)
    if event_type != "message":
        return Decision(reason=REASON_NOT_A_MESSAGE)
    subtype = event.get("subtype")
    if subtype == DELETE_SUBTYPE:
        return _delete_decision(event=event, bot_user_id=bot_user_id, bot_id=bot_id)
    if subtype == EDIT_SUBTYPE:
        return _edit_decision(event=event, bot_user_id=bot_user_id, bot_id=bot_id)
    if subtype not in INGESTED_SUBTYPES:
        return Decision(reason=REASON_SUBTYPE)
    text = _text(event)
    if _is_own(message=event, bot_user_id=bot_user_id, bot_id=bot_id):
        return Decision(reason=REASON_OWN_MESSAGE)
    if contains_bot_reply_footer(text=text):
        return Decision(reason=REASON_FOOTER)
    if _mentions_bot(text=text, bot_user_id=bot_user_id):
        return _question_decision(message=event, event=event, bot_user_id=bot_user_id, bot_id=bot_id)
    base = _identity(message=event, event=event)
    if not base.message_ts or not base.channel_id:
        return Decision(reason=REASON_MISSING_FIELDS)
    return _with(base, operations=(OPERATION_CREATE,))


def _edit_decision(*, event: Mapping[str, Any], bot_user_id: str, bot_id: str) -> Decision:
    """Classify a ``message_changed`` event: the mention check first, then the text-or-file-ids change rule."""
    message = _mapping(event.get("message"))
    previous = _mapping(event.get("previous_message"))
    text = _text(message)
    if _is_own(message=message, bot_user_id=bot_user_id, bot_id=bot_id):
        return Decision(reason=REASON_OWN_MESSAGE)
    if contains_bot_reply_footer(text=text):
        return Decision(reason=REASON_FOOTER)
    if _mentions_bot(text=text, bot_user_id=bot_user_id):
        return Decision(reason=REASON_EDITED_MENTION)
    base = _identity(message=message, event=event)
    if not base.message_ts or not base.channel_id:
        return Decision(reason=REASON_MISSING_FIELDS)
    if text == _text(previous) and _file_ids(message) == _file_ids(previous):
        return Decision(reason=REASON_NO_CHANGE)
    edit_ts = _text_value(_mapping(message.get("edited")).get("ts")) or _text_value(event.get("event_ts"))
    return _with(base, operations=(OPERATION_DELETE, OPERATION_UPDATE), edit_ts=edit_ts)


def _delete_decision(*, event: Mapping[str, Any], bot_user_id: str, bot_id: str) -> Decision:
    """Classify a ``message_deleted`` event; messages that were never ingested produce nothing."""
    previous = _mapping(event.get("previous_message"))
    text = _text(previous)
    if _is_own(message=previous, bot_user_id=bot_user_id, bot_id=bot_id):
        return Decision(reason=REASON_OWN_MESSAGE)
    if contains_bot_reply_footer(text=text):
        return Decision(reason=REASON_FOOTER)
    if _mentions_bot(text=text, bot_user_id=bot_user_id):
        return Decision(reason=REASON_DELETED_MENTION)
    message_ts = _text_value(event.get("deleted_ts")) or _text_value(previous.get("ts"))
    channel_id = _text_value(event.get("channel"))
    if not message_ts or not channel_id:
        return Decision(reason=REASON_MISSING_FIELDS)
    return Decision(
        operations=(OPERATION_DELETE,),
        channel_id=channel_id,
        message_ts=message_ts,
        thread_ts=_text_value(previous.get("thread_ts")),
        envelope_channel_type=_text_value(event.get("channel_type")),
    )


def _question_decision(
    *, message: Mapping[str, Any], event: Mapping[str, Any], bot_user_id: str, bot_id: str
) -> Decision:
    """Build the question for a message that mentions the bot (or an ``app_mention``)."""
    text = _text(message)
    base = _identity(message=message, event=event)
    if _is_own(message=message, bot_user_id=bot_user_id, bot_id=bot_id) or _text_value(message.get("bot_id")):
        return Decision(reason=REASON_OWN_MESSAGE)
    if contains_bot_reply_footer(text=text):
        return Decision(reason=REASON_FOOTER)
    if not base.message_ts or not base.channel_id:
        return Decision(reason=REASON_MISSING_FIELDS)
    if not _mentions_bot(text=text, bot_user_id=bot_user_id):
        return Decision(reason=REASON_NOT_A_MESSAGE)
    command, question = extract_trigger(text=text, bot_user_id=bot_user_id)
    if command == "sync":
        return Decision(reason=REASON_SYNC_COMMAND)
    if not question:
        return Decision(reason=REASON_EMPTY_QUESTION)
    user_id = _text_value(message.get("user"))
    if not user_id:
        return Decision(reason=REASON_NO_USER)
    return _with(base, question_text=question, user_id=user_id, thread_ts=base.thread_ts or base.message_ts)


def extract_trigger(*, text: str, bot_user_id: str) -> tuple[str, str]:
    """Return ``("sync", "")``, ``("ask", question)``, or ``("", "")`` for a text that mentions the bot.

    The question is the text after the mention, or after ``!ask``; ``!sync`` is a command that is neither.
    """
    mention = _mention_pattern(bot_user_id=bot_user_id)
    cleaned = strip_slack_formatting(text=mention.sub("", text.strip()).strip())
    if not cleaned:
        return "", ""
    lowered = cleaned.lower()
    if lowered == "!sync" or lowered.startswith("!sync "):
        return "sync", ""
    if lowered.startswith("!ask "):
        question = strip_slack_formatting(text=cleaned[5:])
        return ("ask", question) if question else ("", "")
    return "ask", cleaned


def _mention_pattern(*, bot_user_id: str) -> "re.Pattern[str]":
    """Return the regular expression for ``<@BOT>`` and ``<@BOT|name>``."""
    return re.compile(rf"<@{re.escape(bot_user_id)}(?:\|[^>]*)?>")


def _mentions_bot(*, text: str, bot_user_id: str) -> bool:
    """Return True when ``text`` mentions the bot."""
    return bool(bot_user_id) and _mention_pattern(bot_user_id=bot_user_id).search(text) is not None


def _is_own(*, message: Mapping[str, Any], bot_user_id: str, bot_id: str) -> bool:
    """Return True when the message was written by this bot."""
    author = _text_value(message.get("user"))
    own_user = bool(bot_user_id) and author == bot_user_id
    own_bot = bool(bot_id) and _text_value(message.get("bot_id")) == bot_id
    return own_user or own_bot


def _identity(*, message: Mapping[str, Any], event: Mapping[str, Any]) -> Decision:
    """Return a decision carrying only the message identity fields."""
    return Decision(
        channel_id=_text_value(event.get("channel")),
        message_ts=_text_value(message.get("ts")),
        thread_ts=_text_value(message.get("thread_ts")),
        user_id=_text_value(message.get("user")),
        envelope_channel_type=_text_value(event.get("channel_type")),
    )


def _with(base: Decision, **changes: Any) -> Decision:
    """Return ``base`` with ``changes`` applied."""
    values = {name: getattr(base, name) for name in Decision.__dataclass_fields__}
    values.update(changes)
    return Decision(**values)


def _file_ids(message: Mapping[str, Any]) -> frozenset[str]:
    """Return the ids of the files attached to a message."""
    files = message.get("files")
    if not isinstance(files, list):
        return frozenset()
    return frozenset(
        identifier for item in files if isinstance(item, Mapping) and (identifier := _text_value(item.get("id")))
    )


def _text(message: Mapping[str, Any]) -> str:
    """Return the stripped message text."""
    return _text_value(message.get("text"))


def _text_value(value: Any) -> str:
    """Return ``value`` as stripped text when it is a string, otherwise the empty string."""
    return value.strip() if isinstance(value, str) else ""


def _mapping(value: Any) -> Mapping[str, Any]:
    """Return ``value`` when it is a mapping, otherwise an empty mapping."""
    return value if isinstance(value, Mapping) else {}
