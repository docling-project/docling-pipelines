"""Tasks 2.3 and 2.4: shutdown, liveness, and an outage that must not stop the process."""

import threading

import pytest

from slack_bridge.socket_client import SocketConnectError
from slack_bridge.testing import Harness, live_envelope
from slack_common.testing import FakeKafkaError


@pytest.fixture
def harness() -> Harness:
    """A bridge over a succeeding fake producer."""
    return Harness()


def _connect(harness: Harness) -> None:
    harness.service.tick()  # connects and observes the connection


def test_shutdown_flushes_pending_deliveries_and_acknowledges_those_that_complete() -> None:
    harness = Harness(producer_mode="hold")
    _connect(harness)
    for envelope_id in ("e1", "e2"):
        harness.send(live_envelope(envelope_id=envelope_id))
    # During the flush the broker confirms e1 but not e2.
    harness.producer.on_flush = lambda: harness.producer.pending.popleft().on_delivery(  # type: ignore[misc]
        None, harness.producer.records[0].as_message()
    )
    remaining = harness.service.shutdown()
    assert remaining == 1
    assert harness.socket.acked == ["e1"]  # acknowledged while the connection was still open
    assert harness.socket.close_acked_count == 1  # the socket closed only after the flush
    assert harness.socket.closed
    assert harness.metrics.value("slack_bridge_unflushed_deliveries") == 1


def test_no_new_envelope_is_taken_after_shutdown_starts() -> None:
    harness = Harness()
    harness.service.shutdown()
    harness.send(live_envelope(envelope_id="late"))
    assert harness.producer.records == []
    assert harness.socket.acked == []
    assert harness.metrics.value("slack_bridge_rejected_total", labels={"reason": "shutting_down"}) == 1
    assert harness.service.shutdown() == 0  # idempotent


def test_run_loops_until_a_stop_is_requested_then_shuts_down() -> None:
    harness = Harness()
    polls: list[float] = []

    def _poll(timeout: float = 0) -> int:
        polls.append(timeout)
        if len(polls) == 3:
            harness.service.request_stop()
        return 0

    harness.producer.poll = _poll  # type: ignore[method-assign]
    assert harness.service.run() == 0
    assert len(polls) == 3
    assert harness.socket.closed
    assert harness.producer.flushes == [harness.settings.shutdown_flush_seconds]


def test_stale_connection_turns_liveness_unhealthy_then_recovers() -> None:
    harness = Harness(SLACK_BRIDGE_CONNECTION_LOST_SECONDS="30")
    _connect(harness)
    assert harness.service.liveness().healthy
    harness.socket.connected = False  # the SDK would reconnect by itself; the fake stays down
    harness.service.tick()
    harness.clock.advance(20)
    harness.service.tick()
    assert harness.service.liveness().healthy  # down, but inside the configured period
    harness.clock.advance(15)
    harness.service.tick()
    status = harness.service.liveness()
    assert not status.healthy
    assert status.reason == "socket mode connection lost"
    assert harness.metrics.value("slack_bridge_connected") == 0
    harness.socket.connected = True
    harness.service.tick()
    assert harness.service.liveness().healthy
    assert harness.metrics.value("slack_bridge_reconnects_total") == 1


def test_a_failed_initial_connect_is_retried_and_eventually_unhealthy() -> None:
    harness = Harness(SLACK_BRIDGE_CONNECTION_LOST_SECONDS="30")
    harness.socket.connect_error = SocketConnectError("socket mode connect failed: SlackApiError")
    harness.service.tick()
    harness.service.tick()  # inside the retry interval: no second attempt
    assert harness.socket.connect_attempts == 1
    harness.clock.advance(6)
    harness.service.tick()
    assert harness.socket.connect_attempts == 2
    harness.clock.advance(30)
    assert not harness.service.liveness().healthy
    harness.socket.connect_error = None
    harness.clock.advance(6)
    harness.service.tick()
    assert harness.service.liveness().healthy
    assert harness.metrics.value("slack_bridge_reconnects_total") == 0  # the first connection is not a reconnect


def test_persistent_delivery_failure_turns_liveness_unhealthy_and_a_success_clears_it() -> None:
    harness = Harness(producer_mode="error", SLACK_BRIDGE_DELIVERY_FAILURE_SECONDS="60")
    _connect(harness)
    harness.send(live_envelope(envelope_id="e1"))
    harness.producer.poll()
    assert harness.service.liveness().healthy  # a single failure is not yet "cannot deliver"
    harness.clock.advance(61)
    status = harness.service.liveness()
    assert not status.healthy
    assert status.reason == "kafka delivery failing"
    harness.producer.mode = "success"
    harness.send(live_envelope(envelope_id="e2"))
    harness.producer.poll()
    assert harness.service.liveness().healthy
    assert harness.socket.acked == ["e2"]


def test_queue_full_failures_also_count_towards_liveness() -> None:
    harness = Harness(SLACK_BRIDGE_DELIVERY_FAILURE_SECONDS="10")
    _connect(harness)
    harness.producer.produce_error = BufferError("queue full")
    harness.send(live_envelope())
    harness.send(live_envelope(envelope_id="e2"))  # a second failure keeps the original window start
    harness.clock.advance(11)
    assert not harness.service.liveness().healthy


def test_kafka_outage_keeps_the_process_running_and_redelivered_envelopes_are_produced_after_recovery() -> None:
    harness = Harness()
    _connect(harness)
    # Kafka unreachable: every delivery times out, Slack gets no acknowledgement, and the loop keeps running.
    harness.producer.mode = "error"
    harness.producer.error = FakeKafkaError(error_name="_MSG_TIMED_OUT")
    for index in range(3):
        harness.send(live_envelope(envelope_id=f"e{index}"))
        harness.service.tick()
    assert harness.socket.acked == []
    assert harness.service.liveness().healthy
    # Kafka restored: Slack redelivers the unacknowledged envelopes (same ids, retry_attempt set).
    harness.producer.mode = "success"
    for index in range(3):
        harness.send(live_envelope(envelope_id=f"e{index}", retry_attempt=1, retry_reason="timeout"))
        harness.service.tick()
    assert harness.socket.acked == ["e0", "e1", "e2"]
    redelivered = harness.producer.records[3:]
    assert [r.header_map()["retry_num"] for r in redelivered] == ["1", "1", "1"]
    assert harness.service.liveness().healthy


def test_broker_unavailable_at_produce_time_does_not_kill_the_loop() -> None:
    harness = Harness()
    harness.producer.produce_error = RuntimeError("broker transport failure")
    harness.send(live_envelope())
    harness.service.tick()
    harness.producer.produce_error = None
    harness.send(live_envelope(envelope_id="e2", retry_attempt=1))
    harness.service.tick()
    assert harness.socket.acked == ["e2"]


def test_request_stop_is_safe_from_another_thread() -> None:
    harness = Harness()
    thread = threading.Thread(target=harness.service.request_stop)
    thread.start()
    thread.join()
    assert harness.service.run() == 0
