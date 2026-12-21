# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Gap fill: re-emit ``create`` ingest events for the messages of a time window after an outage.

The job reads ``conversations.history`` (and ``conversations.replies`` for threads), classifies every message with the
router's own rules, and produces ``create`` events with the same deterministic identity, key, and reference the router
would have produced. It never produces a question. Running it over messages that are already indexed is safe: the
event id and the reference are identical, so the ingest flow's upsert on the reference leaves one row per message.

Requests and event production are paced to configured rates, and a rate-limit response (HTTP 429) is waited out for as
long as Slack's ``Retry-After`` asks, up to a bounded number of attempts.
"""

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from slack_common.clock import ClockPort
from slack_common.delivery import DeliveryError, deliver_sync
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ProducerPort
from slack_common.registry import SerializationFailedError, ValueSerializer
from slack_common.slack_errors import count_rate_limit
from slack_kafka_contracts import ChannelTypeLookupError
from slack_kafka_contracts.constants import OPERATION_CREATE
from slack_router.channel_type import ChannelTypeResolver
from slack_router.classify import classify_event
from slack_router.events import InvalidIdentifierError, build_ingest_event, ingest_key, validate_identifiers
from slack_router.service import DIRECT_CONVERSATIONS, BotIdentity
from slack_router.slack_api import SlackApiPort

logger = logging.getLogger(__name__)

HTTP_TOO_MANY_REQUESTS = 429
DEFAULT_RETRY_AFTER_SECONDS = 30.0


class GapFillError(RuntimeError):
    """The job could not finish (rate limit retries exhausted, a Slack error, or a delivery failure)."""


@dataclass(frozen=True)
class GapFillSettings:
    """What to read and how fast. Rates are per second; a window is Slack timestamps (``oldest`` exclusive)."""

    channels: tuple[str, ...]
    oldest: str
    latest: str
    input_topic: str
    requests_per_second: float = 0.5
    events_per_second: float = 50.0
    page_size: int = 200
    max_rate_limit_retries: int = 5
    delivery_timeout_seconds: float = 30.0


@dataclass
class GapFillReport:
    """Counters of one run (never message content)."""

    channels: int = 0
    messages_seen: int = 0
    events_produced: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    requests: int = 0
    rate_limited: int = 0

    def skip(self, reason: str) -> None:
        """Count one skipped message by reason."""
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


class Pacer:
    """Spaces calls at least ``1 / rate`` seconds apart on the injected clock."""

    def __init__(self, *, clock: ClockPort, per_second: float) -> None:
        self._clock = clock
        self._interval = 1.0 / per_second
        self._next_at: float | None = None

    def wait(self) -> None:
        """Sleep until the next call is allowed, then reserve the following slot."""
        now = self._clock.monotonic()
        if self._next_at is not None and now < self._next_at:
            self._clock.sleep(self._next_at - now)
            now = self._clock.monotonic()
        self._next_at = now + self._interval


class GapFillJob:
    """Read the history of each channel in the window and produce ``create`` events for its messages."""

    def __init__(
        self,
        *,
        settings: GapFillSettings,
        slack: SlackApiPort,
        producer: ProducerPort,
        serializer: ValueSerializer,
        resolver: ChannelTypeResolver,
        bot: BotIdentity,
        clock: ClockPort,
        metrics: MetricsRegistry,
    ) -> None:
        self._settings = settings
        self._slack = slack
        self._producer = producer
        self._serializer = serializer
        self._resolver = resolver
        self._bot = bot
        self._clock = clock
        self._metrics = metrics
        self._requests = Pacer(clock=clock, per_second=settings.requests_per_second)
        self._events = Pacer(clock=clock, per_second=settings.events_per_second)
        self._report = GapFillReport()

    def run(self) -> GapFillReport:
        """Fill every configured channel and return the counters.

        Raises:
            GapFillError: Slack kept rate limiting, Slack failed, or an event could not be delivered.
        """
        for channel_id in self._settings.channels:
            self._fill_channel(channel_id=channel_id)
        return self._report

    def _fill_channel(self, *, channel_id: str) -> None:
        """Fill one channel; direct conversations and unreadable ids are skipped."""
        self._report.channels += 1
        try:
            validate_identifiers(channel_id=channel_id, message_ts="1.0")
        except InvalidIdentifierError:
            self._report.skip("invalid_channel")
            logger.warning("channel skipped: not a channel or private channel id")
            return
        try:
            channel_type = self._resolver.resolve(channel_id=channel_id, envelope_channel_type="")
        except ChannelTypeLookupError as error:
            msg = "gap fill stopped: the channel type lookup failed"
            raise GapFillError(msg) from error
        if channel_type in DIRECT_CONVERSATIONS:
            self._report.skip("direct_message")
            return
        seen: set[str] = set()
        for message in self._history(channel_id=channel_id):
            self._emit(channel_id=channel_id, message=message, seen=seen)
            if _starts_thread(message):
                for reply in self._replies(channel_id=channel_id, thread_ts=str(message["ts"])):
                    self._emit(channel_id=channel_id, message=reply, seen=seen)

    def _emit(self, *, channel_id: str, message: Mapping[str, Any], seen: set[str]) -> None:
        """Classify one message and produce its ``create`` event once per run."""
        message_ts = str(message.get("ts") or "")
        if message_ts in seen:
            return
        seen.add(message_ts)
        self._report.messages_seen += 1
        decision = classify_event(
            event={"type": "message", "channel": channel_id, **message},
            bot_user_id=self._bot.user_id,
            bot_id=self._bot.bot_id,
        )
        if OPERATION_CREATE not in decision.operations:
            self._report.skip(decision.reason or "not_ingested")
            return
        try:
            value = build_ingest_event(
                team_id=self._bot.team_id,
                channel_id=decision.channel_id,
                message_ts=decision.message_ts,
                thread_ts=decision.thread_ts,
                edit_ts="",
                operation=OPERATION_CREATE,
                now=self._clock.now(),
            )
        except InvalidIdentifierError:
            self._report.skip("invalid_identifier")
            return
        self._produce(
            key=ingest_key(team_id=self._bot.team_id, channel_id=decision.channel_id, message_ts=decision.message_ts),
            value=value,
        )

    def _produce(self, *, key: str, value: Mapping[str, Any]) -> None:
        """Produce one event at the configured event rate and wait for the broker."""
        self._events.wait()
        try:
            payload = self._serializer.serialize(value=value, topic=self._settings.input_topic)
        except SerializationFailedError:
            self._report.skip("schema_mismatch")
            return
        try:
            deliver_sync(
                producer=self._producer,
                topic=self._settings.input_topic,
                value=payload,
                key=key,
                timeout_seconds=self._settings.delivery_timeout_seconds,
            )
        except DeliveryError as error:
            self._metrics.inc("slack_gap_fill_delivery_failures_total")
            msg = "gap fill stopped: an event could not be delivered"
            raise GapFillError(msg) from error
        self._report.events_produced += 1
        self._metrics.inc("slack_gap_fill_events_total")

    def _history(self, *, channel_id: str) -> Iterator[Mapping[str, Any]]:
        """Yield the messages of the window, newest first, page by page."""
        cursor: str | None = None
        while True:
            response = self._call(
                partial(
                    self._slack.conversations_history,
                    channel=channel_id,
                    cursor=cursor,
                    oldest=self._settings.oldest,
                    latest=self._settings.latest,
                    limit=self._settings.page_size,
                    inclusive=False,
                )
            )
            yield from _messages(response)
            cursor = _next_cursor(response)
            if not cursor:
                return

    def _replies(self, *, channel_id: str, thread_ts: str) -> Iterator[Mapping[str, Any]]:
        """Yield the replies of one thread that fall inside the window (the parent comes with the history)."""
        cursor: str | None = None
        while True:
            response = self._call(
                partial(
                    self._slack.conversations_replies,
                    channel=channel_id,
                    ts=thread_ts,
                    cursor=cursor,
                    oldest=self._settings.oldest,
                    latest=self._settings.latest,
                    limit=self._settings.page_size,
                    inclusive=False,
                )
            )
            for message in _messages(response):
                if str(message.get("ts")) != thread_ts:
                    yield message
            cursor = _next_cursor(response)
            if not cursor:
                return

    def _call(self, request: Callable[[], Any]) -> Any:
        """Run one paced Slack request; on HTTP 429 wait ``Retry-After`` and try again, a bounded number of times."""
        from slack_sdk.errors import SlackApiError

        for attempt in range(self._settings.max_rate_limit_retries + 1):
            self._requests.wait()
            self._report.requests += 1
            try:
                return request()
            except SlackApiError as error:
                retry_after = _retry_after(error)
                if retry_after is None:
                    self._metrics.inc("slack_gap_fill_slack_errors_total")
                    msg = "gap fill stopped: Slack returned an error"
                    raise GapFillError(msg) from error
                self._report.rate_limited += 1
                self._metrics.inc("slack_gap_fill_rate_limited_total")
                count_rate_limit(metrics=self._metrics, component="gap_fill")
                logger.warning(
                    "slack rate limited the gap fill; waiting %s seconds (attempt %s)", retry_after, attempt + 1
                )
                self._clock.sleep(retry_after)
        msg = "gap fill stopped: Slack kept rate limiting"
        raise GapFillError(msg)


def _starts_thread(message: Mapping[str, Any]) -> bool:
    """Return True when the history message is the parent of replies."""
    return bool(message.get("reply_count")) and str(message.get("thread_ts") or "") == str(message.get("ts") or "")


def _messages(response: Any) -> Sequence[Mapping[str, Any]]:
    """Return the ``messages`` of a history or replies page."""
    messages = response.get("messages") if hasattr(response, "get") else None
    return [item for item in messages if isinstance(item, Mapping)] if isinstance(messages, list) else []


def _next_cursor(response: Any) -> str:
    """Return the cursor of the next page, or the empty string on the last page."""
    metadata = response.get("response_metadata") if hasattr(response, "get") else None
    cursor = metadata.get("next_cursor") if isinstance(metadata, Mapping) else None
    return cursor if isinstance(cursor, str) else ""


def _retry_after(error: Any) -> float | None:
    """Return the seconds Slack asked us to wait when ``error`` is a rate-limit response, otherwise None."""
    response = getattr(error, "response", None)
    if getattr(response, "status_code", None) != HTTP_TOO_MANY_REQUESTS:
        return None
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw is None:
        return DEFAULT_RETRY_AFTER_SECONDS
    try:
        return max(float(raw), 0.0)
    except (TypeError, ValueError):
        return DEFAULT_RETRY_AFTER_SECONDS
