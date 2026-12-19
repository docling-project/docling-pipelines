"""CLI wiring and the Socket Mode adapter."""

import json
from typing import Any

import pytest
from slack_sdk.errors import SlackClientError

from slack_bridge.cli import EXIT_CONFIG, build_kafka_producer, build_socket, main
from slack_bridge.relay import AckError
from slack_bridge.settings import BridgeSettings
from slack_bridge.socket_client import SlackSdkSocket, SocketConnectError
from slack_bridge.testing import ENV, FakeSocket
from slack_common.testing import FAKE_APP_TOKEN, FakeProducer


class _FakeSdkClient:
    def __init__(self) -> None:
        self.message_listeners: list[Any] = []
        self.responses: list[Any] = []
        self.error: BaseException | None = None
        self.connected = False
        self.closed = False

    def connect(self) -> None:
        if self.error is not None:
            raise self.error
        self.connected = True

    def is_connected(self) -> bool:
        return self.connected

    def send_socket_mode_response(self, response: Any) -> None:
        if self.error is not None:
            raise self.error
        self.responses.append(response)

    def close(self) -> None:
        self.closed = True


def test_adapter_hands_over_the_raw_text_not_a_rebuilt_dict() -> None:
    client = _FakeSdkClient()
    socket = SlackSdkSocket(client=client)  # type: ignore[arg-type]
    seen: list[tuple[str, dict[str, Any]]] = []
    socket.add_handler(lambda raw, message: seen.append((raw, message)))
    raw = json.dumps({"envelope_id": "e", "retry_attempt": 3, "retry_reason": "timeout"})
    client.message_listeners[0](client, json.loads(raw), raw)
    assert seen[0][0] == raw
    assert seen[0][1]["retry_attempt"] == 3


def test_adapter_connect_ack_and_close() -> None:
    client = _FakeSdkClient()
    socket = SlackSdkSocket(client=client)  # type: ignore[arg-type]
    assert not socket.is_connected()
    socket.connect()
    assert socket.is_connected()
    socket.acknowledge("env-7")
    assert client.responses[0].envelope_id == "env-7"
    socket.close()
    assert client.closed


def test_adapter_translates_sdk_errors() -> None:
    client = _FakeSdkClient()
    socket = SlackSdkSocket(client=client)  # type: ignore[arg-type]
    client.error = SlackClientError("boom")
    with pytest.raises(SocketConnectError, match="SlackClientError"):
        socket.connect()
    with pytest.raises(AckError, match="SlackClientError"):
        socket.acknowledge("e")
    client.error = OSError("closed")
    with pytest.raises(AckError):
        socket.acknowledge("e")


def test_build_socket_does_not_connect_and_hides_the_token() -> None:
    settings = BridgeSettings.from_environment(env=ENV)
    socket = build_socket(settings)
    assert not socket.is_connected()
    assert FAKE_APP_TOKEN not in repr(settings)


def test_build_kafka_producer_creates_a_real_idempotent_producer() -> None:
    assert build_kafka_producer(BridgeSettings.from_environment(env=ENV)) is not None


def test_main_reports_configuration_errors_without_the_values(capsys: pytest.CaptureFixture[str]) -> None:
    status = main(env={"KAFKA_BOOTSTRAP_SERVERS": "b:9092", "SLACK_APP_TOKEN": "nope"}, install_signals=False)
    assert status == EXIT_CONFIG
    assert "nope" not in capsys.readouterr().err


def test_main_runs_and_stops_cleanly() -> None:
    socket = FakeSocket()
    producer = FakeProducer()
    polls: list[int] = []

    def _poll(timeout: float = 0) -> int:
        polls.append(1)
        if len(polls) == 2:
            import os
            import signal

            os.kill(os.getpid(), signal.SIGTERM)
        return 0

    producer.poll = _poll  # type: ignore[method-assign]
    status = main(
        env={**ENV, "SLACK_HEALTH_PORT": "0", "SLACK_HEALTH_HOST": "127.0.0.1"},
        socket_factory=lambda settings: socket,
        producer_factory=lambda settings: producer,
    )
    assert status == 0
    assert socket.closed
    assert socket.connect_attempts == 1
