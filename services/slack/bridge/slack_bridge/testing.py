# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Fakes and builders for the bridge tests: a Socket Mode connection, live-shaped envelopes, and a wired service."""

import json
from typing import Any

from slack_bridge.cli import build_service
from slack_bridge.relay import AckError
from slack_bridge.service import BridgeService
from slack_bridge.settings import BridgeSettings
from slack_bridge.socket_client import MessageHandler, SocketConnectError
from slack_common.metrics import MetricsRegistry
from slack_common.testing import FAKE_APP_TOKEN, FakeClock, FakeProducer


class FakeSocket:
    """Records acknowledgements and lets a test deliver envelopes and drop or restore the connection."""

    def __init__(self) -> None:
        self.handlers: list[MessageHandler] = []
        self.connected = False
        self.connect_attempts = 0
        self.connect_error: SocketConnectError | None = None
        self.ack_error: AckError | None = None
        self.acked: list[str] = []
        self.closed = False
        self.close_acked_count = 0

    def add_handler(self, handler: MessageHandler) -> None:
        """Register a handler."""
        self.handlers.append(handler)

    def connect(self) -> None:
        """Open the connection unless ``connect_error`` is set."""
        self.connect_attempts += 1
        if self.connect_error is not None:
            raise self.connect_error
        self.connected = True

    def is_connected(self) -> bool:
        """Return the scripted connection state."""
        return self.connected

    def acknowledge(self, envelope_id: str) -> None:
        """Record an acknowledgement or raise ``ack_error``."""
        if self.ack_error is not None:
            raise self.ack_error
        self.acked.append(envelope_id)

    def close(self) -> None:
        """Mark the socket closed."""
        self.closed = True
        self.close_acked_count = len(self.acked)

    def deliver(self, message: dict[str, Any]) -> str:
        """Hand one message to the handlers as the SDK would, returning the raw text that was passed."""
        raw = json.dumps(message)
        for handler in self.handlers:
            handler(raw, message)
        return raw


ENV = {"KAFKA_BOOTSTRAP_SERVERS": "broker:9092", "SLACK_APP_TOKEN": FAKE_APP_TOKEN}


def live_envelope(*, envelope_id: str = "env-1", **extra: Any) -> dict[str, Any]:
    """A live-shaped Socket Mode ``events_api`` envelope: the team id is only in ``payload.team_id``."""
    envelope: dict[str, Any] = {
        "envelope_id": envelope_id,
        "type": "events_api",
        "accepts_response_payload": False,
        "payload": {
            "token": "legacy",
            "team_id": "T123",
            "api_app_id": "A1",
            "type": "event_callback",
            "event": {
                "type": "message",
                "channel": "C1",
                "ts": "1700000000.000100",
                "user": "U1",
                "text": "hello",
                "channel_type": "channel",
            },
        },
    }
    envelope.update(extra)
    return envelope


class Harness:
    """A bridge service over fakes."""

    def __init__(self, *, producer_mode: str = "success", **settings_env: str) -> None:
        self.settings = BridgeSettings.from_environment(env={**ENV, **settings_env})
        self.producer = FakeProducer(mode=producer_mode)
        self.socket = FakeSocket()
        self.clock = FakeClock()
        self.metrics = MetricsRegistry()
        self.service: BridgeService = build_service(
            settings=self.settings,
            producer=self.producer,
            socket=self.socket,
            clock=self.clock,
            metrics=self.metrics,
        )

    def send(self, envelope: dict[str, Any]) -> str:
        """Deliver one envelope through the socket and return the raw text."""
        return self.socket.deliver(envelope)

    @staticmethod
    def raw(envelope: dict[str, Any]) -> str:
        """Return the JSON text for an envelope."""
        return json.dumps(envelope)
