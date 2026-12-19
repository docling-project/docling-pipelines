# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Liveness bookkeeping: how long the Socket Mode connection has been down and how long delivery has been failing."""

import threading

from slack_common.health import HealthStatus


class BridgeState:
    """Thread-safe view of the bridge's health, fed by the monitor loop and the delivery callbacks."""

    def __init__(
        self, *, connection_lost_seconds: float, delivery_failure_seconds: float, started_at: float = 0.0
    ) -> None:
        self._lock = threading.Lock()
        self._connection_lost_seconds = connection_lost_seconds
        self._delivery_failure_seconds = delivery_failure_seconds
        self._disconnected_since: float | None = started_at
        self._failing_since: float | None = None
        self._inflight = 0
        self._reconnects = 0
        self._ever_connected = False

    @property
    def ever_connected(self) -> bool:
        """Return whether a connection was ever observed (after that, the SDK reconnects by itself)."""
        with self._lock:
            return self._ever_connected

    @property
    def inflight(self) -> int:
        """Return the number of deliveries still waiting for their callback."""
        with self._lock:
            return self._inflight

    @property
    def reconnects(self) -> int:
        """Return the number of reconnects observed after the first connection."""
        with self._lock:
            return self._reconnects

    def note_connection(self, *, connected: bool, now: float) -> bool:
        """Record the connection state; return True when this observation is a reconnect after an outage."""
        with self._lock:
            if connected:
                reconnect = self._disconnected_since is not None and self._ever_connected
                self._disconnected_since = None
                self._ever_connected = True
                self._reconnects += int(reconnect)
                return reconnect
            if self._disconnected_since is None:
                self._disconnected_since = now
            return False

    def note_started(self) -> None:
        """Count one delivery as in flight."""
        with self._lock:
            self._inflight += 1

    def note_delivery(self, *, ok: bool, now: float) -> None:
        """Record a finished delivery; a success clears the failure window, the first failure opens it."""
        with self._lock:
            self._inflight = max(self._inflight - 1, 0)
            if ok:
                self._failing_since = None
            elif self._failing_since is None:
                self._failing_since = now

    def note_produce_failure(self, *, now: float) -> None:
        """Record a failure to even queue a record (no callback will follow)."""
        with self._lock:
            if self._failing_since is None:
                self._failing_since = now

    def status(self, *, now: float) -> HealthStatus:
        """Return unhealthy when the connection or delivery has been failing longer than its configured period."""
        with self._lock:
            if self._disconnected_since is not None and now - self._disconnected_since > self._connection_lost_seconds:
                return HealthStatus(healthy=False, reason="socket mode connection lost")
            if self._failing_since is not None and now - self._failing_since > self._delivery_failure_seconds:
                return HealthStatus(healthy=False, reason="kafka delivery failing")
            return HealthStatus(healthy=True)
