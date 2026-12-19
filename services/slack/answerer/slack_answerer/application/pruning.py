# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Background pruner for expired completed question leases."""

import logging
from datetime import UTC, datetime, timedelta

from slack_answerer.domain.ports import QuestionLeasePort

logger = logging.getLogger(__name__)


class LeasePruner:
    """Deletes completed leases older than retention plus margin in bounded batches."""

    def __init__(
        self,
        *,
        lease_port: QuestionLeasePort,
        retention_days: float = 7.0,
        margin_days: float = 1.0,
        batch_size: int = 1000,
    ) -> None:
        """Initialize the pruner."""
        self._lease_port = lease_port
        self._retention_delta = timedelta(days=max(0.1, retention_days + margin_days))
        self._batch_size = max(1, batch_size)

    def prune_once(self, *, now: datetime | None = None) -> int:
        """Run one pruning cycle and return the total number of deleted rows."""
        current_time = now or datetime.now(tz=UTC)
        cutoff = current_time - self._retention_delta

        total_pruned = 0
        while True:
            pruned = self._lease_port.prune_completed(cutoff=cutoff, batch_size=self._batch_size)
            total_pruned += pruned
            if pruned < self._batch_size:
                break

        if total_pruned > 0:
            logger.info("Pruned %d completed leases older than %s", total_pruned, cutoff.isoformat())

        return total_pruned
