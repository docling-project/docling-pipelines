# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fakes and builders for the router tests: a Slack Web API, raw records, events, and a wired router."""

import json
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from slack_common.metrics import MetricsRegistry
from slack_common.testing import (
    FAKE_BOT_TOKEN,
    FakeClock,
    FakeConsumer,
    FakeMessage,
    FakeProducer,
    JsonSchemaSerializer,
)
from slack_kafka_contracts import TOPIC_SLACK_QUESTIONS, TOPIC_SLACK_RAW, load_question_schema
from slack_router.channel_type import ChannelTypeResolver
from slack_router.service import BotIdentity, RouterService
from slack_router.settings import RouterSettings

BOT_USER = "UBOT"
BOT_ID = "BBOT"
TEAM = "T123"
CHANNEL = "C1"
ENV = {
    "KAFKA_BOOTSTRAP_SERVERS": "broker:9092",
    "SCHEMA_REGISTRY_URL": "http://registry:8081",
    "SLACK_BOT_TOKEN": FAKE_BOT_TOKEN,
}
INPUT_SCHEMA_PATH = Path(__file__).resolve().parents[4] / "deployments/docker/event-streaming/schemas/event_schema.json"


class FakeRateLimitResponse:
    """The part of ``SlackResponse`` the gap-fill job reads from a rate-limit error."""

    def __init__(self, *, retry_after: str | None) -> None:
        self.status_code = 429
        self.headers = {} if retry_after is None else {"Retry-After": retry_after}
        self.data: dict[str, Any] = {"ok": False, "error": "ratelimited"}


class FakeSlack:
    """An in-memory Slack Web API: identity, channel info, paged history and replies, and scripted failures."""

    def __init__(self, *, clock: FakeClock | None = None) -> None:
        self.clock = clock
        self.channels: dict[str, dict[str, Any]] = {}
        self.history: dict[str, list[dict[str, Any]]] = {}
        self.threads: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self.info_calls: list[str] = []
        self.history_calls: list[dict[str, Any]] = []
        self.replies_calls: list[dict[str, Any]] = []
        self.request_times: list[float] = []
        self.errors: deque[BaseException] = deque()
        self.info_error: BaseException | None = None
        self.auth: dict[str, Any] = {"user_id": BOT_USER, "bot_id": BOT_ID, "team_id": TEAM}

    def auth_test(self) -> dict[str, Any]:
        """Return the bot's identity."""
        return dict(self.auth)

    def conversations_info(self, *, channel: str) -> dict[str, Any]:
        """Return the scripted channel object or raise ``info_error``."""
        self.info_calls.append(channel)
        if self.info_error is not None:
            raise self.info_error
        return {"channel": self.channels.get(channel, {"id": channel})}

    def conversations_history(
        self,
        *,
        channel: str,
        cursor: str | None = None,
        oldest: str | None = None,
        latest: str | None = None,
        limit: int | None = None,
        inclusive: bool | None = None,
    ) -> dict[str, Any]:
        """Return one page of ``history[channel]`` (newest first) within the window."""
        del inclusive
        self._request(call=self.history_calls, details={"channel": channel, "cursor": cursor, "limit": limit})
        return self._page(self.history.get(channel, []), cursor=cursor, oldest=oldest, latest=latest, limit=limit)

    def conversations_replies(
        self,
        *,
        channel: str,
        ts: str,
        cursor: str | None = None,
        oldest: str | None = None,
        latest: str | None = None,
        limit: int | None = None,
        inclusive: bool | None = None,
    ) -> dict[str, Any]:
        """Return one page of a thread (the parent first)."""
        del inclusive, oldest, latest
        self._request(call=self.replies_calls, details={"channel": channel, "ts": ts, "cursor": cursor})
        return self._page(self.threads.get((channel, ts), []), cursor=cursor, oldest=None, latest=None, limit=limit)

    def _request(self, *, call: list[dict[str, Any]], details: dict[str, Any]) -> None:
        """Record one history or replies request (and the fake time) and raise the next scripted error."""
        call.append(details)
        if self.clock is not None:
            self.request_times.append(self.clock.monotonic())
        if self.errors:
            raise self.errors.popleft()

    @staticmethod
    def _page(
        messages: list[dict[str, Any]], *, cursor: str | None, oldest: str | None, latest: str | None, limit: int | None
    ) -> dict[str, Any]:
        """Slice ``messages`` into a page and set the next cursor."""
        selected = [
            message
            for message in messages
            if (oldest is None or float(message["ts"]) > float(oldest))
            and (latest is None or float(message["ts"]) < float(latest))
        ]
        start = int(cursor or 0)
        size = limit or len(selected) or 1
        page = selected[start : start + size]
        more = start + size < len(selected)
        return {"ok": True, "messages": page, "response_metadata": {"next_cursor": str(start + size) if more else ""}}


def rate_limit_error(*, retry_after: str | None = "3") -> BaseException:
    """Build the ``SlackApiError`` the SDK raises for HTTP 429 (``retry_after`` is the header text)."""
    from slack_sdk.errors import SlackApiError

    return SlackApiError("ratelimited", FakeRateLimitResponse(retry_after=retry_after))  # type: ignore[no-untyped-call]


def message_event(
    *, ts: str = "1700000000.000100", text: str = "hello", channel: str = CHANNEL, **extra: Any
) -> dict[str, Any]:
    """A ``message`` event."""
    event: dict[str, Any] = {
        "type": "message",
        "channel": channel,
        "channel_type": "channel",
        "ts": ts,
        "user": "U1",
        "text": text,
    }
    event.update(extra)
    return event


def mention_text(text: str = "what is the policy?") -> str:
    """Text that mentions the bot."""
    return f"<@{BOT_USER}> {text}"


def edit_event(
    *,
    ts: str = "1700000000.000100",
    text: str,
    previous_text: str,
    files: list[str] | None = None,
    previous_files: list[str] | None = None,
    channel: str = CHANNEL,
    edited_ts: str = "1700000100.000200",
) -> dict[str, Any]:
    """A ``message_changed`` event (file ids are given as bare ids)."""

    def _message(body: str, file_ids: list[str] | None) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "message", "user": "U1", "text": body, "ts": ts}
        if file_ids is not None:
            message["files"] = [{"id": file_id} for file_id in file_ids]
        return message

    message = _message(text, files)
    message["edited"] = {"user": "U1", "ts": edited_ts}
    return {
        "type": "message",
        "subtype": "message_changed",
        "channel": channel,
        "channel_type": "channel",
        "ts": "1700000100.000300",
        "event_ts": edited_ts,
        "message": message,
        "previous_message": _message(previous_text, previous_files),
    }


def delete_event(*, ts: str = "1700000000.000100", text: str = "gone", channel: str = CHANNEL) -> dict[str, Any]:
    """A ``message_deleted`` event."""
    return {
        "type": "message",
        "subtype": "message_deleted",
        "channel": channel,
        "channel_type": "channel",
        "ts": "1700000200.000400",
        "deleted_ts": ts,
        "previous_message": {"type": "message", "user": "U1", "text": text, "ts": ts},
    }


def app_mention_event(
    *, ts: str = "1700000000.000100", text: str | None = None, channel: str = CHANNEL
) -> dict[str, Any]:
    """An ``app_mention`` event (it carries no ``channel_type``)."""
    return {"type": "app_mention", "channel": channel, "ts": ts, "user": "U1", "text": text or mention_text()}


def envelope_of(event: Mapping[str, Any], *, envelope_id: str = "env-1", team: str = TEAM) -> dict[str, Any]:
    """Wrap an event in a live-shaped ``events_api`` envelope (the team id is only in ``payload.team_id``)."""
    return {
        "envelope_id": envelope_id,
        "type": "events_api",
        "payload": {"team_id": team, "type": "event_callback", "event": dict(event)},
    }


def raw_record(
    value: Mapping[str, Any] | str | bytes, *, offset: int = 0, partition: int = 0, team: str | None = TEAM
) -> FakeMessage:
    """A ``slack.raw`` record as the consumer sees it (a mapping is serialized to JSON)."""
    payload = json.dumps(dict(value)) if isinstance(value, Mapping) else value
    headers = [("team_id", team.encode())] if team is not None else []
    return FakeMessage(
        topic_name=TOPIC_SLACK_RAW,
        partition_number=partition,
        offset_number=offset,
        key_bytes=b"key",
        value_bytes=payload,
        header_list=headers,
    )


def question_serializer() -> JsonSchemaSerializer:
    """A serializer that validates the input and question events against the shipped schemas."""
    input_schema = json.loads(INPUT_SCHEMA_PATH.read_text(encoding="utf-8"))
    return JsonSchemaSerializer(schemas={"docpipe-input": input_schema, TOPIC_SLACK_QUESTIONS: load_question_schema()})


class Harness:
    """A router over fakes."""

    def __init__(self, *, producer_mode: str = "success", ingest_only: bool = False, **settings_env: str) -> None:
        self.settings = RouterSettings.from_environment(env={**ENV, **settings_env}, ingest_only=ingest_only)
        self.consumer = FakeConsumer()
        self.producer = FakeProducer(mode=producer_mode)
        self.clock = FakeClock()
        self.metrics = MetricsRegistry()
        self.slack = FakeSlack(clock=self.clock)
        self.service = RouterService(
            settings=self.settings,
            consumer=self.consumer,
            producer=self.producer,
            serializer=question_serializer(),
            resolver=ChannelTypeResolver(slack=self.slack, metrics=self.metrics, cache_size=100),
            bot=BotIdentity(user_id=BOT_USER, bot_id=BOT_ID, team_id=TEAM),
            clock=self.clock,
            metrics=self.metrics,
        )
        self._offset = 0

    def feed(self, event: Mapping[str, Any] | str | bytes, **record_kwargs: Any) -> FakeMessage:
        """Queue one raw record for an event (a mapping is wrapped in a live-shaped envelope)."""
        value = envelope_of(event) if isinstance(event, Mapping) and "payload" not in event else event
        message = raw_record(value, offset=self._offset, **record_kwargs)
        self._offset += 1
        self.consumer.add(message)
        return message

    def run(self, *, polls: int | None = None) -> None:
        """Process queued records (each ``poll_once`` handles one; failures rewind the record to the front)."""
        for _ in range(polls if polls is not None else len(self.consumer.queue)):
            self.service.poll_once(timeout=0)

    def produced(self, topic: str) -> list[dict[str, Any]]:
        """Return the JSON values produced to ``topic``."""
        return [json.loads(value) for value in self.producer.values_for(topic) if value is not None]

    def keys(self, topic: str) -> list[Any]:
        """Return the keys produced to ``topic`` in order."""
        return [record.key for record in self.producer.records if record.topic == topic]
