# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for the ``sensitive`` floor when operator attributes hold non-mapping entries."""

from docpipe.core.operators.secret_fields import effective_secret_fields


def test_non_mapping_attribute_entries_are_skipped_by_the_sensitive_floor() -> None:
    """Attribute entries that are not mappings add no path; sensitive mappings beside them still do."""
    metadata = {
        "attributes": {
            "description": "free text instead of an attribute spec",
            "limits": [1, 2],
            "password": {"sensitive": True},
            "nested": {"properties": {"note": None, "api_key": {"sensitive": True}}},
        },
    }

    assert effective_secret_fields(metadata=metadata) == ["nested.api_key", "password"]
