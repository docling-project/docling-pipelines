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
