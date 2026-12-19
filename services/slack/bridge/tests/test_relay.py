"""Tasks 2.1 and 2.2: produce with the contract key and headers, acknowledge from the delivery callback."""

import json
import socket
from typing import Any

import pytest

from slack_bridge.relay import AckError, EnvelopeRelay
from slack_bridge.settings import BridgeSettings
from slack_bridge.state import BridgeState
from slack_bridge.testing import Harness, live_envelope
from slack_common.clock import SystemClock
from slack_common.kafka import build_producer, producer_config
from slack_common.metrics import MetricsRegistry
from slack_common.testing import FakeKafkaError


@pytest.fixture
def harness() -> Harness:
    """A bridge over a succeeding fake producer."""
    return Harness()


def test_success_produces_with_contract_key_and_headers_then_acknowledges(harness: Harness) -> None:
    envelope = live_envelope(retry_attempt=2, retry_reason="timeout")
    raw = harness.send(envelope)
    assert harness.socket.acked == []  # nothing is acknowledged before Kafka confirms
    harness.producer.poll()
    record = harness.producer.records[0]
    assert record.topic == "slack.raw"
    assert record.key == "T123:C1:1700000000.000100"  # live envelope: team from payload.team_id
    headers = record.header_map()
    assert headers["team_id"] == "T123"
    assert headers["envelope_id"] == "env-1"
    assert headers["retry_num"] == "2"
    assert headers["retry_reason"] == "timeout"
    assert headers["received_at"].endswith("Z")
    assert record.value == raw.encode("utf-8")  # unmodified text, retry fields included
    assert json.loads(record.value or b"")["retry_attempt"] == 2
    assert harness.socket.acked == ["env-1"]


def test_header_defaults_apply_when_the_envelope_omits_them(harness: Harness) -> None:
    harness.send(live_envelope())
    harness.producer.poll()
    headers = harness.producer.records[0].header_map()
    assert (headers["retry_num"], headers["retry_reason"]) == ("0", "")


def test_non_message_envelope_uses_the_system_key_and_unknown_team(harness: Harness) -> None:
    harness.send({"envelope_id": "e9", "type": "slash_commands", "payload": {}})
    harness.producer.poll()
    record = harness.producer.records[0]
    assert record.key == "unknown:system"
    assert record.header_map()["team_id"] == "unknown"


def test_delivery_error_means_no_acknowledgement(harness: Harness) -> None:
    harness.producer.mode = "error"
    harness.send(live_envelope())
    harness.producer.poll()
    assert harness.socket.acked == []
    assert harness.metrics.value("slack_bridge_delivery_failures_total", labels={"error": "_MSG_TIMED_OUT"}) == 1
    assert harness.service.liveness().healthy


def test_delivery_timeout_means_no_acknowledgement(harness: Harness) -> None:
    harness.producer.mode = "hold"
    harness.send(live_envelope())
    harness.producer.poll()
    assert harness.socket.acked == []  # still pending: a slow broker never produces an acknowledgement
    harness.producer.resolve(error=FakeKafkaError(error_name="_MSG_TIMED_OUT"))
    assert harness.socket.acked == []


def test_delivery_confirmed_after_the_slack_window_is_not_acknowledged(harness: Harness) -> None:
    harness.producer.mode = "hold"
    harness.send(live_envelope())
    harness.clock.advance(3.5)
    harness.producer.resolve()
    assert harness.socket.acked == []
    assert harness.metrics.value("slack_bridge_late_deliveries_total") == 1


def test_a_failed_acknowledgement_is_counted_not_raised(harness: Harness) -> None:
    harness.socket.ack_error = AckError("socket closed")
    harness.send(live_envelope())
    harness.producer.poll()
    assert harness.metrics.value("slack_bridge_ack_failures_total") == 1
    assert harness.metrics.value("slack_bridge_acked_total") == 0


def test_produce_failure_does_not_raise_and_does_not_acknowledge(harness: Harness) -> None:
    harness.producer.produce_error = BufferError("queue full")
    harness.send(live_envelope())
    harness.producer.poll()
    assert harness.socket.acked == []
    assert harness.metrics.value("slack_bridge_produce_errors_total", labels={"reason": "BufferError"}) == 1


def test_messages_without_an_envelope_id_are_not_relayed(harness: Harness) -> None:
    harness.send({"type": "hello", "num_connections": 1})
    assert harness.producer.records == []


def test_redelivered_envelopes_are_relayed_again_without_deduplication(harness: Harness) -> None:
    harness.send(live_envelope(retry_attempt=0))
    harness.send(live_envelope(retry_attempt=1, retry_reason="timeout"))
    harness.producer.poll()
    assert len(harness.producer.records) == 2
    assert [r.header_map()["retry_num"] for r in harness.producer.records] == ["0", "1"]
    assert harness.socket.acked == ["env-1", "env-1"]


def test_producer_is_configured_for_durability_and_a_short_delivery_timeout() -> None:
    settings = BridgeSettings.from_environment(
        env={
            "KAFKA_BOOTSTRAP_SERVERS": "b:9092",
            "SLACK_APP_TOKEN": "xapp-" + "1-FAKE-" + "f" * 16,
        }  # pragma: allowlist secret
    )
    config = producer_config(settings=settings.kafka, overrides=settings.producer_overrides())
    assert (config["acks"], config["enable.idempotence"], config["delivery.timeout.ms"]) == ("all", True, 2000)
    build_producer(config=config)  # librdkafka accepts the combination


def test_real_producer_with_an_unreachable_broker_never_acknowledges() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        bootstrap = f"127.0.0.1:{sock.getsockname()[1]}"
    settings = BridgeSettings.from_environment(
        env={
            "KAFKA_BOOTSTRAP_SERVERS": bootstrap,
            "SLACK_APP_TOKEN": "xapp-" + "1-FAKE-" + "f" * 16,  # pragma: allowlist secret
            "SLACK_BRIDGE_DELIVERY_TIMEOUT_MS": "400",
        }
    )
    producer = build_producer(config=producer_config(settings=settings.kafka, overrides=settings.producer_overrides()))
    acked: list[str] = []

    def _ack(envelope_id: str) -> None:
        acked.append(envelope_id)

    metrics = MetricsRegistry()
    state = BridgeState(connection_lost_seconds=60, delivery_failure_seconds=60)
    relay = EnvelopeRelay(
        producer=producer, topic="slack.raw", ack=_ack, clock=SystemClock(), metrics=metrics, state=state
    )
    envelope: dict[str, Any] = live_envelope()
    assert relay.handle(raw_message=json.dumps(envelope), envelope=envelope)
    assert producer.flush(5) == 0  # the callback fired with a timeout error rather than hanging
    assert acked == []
    assert (
        sum(
            1
            for name in ("_MSG_TIMED_OUT", "_TRANSPORT", "_ALL_BROKERS_DOWN")
            if metrics.value("slack_bridge_delivery_failures_total", labels={"error": name})
        )
        == 1
    )
