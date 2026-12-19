# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""In-memory question lease adapter for unit tests and local doubles."""

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from slack_answerer.domain.models import LeaseRecord, LeaseState
from slack_answerer.domain.ports import QuestionLeasePort


class InMemoryLeaseAdapter(QuestionLeasePort):
    """Thread-safe in-memory double for answer lease storage."""

    def __init__(self, *, clock: Any = None) -> None:
        """Initialize the in-memory lease store with an optional clock."""
        self._lock = threading.Lock()
        self._leases: dict[tuple[str, str, str], LeaseRecord] = {}
        self._clock = clock

    def _now(self) -> datetime:
        """Return the current time from clock or system UTC."""
        if self._clock is not None and hasattr(self._clock, "now"):
            val = self._clock.now()
            if isinstance(val, datetime):
                return val
        return datetime.now(tz=UTC)

    def acquire(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Attempt to acquire a new lease or reclaim an expired in_progress lease."""
        key = (team_id, channel_id, message_ts)
        now = self._now()
        expires_at = now + timedelta(seconds=ttl_seconds)

        with self._lock:
            existing = self._leases.get(key)
            if existing is None:
                self._leases[key] = LeaseRecord(
                    team_id=team_id,
                    channel_id=channel_id,
                    message_ts=message_ts,
                    state=LeaseState.IN_PROGRESS,
                    holder=holder,
                    expires_at=expires_at,
                    created_at=now,
                )
                return True

            if existing.state == LeaseState.IN_PROGRESS and existing.expires_at <= now:
                # Reclaim expired lease
                self._leases[key] = LeaseRecord(
                    team_id=team_id,
                    channel_id=channel_id,
                    message_ts=message_ts,
                    state=LeaseState.IN_PROGRESS,
                    holder=holder,
                    expires_at=expires_at,
                    created_at=existing.created_at,
                )
                return True

            return False

    def heartbeat(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Extend the expiry time of an active lease held by holder."""
        key = (team_id, channel_id, message_ts)
        now = self._now()
        expires_at = now + timedelta(seconds=ttl_seconds)

        with self._lock:
            existing = self._leases.get(key)
            if existing is not None and existing.state == LeaseState.IN_PROGRESS and existing.holder == holder:
                self._leases[key] = LeaseRecord(
                    team_id=team_id,
                    channel_id=channel_id,
                    message_ts=message_ts,
                    state=LeaseState.IN_PROGRESS,
                    holder=holder,
                    expires_at=expires_at,
                    created_at=existing.created_at,
                )
                return True
            return False

    def complete(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
    ) -> bool:
        """Mark an in_progress lease as permanently completed."""
        key = (team_id, channel_id, message_ts)
        now = self._now()

        with self._lock:
            existing = self._leases.get(key)
            if existing is not None and existing.state == LeaseState.IN_PROGRESS and existing.holder == holder:
                self._leases[key] = LeaseRecord(
                    team_id=team_id,
                    channel_id=channel_id,
                    message_ts=message_ts,
                    state=LeaseState.COMPLETED,
                    holder=holder,
                    expires_at=existing.expires_at,
                    completed_at=now,
                    created_at=existing.created_at,
                )
                return True
            return False

    def get(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> LeaseRecord | None:
        """Get the current lease record if one exists."""
        with self._lock:
            return self._leases.get((team_id, channel_id, message_ts))

    def release(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> bool:
        """Release or delete a lease record."""
        key = (team_id, channel_id, message_ts)
        with self._lock:
            if key in self._leases:
                del self._leases[key]
                return True
            return False

    def prune_completed(
        self,
        *,
        cutoff: datetime,
        batch_size: int = 1000,
    ) -> int:
        """Delete completed leases with completed_at < cutoff in batches up to batch_size."""
        pruned = 0
        with self._lock:
            keys_to_delete: list[tuple[str, str, str]] = []
            for key, record in self._leases.items():
                if (
                    record.state == LeaseState.COMPLETED
                    and record.completed_at is not None
                    and record.completed_at < cutoff
                ):
                    keys_to_delete.append(key)
                    if len(keys_to_delete) >= batch_size:
                        break

            for key in keys_to_delete:
                del self._leases[key]
                pruned += 1

        return pruned
