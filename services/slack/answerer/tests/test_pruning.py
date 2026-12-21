# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the LeasePruner batch deletion."""

from datetime import UTC, datetime, timedelta

from slack_answerer.adapters.in_memory_lease import InMemoryLeaseAdapter
from slack_answerer.application.pruning import LeasePruner
from slack_answerer.domain.models import LeaseState


def test_pruning_deletes_old_completed_leases_and_keeps_active() -> None:
    now = datetime(2026, 1, 10, 12, 0, 0, tzinfo=UTC)
    lease_adapter = InMemoryLeaseAdapter()

    # 1. Old completed lease (older than 7d + 1d)
    lease_adapter.acquire(team_id="T1", channel_id="C1", message_ts="100.0", holder="h1", ttl_seconds=60.0)
    lease_adapter.complete(team_id="T1", channel_id="C1", message_ts="100.0", holder="h1")
    # Manually backdate completed_at
    old_record = lease_adapter.get(team_id="T1", channel_id="C1", message_ts="100.0")
    assert old_record is not None
    lease_adapter._leases[("T1", "C1", "100.0")] = old_record.__class__(
        team_id="T1",
        channel_id="C1",
        message_ts="100.0",
        state=LeaseState.COMPLETED,
        holder="h1",
        expires_at=now - timedelta(days=10),
        completed_at=now - timedelta(days=10),
        created_at=now - timedelta(days=10),
    )

    # 2. Recent completed lease (3 days old)
    lease_adapter.acquire(team_id="T1", channel_id="C1", message_ts="200.0", holder="h1", ttl_seconds=60.0)
    lease_adapter.complete(team_id="T1", channel_id="C1", message_ts="200.0", holder="h1")
    recent_record = lease_adapter.get(team_id="T1", channel_id="C1", message_ts="200.0")
    assert recent_record is not None
    lease_adapter._leases[("T1", "C1", "200.0")] = recent_record.__class__(
        team_id="T1",
        channel_id="C1",
        message_ts="200.0",
        state=LeaseState.COMPLETED,
        holder="h1",
        expires_at=now - timedelta(days=3),
        completed_at=now - timedelta(days=3),
        created_at=now - timedelta(days=3),
    )

    # 3. Active in_progress lease
    lease_adapter.acquire(team_id="T1", channel_id="C1", message_ts="300.0", holder="h1", ttl_seconds=120.0)

    pruner = LeasePruner(lease_port=lease_adapter, retention_days=7.0, margin_days=1.0, batch_size=10)
    pruned = pruner.prune_once(now=now)

    assert pruned == 1
    assert lease_adapter.get(team_id="T1", channel_id="C1", message_ts="100.0") is None
    assert lease_adapter.get(team_id="T1", channel_id="C1", message_ts="200.0") is not None
    assert lease_adapter.get(team_id="T1", channel_id="C1", message_ts="300.0") is not None
