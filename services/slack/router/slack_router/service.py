# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The router: one raw record in, zero to three events out, committed only after every output is durable.

The router is stateless per record. It holds no timers and no queued work, so a crash or a rebalance never loses
anything: an uncommitted record is simply read again, and every output is deterministic and idempotent downstream.
"""

import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any

from confluent_kafka import KafkaException, TopicPartition

from slack_common.clock import ClockPort
from slack_common.delivery import DeliveryError, deliver_sync
from slack_common.envelope import contract_envelope
from slack_common.health import HealthStatus
from slack_common.kafka import decode_headers, error_code_name
from slack_common.metric_names import METRIC_ROUTER_DELIVERY_FAILURES
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ConsumerPort, MessagePort, ProducerPort
from slack_common.registry import SerializationFailedError, ValueSerializer
from slack_common.timing import stage_timer
from slack_kafka_contracts import ChannelTypeLookupError, resolve_team_id
from slack_kafka_contracts.constants import CHANNEL_TYPE_IM, CHANNEL_TYPE_MPIM, TEAM_ID_UNKNOWN
from slack_router.channel_type import ChannelTypeResolver
from slack_router.classify import Decision, classify_event
from slack_router.events import (
    InvalidIdentifierError,
    build_ingest_event,
    build_question_event,
    ingest_key,
    validate_identifiers,
)
from slack_router.settings import RouterSettings
from slack_router.slack_api import SlackApiPort

logger = logging.getLogger(__name__)

DIRECT_CONVERSATIONS = frozenset({CHANNEL_TYPE_IM, CHANNEL_TYPE_MPIM})


class RecordRetryError(RuntimeError):
    """The record could not be fully processed and must be read again (its offset stays uncommitted)."""


@dataclass(frozen=True)
class BotIdentity:
    """Who the bot is, from ``auth.test`` at startup."""

    user_id: str
    bot_id: str
    team_id: str


@dataclass(frozen=True)
class RoutedOutput:
    """One event to produce: its topic, key, value, and (for questions) the identity used to suppress duplicates."""

    topic: str
    key: str
    value: Mapping[str, Any]
    label: str
    question_identity: str = ""


def fetch_bot_identity(*, slack: SlackApiPort) -> BotIdentity:
    """Call ``auth.test`` once and return the bot's user id, bot id, and team id."""
    auth = slack.auth_test()
    return BotIdentity(
        user_id=str(auth["user_id"]),
        bot_id=str(auth.get("bot_id") or ""),
        team_id=str(auth.get("team_id") or ""),
    )


class RouterService:
    """Consume ``slack.raw``, classify, produce, then commit."""

    def __init__(
        self,
        *,
        settings: RouterSettings,
        consumer: ConsumerPort,
        producer: ProducerPort,
        serializer: ValueSerializer,
        resolver: ChannelTypeResolver,
        bot: BotIdentity,
        clock: ClockPort,
        metrics: MetricsRegistry,
    ) -> None:
        self._settings = settings
        self._consumer = consumer
        self._producer = producer
        self._serializer = serializer
        self._resolver = resolver
        self._bot = bot
        self._clock = clock
        self._metrics = metrics
        self._stop = threading.Event()
        self._recent_questions: OrderedDict[str, None] = OrderedDict()
        self._failing_since: float | None = None

    def liveness(self) -> HealthStatus:
        """Return unhealthy when records have been failing for longer than the configured period."""
        failing_since = self._failing_since
        if (
            failing_since is not None
            and self._clock.monotonic() - failing_since > self._settings.unhealthy_after_seconds
        ):
            return HealthStatus(healthy=False, reason="records failing to process")
        return HealthStatus(healthy=True)

    def request_stop(self) -> None:
        """Ask :meth:`run` to finish after the record in progress (safe from a signal handler)."""
        self._stop.set()

    def run(self) -> int:
        """Subscribe and process records until a stop is requested. Return 0."""
        self._consumer.subscribe(
            [self._settings.raw_topic],
            on_assign=self._on_assign,
            on_revoke=self._on_revoke,
            on_lost=self._on_lost,
        )
        try:
            while not self._stop.is_set():
                self.poll_once(timeout=1.0)
        finally:
            self._producer.flush(self._settings.delivery_timeout_seconds)
            self._consumer.close()
        return 0

    def poll_once(self, *, timeout: float) -> bool:
        """Fetch and process at most one record. Return True when a record was processed and committed."""
        message = self._consumer.poll(timeout)
        if message is None:
            return False
        error = message.error()
        if error is not None:
            self._metrics.inc("slack_router_consume_errors_total", labels={"error": error_code_name(error)})
            logger.warning("consume error: %s", error_code_name(error))
            return False
        return self.process(message)

    def process(self, message: MessagePort) -> bool:
        """Process one raw record and commit it. Return False when it must be read again."""
        try:
            with self._stage("classify"):
                outputs = self._plan(message)
            if outputs is None:
                self._metrics.inc("slack_router_unparseable_total")
                logger.warning(
                    "unparseable raw record topic=%s partition=%s offset=%s",
                    message.topic(),
                    message.partition(),
                    message.offset(),
                )
                outputs = []
            with self._stage("deliver"):
                self._deliver(outputs)
            with self._stage("commit"):
                self._commit(message)
        except RecordRetryError as error:
            self._retry(message=message, error=error)
            return False
        self._failing_since = None
        self._remember(outputs)
        self._metrics.inc("slack_router_records_total", labels={"outcome": "committed"})
        return True

    def _stage(self, stage: str) -> AbstractContextManager[None]:
        """Time one stage of record processing into ``slack_stage_duration_seconds``."""
        return stage_timer(metrics=self._metrics, service="router", stage=stage, clock=self._clock)

    def _plan(self, message: MessagePort) -> list[RoutedOutput] | None:
        """Return the outputs for a record, or None when the record cannot be parsed."""
        envelope = _parse_envelope(message.value())
        if envelope is None:
            return None
        event = _event_of(envelope)
        if envelope.get("type") != "events_api" or event is None:
            self._dropped(reason="not_an_event")
            return []
        decision = classify_event(event=event, bot_user_id=self._bot.user_id, bot_id=self._bot.bot_id)
        if not decision.has_output:
            self._dropped(reason=decision.reason or "no_output")
            return []
        if decision.question_text and self._settings.ingest_only:
            self._dropped(reason="ingest_only_question")
            return []
        if self._is_direct_message(decision=decision):
            return []
        try:
            validate_identifiers(
                channel_id=decision.channel_id, message_ts=decision.message_ts, thread_ts=decision.thread_ts
            )
        except InvalidIdentifierError:
            self._dropped(reason="invalid_identifier")
            return []
        team_id = self._team_id(envelope=envelope, message=message)
        channel_type = self._channel_type(decision=decision)
        if channel_type in DIRECT_CONVERSATIONS:
            self._dropped(reason="direct_message")
            logger.info("direct conversation dropped channel_type=%s", channel_type)
            return []
        return self._outputs(decision=decision, team_id=team_id, channel_type=channel_type)

    def _outputs(self, *, decision: Decision, team_id: str, channel_type: str) -> list[RoutedOutput]:
        """Build the ordered outputs of one decision: ingest operations first (``delete`` before ``update``)."""
        key = ingest_key(team_id=team_id, channel_id=decision.channel_id, message_ts=decision.message_ts)
        outputs: list[RoutedOutput] = []
        now = self._clock.now()
        for operation in decision.operations:
            value = build_ingest_event(
                team_id=team_id,
                channel_id=decision.channel_id,
                message_ts=decision.message_ts,
                thread_ts=decision.thread_ts,
                edit_ts=decision.edit_ts,
                operation=operation,
                now=now,
            )
            outputs.append(
                RoutedOutput(topic=self._settings.input_topic, key=key, value=value, label=value["routing_key"])
            )
        if decision.question_text:
            if key in self._recent_questions:
                self._dropped(reason="duplicate_question")
                return outputs
            question = build_question_event(
                team_id=team_id,
                channel_id=decision.channel_id,
                channel_type=channel_type,
                user_id=decision.user_id,
                message_ts=decision.message_ts,
                thread_ts=decision.thread_ts,
                question_text=decision.question_text,
            )
            outputs.append(
                RoutedOutput(
                    topic=self._settings.questions_topic,
                    key=key,
                    value=question,
                    label="question",
                    question_identity=key,
                )
            )
        return outputs

    def _is_direct_message(self, *, decision: Decision) -> bool:
        """Drop events whose channel id says direct message (``D...``) or whose envelope says ``im``/``mpim``."""
        if decision.channel_id.startswith("D") or decision.envelope_channel_type in DIRECT_CONVERSATIONS:
            self._dropped(reason="direct_message")
            logger.info("direct conversation dropped")
            return True
        return False

    def _channel_type(self, *, decision: Decision) -> str:
        """Resolve the channel type; a failed lookup sends the record back for another attempt."""
        try:
            return self._resolver.resolve(
                channel_id=decision.channel_id, envelope_channel_type=decision.envelope_channel_type
            )
        except ChannelTypeLookupError as error:
            self._metrics.inc("slack_router_lookup_failures_total")
            msg = "channel type lookup failed"
            raise RecordRetryError(msg) from error

    @staticmethod
    def _team_id(*, envelope: Mapping[str, Any], message: MessagePort) -> str:
        """Return the team id from the envelope (live ``payload.team_id`` included), else from the raw header."""
        team_id = resolve_team_id(contract_envelope(envelope))
        if team_id == TEAM_ID_UNKNOWN:
            header_team = decode_headers(message).get("team_id", "")
            if header_team and header_team != TEAM_ID_UNKNOWN:
                return header_team
        return team_id

    def _deliver(self, outputs: list[RoutedOutput]) -> None:
        """Produce the outputs in order, waiting for each delivery before the next (so ``delete`` precedes ``update``)."""
        for output in outputs:
            try:
                value = self._serializer.serialize(value=output.value, topic=output.topic)
            except SerializationFailedError:
                self._metrics.inc("slack_router_invalid_events_total", labels={"topic": output.topic})
                logger.warning("event dropped: it does not match the registered schema topic=%s", output.topic)
                continue
            try:
                deliver_sync(
                    producer=self._producer,
                    topic=output.topic,
                    value=value,
                    key=output.key,
                    timeout_seconds=self._settings.delivery_timeout_seconds,
                )
            except DeliveryError as error:
                self._metrics.inc(METRIC_ROUTER_DELIVERY_FAILURES, labels={"topic": output.topic})
                raise RecordRetryError(str(error)) from error
            self._metrics.inc("slack_router_events_produced_total", labels={"kind": output.label})

    def _commit(self, message: MessagePort) -> None:
        """Commit synchronously; a failed commit sends the record back (reprocessing is idempotent)."""
        try:
            self._consumer.commit(message=message, asynchronous=False)
        except KafkaException as error:
            self._metrics.inc("slack_router_commit_failures_total")
            msg = "offset commit failed"
            raise RecordRetryError(msg) from error

    def _retry(self, *, message: MessagePort, error: RecordRetryError) -> None:
        """Leave the offset uncommitted, rewind to the record, and back off before the next attempt."""
        if self._failing_since is None:
            self._failing_since = self._clock.monotonic()
        self._metrics.inc("slack_router_records_total", labels={"outcome": "retry"})
        logger.warning(
            "record will be processed again topic=%s partition=%s offset=%s: %s",
            message.topic(),
            message.partition(),
            message.offset(),
            error,
        )
        self._consumer.seek(
            TopicPartition(str(message.topic()), int(message.partition() or 0), int(message.offset() or 0))
        )
        self._clock.sleep(self._settings.retry_backoff_seconds)

    def _remember(self, outputs: list[RoutedOutput]) -> None:
        """Remember produced question identities (a bounded cache, only a hint: the answerer's lease is the backstop)."""
        for output in outputs:
            if output.question_identity:
                self._recent_questions[output.question_identity] = None
                self._recent_questions.move_to_end(output.question_identity)
        while len(self._recent_questions) > self._settings.recent_question_keys:
            self._recent_questions.popitem(last=False)

    def _dropped(self, *, reason: str) -> None:
        """Count one dropped event by reason (never logs message text)."""
        self._metrics.inc("slack_router_dropped_total", labels={"reason": reason})

    @staticmethod
    def _on_assign(consumer: Any, partitions: list[Any]) -> None:
        """Log assigned partitions."""
        del consumer
        logger.info("partitions assigned count=%s", len(partitions))

    def _on_revoke(self, consumer: Any, partitions: list[Any]) -> None:
        """Flush the producer before partitions leave; every processed record is already committed."""
        del consumer
        remaining = self._producer.flush(self._settings.delivery_timeout_seconds)
        logger.info("partitions revoked count=%s unflushed=%s", len(partitions), remaining)

    @staticmethod
    def _on_lost(consumer: Any, partitions: list[Any]) -> None:
        """Log lost partitions (nothing is held in memory, so there is nothing to discard)."""
        del consumer
        logger.warning("partitions lost count=%s", len(partitions))


def _parse_envelope(value: bytes | str | None) -> dict[str, Any] | None:
    """Return the envelope as a dict, or None when the value is missing or not a JSON object."""
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _event_of(envelope: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """Return ``payload.event`` when it is a mapping."""
    payload = envelope.get("payload")
    event = payload.get("event") if isinstance(payload, Mapping) else None
    return event if isinstance(event, Mapping) else None
