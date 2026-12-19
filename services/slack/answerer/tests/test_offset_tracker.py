# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the PartitionOffsetTracker contiguous offset calculations."""

from slack_answerer.application.offset_tracker import PartitionOffsetTracker


def test_contiguous_offset_commits_in_order() -> None:
    tracker = PartitionOffsetTracker()

    # Register offsets 10, 11, 12 on ("topic", 0)
    tracker.register(topic="topic", partition=0, offset=10)
    tracker.register(topic="topic", partition=0, offset=11)
    tracker.register(topic="topic", partition=0, offset=12)

    # 10 finishes -> committable is 10
    committable = tracker.mark_complete(topic="topic", partition=0, offset=10)
    assert committable == 10

    # 12 finishes out of order -> committable is None (still blocked by 11)
    committable = tracker.mark_complete(topic="topic", partition=0, offset=12)
    assert committable is None

    # 11 finishes -> committable advances to 12
    committable = tracker.mark_complete(topic="topic", partition=0, offset=11)
    assert committable == 12


def test_on_revoke_flushes_contiguous_completed_offsets() -> None:
    tracker = PartitionOffsetTracker()

    tracker.register(topic="topic", partition=0, offset=5)
    tracker.register(topic="topic", partition=0, offset=6)
    tracker.register(topic="topic", partition=1, offset=100)

    tracker.mark_complete(topic="topic", partition=0, offset=5)
    tracker.mark_complete(topic="topic", partition=1, offset=100)

    flushed = tracker.on_revoke(partitions=[("topic", 0), ("topic", 1)])
    assert flushed[("topic", 0)] == 5
    assert flushed[("topic", 1)] == 100


def test_on_lost_discards_state_without_committing() -> None:
    tracker = PartitionOffsetTracker()

    tracker.register(topic="topic", partition=0, offset=5)
    tracker.mark_complete(topic="topic", partition=0, offset=5)

    tracker.on_lost(partitions=[("topic", 0)])
    assert tracker.get_committable_offset(topic="topic", partition=0) is None
