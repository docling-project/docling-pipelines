# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL question lease adapter for durable at-most-once answering."""

import logging
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.engine import Engine

from slack_answerer.domain.exceptions import LeaseAcquisitionError
from slack_answerer.domain.models import LeaseRecord, LeaseState
from slack_answerer.domain.ports import QuestionLeasePort
from slack_common.error_sanitizer import ErrorSanitizer

logger = logging.getLogger(__name__)


class PostgresQuestionLeaseAdapter(QuestionLeasePort):
    """PostgreSQL implementation of QuestionLeasePort using database timestamps."""

    def __init__(self, *, engine: Engine) -> None:
        """Initialize the lease adapter with a SQLAlchemy Engine instance."""
        self._engine = engine

    def acquire(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Attempt to acquire a new ``in_progress`` lease or reclaim an expired ``in_progress`` lease.

        Args:
            team_id: Slack workspace ID.
            channel_id: Slack channel ID.
            message_ts: Question message timestamp.
            holder: Unique identifier of this answerer replica.
            ttl_seconds: Lease expiration duration in seconds.

        Returns:
            ``True`` if this holder now owns the lease; ``False`` if held or already completed.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.begin() as conn:
                # 1. Try to insert new lease
                insert_stmt = text(
                    """
                    INSERT INTO slack_answer_lease (
                        team_id, channel_id, message_ts, state, holder, expires_at, created_at
                    )
                    VALUES (
                        :team_id, :channel_id, :message_ts, 'in_progress', :holder,
                        NOW() + (:ttl || ' seconds')::INTERVAL, NOW()
                    )
                    ON CONFLICT (team_id, channel_id, message_ts) DO NOTHING
                    RETURNING state;
                    """
                )
                res = conn.execute(
                    insert_stmt,
                    {
                        "team_id": team_id,
                        "channel_id": channel_id,
                        "message_ts": message_ts,
                        "holder": holder,
                        "ttl": str(ttl_seconds),
                    },
                ).fetchall()

                if res:
                    return True

                # 2. Try CAS reclaim if lease is in_progress and expired
                update_stmt = text(
                    """
                    UPDATE slack_answer_lease
                    SET holder = :holder,
                        expires_at = NOW() + (:ttl || ' seconds')::INTERVAL
                    WHERE team_id = :team_id
                      AND channel_id = :channel_id
                      AND message_ts = :message_ts
                      AND state = 'in_progress'
                      AND expires_at <= NOW()
                    RETURNING state;
                    """
                )
                reclaim_res = conn.execute(
                    update_stmt,
                    {
                        "team_id": team_id,
                        "channel_id": channel_id,
                        "message_ts": message_ts,
                        "holder": holder,
                        "ttl": str(ttl_seconds),
                    },
                ).fetchall()

                return bool(reclaim_res)

        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error acquiring lease for %s:%s:%s: %s", team_id, channel_id, message_ts, sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def heartbeat(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
        ttl_seconds: float,
    ) -> bool:
        """Extend the expiry time of an active ``in_progress`` lease held by ``holder``.

        Args:
            team_id: Slack workspace ID.
            channel_id: Slack channel ID.
            message_ts: Question message timestamp.
            holder: Current lease holder ID (must match the stored holder).
            ttl_seconds: New expiration duration in seconds from now.

        Returns:
            ``True`` if the lease was extended, ``False`` otherwise.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.begin() as conn:
                stmt = text(
                    """
                    UPDATE slack_answer_lease
                    SET expires_at = NOW() + (:ttl || ' seconds')::INTERVAL
                    WHERE team_id = :team_id
                      AND channel_id = :channel_id
                      AND message_ts = :message_ts
                      AND holder = :holder
                      AND state = 'in_progress'
                    RETURNING state;
                    """
                )
                res = conn.execute(
                    stmt,
                    {
                        "team_id": team_id,
                        "channel_id": channel_id,
                        "message_ts": message_ts,
                        "holder": holder,
                        "ttl": str(ttl_seconds),
                    },
                ).fetchall()
                return bool(res)
        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error extending lease for %s:%s:%s: %s", team_id, channel_id, message_ts, sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def complete(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
        holder: str,
    ) -> bool:
        """Mark an ``in_progress`` lease as permanently completed.

        Args:
            team_id: Slack workspace ID.
            channel_id: Slack channel ID.
            message_ts: Question message timestamp.
            holder: Current lease holder ID (must match the stored holder).

        Returns:
            ``True`` if the lease transitioned to ``completed``, ``False`` otherwise.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.begin() as conn:
                stmt = text(
                    """
                    UPDATE slack_answer_lease
                    SET state = 'completed',
                        completed_at = NOW()
                    WHERE team_id = :team_id
                      AND channel_id = :channel_id
                      AND message_ts = :message_ts
                      AND holder = :holder
                      AND state = 'in_progress'
                    RETURNING state;
                    """
                )
                res = conn.execute(
                    stmt,
                    {
                        "team_id": team_id,
                        "channel_id": channel_id,
                        "message_ts": message_ts,
                        "holder": holder,
                    },
                ).fetchall()
                return bool(res)
        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error completing lease for %s:%s:%s: %s", team_id, channel_id, message_ts, sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def get(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> LeaseRecord | None:
        """Retrieve the current lease record if one exists.

        Args:
            team_id: Slack workspace ID.
            channel_id: Slack channel ID.
            message_ts: Question message timestamp.

        Returns:
            The stored :class:`LeaseRecord`, or ``None`` if absent.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.connect() as conn:
                stmt = text(
                    """
                    SELECT team_id, channel_id, message_ts, state, holder, expires_at, completed_at, created_at
                    FROM slack_answer_lease
                    WHERE team_id = :team_id AND channel_id = :channel_id AND message_ts = :message_ts;
                    """
                )
                row = (
                    conn.execute(
                        stmt,
                        {"team_id": team_id, "channel_id": channel_id, "message_ts": message_ts},
                    )
                    .mappings()
                    .first()
                )

                if row is None:
                    return None

                return LeaseRecord(
                    team_id=str(row["team_id"]),
                    channel_id=str(row["channel_id"]),
                    message_ts=str(row["message_ts"]),
                    state=LeaseState(str(row["state"])),
                    holder=str(row["holder"]),
                    expires_at=row["expires_at"],
                    completed_at=row["completed_at"],
                    created_at=row["created_at"],
                )
        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error reading lease for %s:%s:%s: %s", team_id, channel_id, message_ts, sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def release(
        self,
        *,
        team_id: str,
        channel_id: str,
        message_ts: str,
    ) -> bool:
        """Release or delete a lease record.

        Args:
            team_id: Slack workspace ID.
            channel_id: Slack channel ID.
            message_ts: Question message timestamp.

        Returns:
            ``True`` if a lease row was deleted, ``False`` otherwise.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.begin() as conn:
                stmt = text(
                    """
                    DELETE FROM slack_answer_lease
                    WHERE team_id = :team_id AND channel_id = :channel_id AND message_ts = :message_ts
                    RETURNING state;
                    """
                )
                res = conn.execute(
                    stmt,
                    {"team_id": team_id, "channel_id": channel_id, "message_ts": message_ts},
                ).fetchall()
                return bool(res)
        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error releasing lease for %s:%s:%s: %s", team_id, channel_id, message_ts, sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def prune_completed(
        self,
        *,
        cutoff: datetime,
        batch_size: int = 1000,
    ) -> int:
        """Delete completed leases with ``completed_at < cutoff`` in bounded batches.

        Args:
            cutoff: Exclusive upper timestamp bound for ``completed_at``.
            batch_size: Maximum rows to delete in this batch.

        Returns:
            Number of rows deleted.

        Raises:
            LeaseAcquisitionError: When the database query fails.
        """
        try:
            with self._engine.begin() as conn:
                stmt = text(
                    """
                    DELETE FROM slack_answer_lease
                    WHERE (team_id, channel_id, message_ts) IN (
                        SELECT team_id, channel_id, message_ts
                        FROM slack_answer_lease
                        WHERE state = 'completed' AND completed_at < :cutoff
                        ORDER BY completed_at ASC
                        LIMIT :batch_size
                    );
                    """
                )
                res = conn.execute(stmt, {"cutoff": cutoff, "batch_size": batch_size})
                return int(res.rowcount or 0)
        except Exception as exc:
            sanitized = ErrorSanitizer.sanitize_message(exc)
            logger.error("Database error pruning completed leases: %s", sanitized)
            raise LeaseAcquisitionError(sanitized) from exc

    def close(self) -> None:
        """Dispose the underlying SQLAlchemy engine and release pooled connections."""
        self._engine.dispose()
