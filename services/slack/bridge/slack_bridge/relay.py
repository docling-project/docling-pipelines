# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Produce every Socket Mode envelope to ``slack.raw`` and acknowledge Slack only from the delivery callback."""

import logging
from collections.abc import Callable, Mapping
from typing import Any

from slack_bridge.settings import SLACK_ACK_WINDOW_MS
from slack_bridge.state import BridgeState
from slack_common.clock import ClockPort
from slack_common.envelope import contract_envelope
from slack_common.kafka import encode_headers, error_code_name
from slack_common.metric_names import (
    METRIC_BRIDGE_DELIVERY_FAILURES,
    METRIC_BRIDGE_PRODUCE_ERRORS,
    METRIC_BRIDGE_PRODUCE_LATENCY,
)
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ProducerPort
from slack_kafka_contracts import build_raw_headers, raw_record_key

logger = logging.getLogger(__name__)

AckCallback = Callable[[str], None]


class AckError(RuntimeError):
    """The acknowledgement could not be sent (connection closed or failed)."""


class EnvelopeRelay:
    """Relay envelopes without interpreting them: the value is the received text, the key and headers come from the
    contract, and Slack is acknowledged only after Kafka confirms the record (never on an error or a late delivery).
    """

    def __init__(
        self,
        *,
        producer: ProducerPort,
        topic: str,
        ack: AckCallback,
        clock: ClockPort,
        metrics: MetricsRegistry,
        state: BridgeState,
        ack_window_seconds: float = SLACK_ACK_WINDOW_MS / 1000,
    ) -> None:
        self._producer = producer
        self._topic = topic
        self._ack = ack
        self._clock = clock
        self._metrics = metrics
        self._state = state
        self._ack_window_seconds = ack_window_seconds
        self._accepting = True

    @property
    def accepting(self) -> bool:
        """Return whether new envelopes are still taken (False once shutdown started)."""
        return self._accepting

    def stop_accepting(self) -> None:
        """Stop taking new envelopes; deliveries already queued still complete and are acknowledged."""
        self._accepting = False

    def handle(self, *, raw_message: str | bytes, envelope: Mapping[str, Any]) -> bool:
        """Produce one envelope. Return True when it was queued for delivery, False when it was not relayed.

        Messages without an ``envelope_id`` (for example ``hello``) need no acknowledgement and are not relayed.
        Nothing here raises: a failure leaves the envelope unacknowledged so Slack redelivers it.
        """
        envelope_id = envelope.get("envelope_id")
        if not isinstance(envelope_id, str) or not envelope_id:
            logger.debug("socket mode message without envelope_id not relayed type=%s", envelope.get("type"))
            return False
        if not self._accepting:
            self._metrics.inc("slack_bridge_rejected_total", labels={"reason": "shutting_down"})
            return False
        self._metrics.inc("slack_bridge_envelopes_received_total")
        received = self._clock.monotonic()
        normalized = contract_envelope(envelope)
        value = raw_message.encode("utf-8") if isinstance(raw_message, str) else raw_message
        headers = build_raw_headers(envelope=normalized, received_at=self._clock.now())

        def _on_delivery(error: Any, message: Any) -> None:
            del message
            self._on_delivery(error=error, envelope_id=envelope_id, received=received)

        try:
            self._state.note_started()
            self._producer.produce(
                self._topic,
                value=value,
                key=raw_record_key(normalized),
                headers=encode_headers(headers),
                on_delivery=_on_delivery,
            )
        except (BufferError, ValueError, RuntimeError) as error:
            self._state.note_delivery(ok=False, now=self._clock.monotonic())
            self._metrics.inc(METRIC_BRIDGE_PRODUCE_ERRORS, labels={"reason": type(error).__name__})
            logger.warning("produce failed, envelope not acknowledged: %s", type(error).__name__)
            return False
        return True

    def _on_delivery(self, *, error: Any, envelope_id: str, received: float) -> None:
        """Acknowledge on success; on an error or a delivery past the window, leave the envelope for Slack to redeliver."""
        now = self._clock.monotonic()
        if error is not None:
            self._state.note_delivery(ok=False, now=now)
            self._metrics.inc(METRIC_BRIDGE_DELIVERY_FAILURES, labels={"error": error_code_name(error)})
            logger.warning("delivery failed, envelope not acknowledged: %s", error_code_name(error))
            return
        self._state.note_delivery(ok=True, now=now)
        self._metrics.inc("slack_bridge_delivered_total")
        self._metrics.set("slack_bridge_last_produce_latency_seconds", value=now - received)
        self._metrics.observe(METRIC_BRIDGE_PRODUCE_LATENCY, value=now - received)
        if now - received > self._ack_window_seconds:
            self._metrics.inc("slack_bridge_late_deliveries_total")
            logger.warning("delivery confirmed after the acknowledgement window; Slack redelivers the envelope")
            return
        try:
            self._ack(envelope_id)
        except AckError as ack_error:
            self._metrics.inc("slack_bridge_ack_failures_total")
            logger.warning("acknowledgement failed: %s", ack_error)
            return
        self._metrics.inc("slack_bridge_acked_total")
