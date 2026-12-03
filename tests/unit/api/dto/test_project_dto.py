# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for tag handling in ProjectPatchRequest."""

import pytest

from docpipe.api.dto.project_dto import ProjectPatchRequest


class TestProjectPatchRequestTags:
    """PATCH keeps the difference between "leave tags alone" and "set these tags"."""

    def test_duplicate_tags_are_removed_in_order(self):
        """Repeated tags are dropped while the first occurrence keeps its position."""
        assert ProjectPatchRequest(tags=["invoices", "finance", "invoices"]).tags == ["invoices", "finance"]

    @pytest.mark.parametrize(
        ("tags", "expected"),
        [
            pytest.param(None, None, id="explicit_null_keeps_tags"),
            pytest.param([], [], id="empty_list_clears_tags"),
        ],
    )
    def test_null_and_empty_tags_are_kept_distinct(self, tags, expected):
        """An explicit null stays None and an empty list stays an empty list."""
        assert ProjectPatchRequest(tags=tags).tags == expected

    def test_omitted_tags_default_to_none(self):
        """Without a tags field the request does not touch the tags."""
        assert ProjectPatchRequest().tags is None
