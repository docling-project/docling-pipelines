# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Regression tests for FuturedList index diagnostics."""

import pytest

from docpipe.core.orchestration.futured_list import FuturedList


@pytest.mark.parametrize(("size", "index"), [(0, 0), (2, -1), (2, 2), (3, 5)])
def test_get_future_reports_index_and_size(size: int, index: int) -> None:
    """Report the requested index and actual size for either bound."""
    futures = FuturedList.from_size(size=size)

    with pytest.raises(IndexError) as exc:
        futures.get_future(index=index)

    assert str(exc.value) == f"Index out of range, given index={index} the list size is {size}"


@pytest.mark.parametrize(("size", "index"), [(0, 0), (2, -1), (2, 2), (3, 5)])
def test_set_entry_reports_index_and_size(size: int, index: int) -> None:
    """Report the same bounds information when writing an entry."""
    futures = FuturedList.from_size(size=size)

    with pytest.raises(IndexError) as exc:
        futures.set_entry(index=index, future=None, count=0)

    assert str(exc.value) == f"Index out of range, given index={index} the list size is {size}"


def test_get_future_returns_none_for_unset_entry() -> None:
    """An in-bounds slot is empty until a future is assigned."""
    futures = FuturedList.from_size(size=2)

    assert futures.get_future(index=1) is None
