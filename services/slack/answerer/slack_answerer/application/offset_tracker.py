# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Per-partition offset tracker for contiguous commits under concurrent execution."""

import threading


class PartitionOffsetTracker:
    """Tracks out-of-order completed offsets per partition and calculates contiguous committable high-water marks.

    Guarantees that a partition never commits past an unfinished record when concurrent model calls complete out
    of order.
    """

    def __init__(self) -> None:
        """Initialize the thread-safe offset tracker."""
        self._lock = threading.Lock()
        # (topic, partition) -> {offset: is_completed}
        self._tracked: dict[tuple[str, int], dict[int, bool]] = {}
        # (topic, partition) -> last_committed_offset
        self._last_committed: dict[tuple[str, int], int] = {}

    def register(self, *, topic: str, partition: int, offset: int) -> None:
        """Register a newly consumed record as in-flight."""
        key = (topic, partition)
        with self._lock:
            partition_map = self._tracked.setdefault(key, {})
            partition_map[offset] = False

    def mark_complete(self, *, topic: str, partition: int, offset: int) -> int | None:
        """Mark offset as completed and return the new contiguous committable offset, if advanced."""
        key = (topic, partition)
        with self._lock:
            partition_map = self._tracked.get(key)
            if partition_map is None:
                partition_map = self._tracked.setdefault(key, {})
            partition_map[offset] = True
            return self._calculate_committable(key=key)

    def get_committable_offset(self, *, topic: str, partition: int) -> int | None:
        """Return the current contiguous committable offset for (topic, partition)."""
        key = (topic, partition)
        with self._lock:
            return self._calculate_committable(key=key)

    def on_revoke(self, *, partitions: list[tuple[str, int]]) -> dict[tuple[str, int], int]:
        """Calculate final committable offsets for revoked partitions and remove their tracking state."""
        committable: dict[tuple[str, int], int] = {}
        with self._lock:
            for key in partitions:
                offset = self._calculate_committable(key=key)
                if offset is None:
                    offset = self._last_committed.get(key)
                if offset is not None:
                    committable[key] = offset
                self._tracked.pop(key, None)
                self._last_committed.pop(key, None)
        return committable

    def on_lost(self, *, partitions: list[tuple[str, int]]) -> None:
        """Discard tracking state for lost partitions without committing."""
        with self._lock:
            for key in partitions:
                self._tracked.pop(key, None)
                self._last_committed.pop(key, None)

    def _calculate_committable(self, *, key: tuple[str, int]) -> int | None:
        """Compute the contiguous completed offset watermark and prune completed items below it."""
        partition_map = self._tracked.get(key)
        if not partition_map:
            return None

        sorted_offsets = sorted(partition_map.keys())
        last_committed = self._last_committed.get(key, -1)
        new_committable: int | None = None

        for off in sorted_offsets:
            if not partition_map[off]:
                # Found the first in-flight (unfinished) offset; cannot advance past it
                break
            new_committable = off

        if new_committable is not None and new_committable > last_committed:
            self._last_committed[key] = new_committable
            # Prune tracked entries <= new_committable
            to_prune = [off for off in partition_map if off <= new_committable]
            for off in to_prune:
                del partition_map[off]
            return new_committable

        return None
