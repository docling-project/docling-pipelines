# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the question lease adapters."""

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.adapters.postgres_lease import PostgresQuestionLeaseAdapter
from slack_answerer.domain.exceptions import LeaseAcquisitionError
from slack_answerer.domain.models import LeaseState
from slack_common.testing import FakeClock


def test_in_memory_lease_lifecycle_and_reclaim() -> None:
    clock = FakeClock(start=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC))
    leases = InMemoryLeaseAdapter(clock=clock)

    # 1. Acquire new lease
    ok = leases.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-1", ttl_seconds=60.0)
    assert ok is True

    # 2. Second replica cannot acquire while active
    ok2 = leases.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-2", ttl_seconds=60.0)
    assert ok2 is False

    # 3. Heartbeat extends expiry
    hb = leases.heartbeat(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-1", ttl_seconds=120.0)
    assert hb is True

    # Heartbeat from wrong holder fails
    hb_wrong = leases.heartbeat(
        team_id="T1", channel_id="C1", message_ts="100.0", holder="wrong-holder", ttl_seconds=120.0
    )
    assert hb_wrong is False

    # 4. Advance time past expiry -> replica-2 reclaims
    clock.advance(150.0)
    reclaimed = leases.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-2", ttl_seconds=60.0)
    assert reclaimed is True

    # 5. Complete lease -> cannot be acquired even after time advances
    leases.complete(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-2")
    clock.advance(500.0)
    assert (
        leases.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-1", ttl_seconds=60.0) is False
    )

    # Complete from wrong holder returns False
    assert leases.complete(team_id="T1", channel_id="C1", message_ts="100.0", holder="wrong") is False

    # 6. Release lease -> can be acquired again
    leases.release(team_id="T1", channel_id="C1", message_ts="100.0")
    assert (
        leases.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-1", ttl_seconds=60.0) is True
    )

    # 7. Test get() and prune_completed()
    rec = leases.get(team_id="T1", channel_id="C1", message_ts="100.0")
    assert rec is not None
    assert rec.state == LeaseState.IN_PROGRESS

    leases.complete(team_id="T1", channel_id="C1", message_ts="100.0", holder="replica-1")
    pruned = leases.prune_completed(cutoff=clock.now() + timedelta(hours=1))
    assert pruned == 1
    assert leases.get(team_id="T1", channel_id="C1", message_ts="100.0") is None


def test_postgres_lease_adapter_methods() -> None:
    """Test PostgresQuestionLeaseAdapter methods with mocked engine."""
    mock_engine = MagicMock()
    mock_conn = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn
    mock_engine.connect.return_value.__enter__.return_value = mock_conn

    adapter = PostgresQuestionLeaseAdapter(engine=mock_engine)

    # 1. Acquire new
    mock_conn.execute.return_value.fetchall.return_value = [("in_progress",)]
    assert adapter.acquire(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0) is True

    # 2. Acquire via reclaim
    mock_conn.execute.return_value.fetchall.side_effect = [[], [("in_progress",)]]
    assert adapter.acquire(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0) is True

    # 3. Acquire failed (active)
    mock_conn.execute.return_value.fetchall.side_effect = [[], []]
    assert adapter.acquire(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0) is False

    # 4. Heartbeat
    mock_conn.execute.return_value.fetchall.side_effect = None
    mock_conn.execute.return_value.fetchall.return_value = [("in_progress",)]
    assert adapter.heartbeat(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0) is True

    # 5. Complete
    mock_conn.execute.return_value.fetchall.return_value = [("completed",)]
    assert adapter.complete(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1") is True

    # 6. Get
    row_mapping = {
        "team_id": "T1",
        "channel_id": "C1",
        "message_ts": "1.0",
        "state": "completed",
        "holder": "h1",
        "expires_at": datetime.now(UTC),
        "completed_at": datetime.now(UTC),
        "created_at": datetime.now(UTC),
    }
    mock_conn.execute.return_value.mappings.return_value.first.return_value = row_mapping
    rec = adapter.get(team_id="T1", channel_id="C1", message_ts="1.0")
    assert rec is not None
    assert rec.state == LeaseState.COMPLETED

    # Get non-existent
    mock_conn.execute.return_value.mappings.return_value.first.return_value = None
    assert adapter.get(team_id="T1", channel_id="C1", message_ts="2.0") is None

    # 7. Release
    mock_conn.execute.return_value.fetchall.return_value = [("completed",)]
    assert adapter.release(team_id="T1", channel_id="C1", message_ts="1.0") is True

    # 8. Prune completed
    mock_conn.execute.return_value.rowcount = 5
    assert adapter.prune_completed(cutoff=datetime.now(UTC), batch_size=100) == 5

    # 9. Error handling sanitizes credentials/URIs and close() disposes engine
    mock_conn.execute.side_effect = RuntimeError(
        "DB connection lost postgresql+psycopg2://slack:supersecret@db.internal:5432/slack"  # pragma: allowlist secret
    )
    with pytest.raises(LeaseAcquisitionError) as err_info:
        adapter.acquire(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0)
    assert "supersecret" not in str(err_info.value)
    with pytest.raises(LeaseAcquisitionError):
        adapter.heartbeat(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1", ttl_seconds=30.0)
    with pytest.raises(LeaseAcquisitionError):
        adapter.complete(team_id="T1", channel_id="C1", message_ts="1.0", holder="h1")
    with pytest.raises(LeaseAcquisitionError):
        adapter.get(team_id="T1", channel_id="C1", message_ts="1.0")
    with pytest.raises(LeaseAcquisitionError):
        adapter.release(team_id="T1", channel_id="C1", message_ts="1.0")
    with pytest.raises(LeaseAcquisitionError):
        adapter.prune_completed(cutoff=datetime.now(UTC))

    adapter.close()
    mock_engine.dispose.assert_called_once()
