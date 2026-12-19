# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""The bridge process: connect, relay, watch liveness, and shut down by flushing pending deliveries."""

import logging
import threading
from typing import Any

from slack_bridge.relay import EnvelopeRelay
from slack_bridge.socket_client import SocketConnectError, SocketPort
from slack_bridge.state import BridgeState
from slack_common.clock import ClockPort
from slack_common.health import HealthStatus
from slack_common.metric_names import METRIC_BRIDGE_RECONNECTS
from slack_common.metrics import MetricsRegistry
from slack_common.ports import ProducerPort

logger = logging.getLogger(__name__)

CONNECT_RETRY_SECONDS = 5.0
POLL_SECONDS = 0.2


class BridgeService:
    """Wire the socket, the relay, and the liveness state together."""

    def __init__(
        self,
        *,
        producer: ProducerPort,
        socket: SocketPort,
        relay: EnvelopeRelay,
        state: BridgeState,
        clock: ClockPort,
        metrics: MetricsRegistry,
        flush_seconds: float,
    ) -> None:
        self._producer = producer
        self._socket = socket
        self._relay = relay
        self._state = state
        self._clock = clock
        self._metrics = metrics
        self._flush_seconds = flush_seconds
        self._stop = threading.Event()
        self._last_connect_attempt: float | None = None
        self._shutdown_done = False
        socket.add_handler(self._on_message)

    def liveness(self) -> HealthStatus:
        """Return the current liveness verdict for ``/healthz``."""
        return self._state.status(now=self._clock.monotonic())

    def request_stop(self) -> None:
        """Ask :meth:`run` to finish (safe from a signal handler)."""
        self._stop.set()

    def run(self) -> int:
        """Run until a stop is requested, then shut down. Return 0."""
        try:
            while not self._stop.is_set():
                self.tick()
        finally:
            self.shutdown()
        return 0

    def tick(self) -> None:
        """One loop pass: serve delivery callbacks and refresh the connection state."""
        self._producer.poll(POLL_SECONDS)
        self._observe_connection()

    def shutdown(self) -> int:
        """Stop receiving, flush pending deliveries, then close the socket. Return the count left undelivered.

        Deliveries that finish during the flush are acknowledged on the still-open connection; any envelope whose
        delivery did not complete stays unacknowledged, so Slack redelivers it.
        """
        if self._shutdown_done:
            return 0
        self._shutdown_done = True
        self._relay.stop_accepting()
        remaining = self._producer.flush(self._flush_seconds)
        self._metrics.set("slack_bridge_unflushed_deliveries", value=float(remaining))
        if remaining:
            logger.warning("shutdown with %s undelivered envelopes left unacknowledged", remaining)
        self._socket.close()
        return remaining

    def _on_message(self, raw_message: str, message: dict[str, Any]) -> None:
        """Relay one received Socket Mode message."""
        self._relay.handle(raw_message=raw_message, envelope=message)

    def _observe_connection(self) -> None:
        """Track connection state, count reconnects, and retry an initial connect that failed.

        After the first connection the SDK reconnects by itself, so only the initial connect is retried here.
        """
        now = self._clock.monotonic()
        if not self._state.ever_connected and not self._socket.is_connected() and self._should_connect(now=now):
            self._last_connect_attempt = now
            try:
                self._socket.connect()
            except SocketConnectError as error:
                logger.warning("%s", error)
        connected = self._socket.is_connected()
        if self._state.note_connection(connected=connected, now=now):
            self._metrics.inc(METRIC_BRIDGE_RECONNECTS)
            logger.info("socket mode connection restored")
        self._metrics.set("slack_bridge_connected", value=1.0 if connected else 0.0)
        self._metrics.set("slack_bridge_inflight_deliveries", value=float(self._state.inflight))

    def _should_connect(self, *, now: float) -> bool:
        """Return True when no connect was attempted yet or the retry interval has passed."""
        return self._last_connect_attempt is None or now - self._last_connect_attempt >= CONNECT_RETRY_SECONDS
