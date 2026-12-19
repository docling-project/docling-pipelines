"""Liveness bookkeeping."""

from slack_bridge.state import BridgeState


def test_a_new_state_counts_from_its_start_so_a_never_connected_bridge_goes_unhealthy() -> None:
    state = BridgeState(connection_lost_seconds=10, delivery_failure_seconds=10, started_at=100.0)
    assert state.status(now=105.0).healthy
    assert not state.status(now=111.0).healthy


def test_inflight_and_reconnect_counters() -> None:
    state = BridgeState(connection_lost_seconds=10, delivery_failure_seconds=10)
    state.note_started()
    assert state.inflight == 1
    state.note_delivery(ok=True, now=1.0)
    state.note_delivery(ok=True, now=1.0)
    assert state.inflight == 0
    assert not state.note_connection(connected=True, now=1.0)
    assert not state.note_connection(connected=False, now=2.0)
    assert not state.note_connection(connected=False, now=3.0)
    assert state.note_connection(connected=True, now=4.0)
    assert state.reconnects == 1
