# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for FuturedList, the per-node future slots of the Prefect engine."""

import re

import pytest

from docpipe.core.orchestration.futured_list import FuturedList

FUTURE = object()


class TestFuturedList:
    """A slot hands out its future as many times as its count, then is empty."""

    def test_from_size_creates_empty_slots(self):
        """Every slot of a list created with from_size has no future."""
        futures = FuturedList.from_size(3)

        assert len(futures) == 3
        assert [futures.get_future(index) for index in range(3)] == [None, None, None]

    def test_future_is_returned_count_times_then_slot_is_empty(self):
        """A future stored with count 2 is returned by the first two reads and None afterwards."""
        futures = FuturedList.from_size(2)
        futures.set_entry(1, FUTURE, 2)

        reads = [futures.get_future(1) for _ in range(3)]

        assert reads == [FUTURE, FUTURE, None]
        assert futures.get_future(0) is None

    def test_future_with_zero_count_is_never_returned(self):
        """A future stored with count 0 is not handed out."""
        futures = FuturedList([(FUTURE, 0)])

        assert futures.get_future(0) is None

    def test_set_entry_replaces_the_slot(self):
        """set_entry on an exhausted slot makes the new future available again."""
        futures = FuturedList([(FUTURE, 1)])
        assert futures.get_future(0) is FUTURE
        replacement = object()

        futures.set_entry(0, replacement, 1)

        assert futures.get_future(0) is replacement

    def test_repr_lists_every_slot(self):
        """The repr names the list and shows the value and count of each slot."""
        futures = FuturedList([(None, 0), ("f", 2)])

        assert repr(futures) == (
            "FuturedList([CountedTaskFuture(value=None, count=0), CountedTaskFuture(value=f, count=2)])"
        )

    @pytest.mark.parametrize("index", [-1, 2])
    def test_get_future_out_of_range_raises(self, index):
        """Reading below 0 or at len(list) raises IndexError instead of wrapping around."""
        futures = FuturedList.from_size(2)

        with pytest.raises(IndexError, match=re.escape("Index out of range")):
            futures.get_future(index)

    @pytest.mark.parametrize("index", [-1, 2])
    def test_set_entry_out_of_range_raises(self, index):
        """Writing below 0 or at len(list) raises IndexError; the list never grows."""
        futures = FuturedList.from_size(2)

        with pytest.raises(IndexError, match=re.escape("Index out of range")):
            futures.set_entry(index, FUTURE, 1)

        assert len(futures) == 2

    @pytest.mark.xfail(strict=True, reason="#804: get_future IndexError message is not an f-string")
    def test_get_future_out_of_range_message_names_index_and_size(self):
        """The IndexError of get_future names the requested index and the list size."""
        futures = FuturedList.from_size(2)

        with pytest.raises(IndexError, match=re.escape("given index=5 the list size is 2")):
            futures.get_future(5)
