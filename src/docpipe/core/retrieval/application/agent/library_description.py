# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Describes the document sets of a library to the model."""

import json
from collections.abc import Mapping, Sequence
from typing import Any

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.retrieval.domain.models.sql import SqlTable

# How many columns of a table and how many characters of each text are shown. The first pair that fits is used.
_SIZES = ((200, 2000), (100, 2000), (50, 2000), (25, 1000), (25, 300), (10, 100), (0, 50))


def describe_library(
    *,
    document_sets: Sequence[DocumentSetDerivative],
    searchable: Sequence[bool],
    tables: Mapping[str, SqlTable],
    max_characters: int,
) -> list[dict[str, Any]]:
    """Describe the sets in their order, numbered from 1, with fewer details when the library is large.

    ``searchable`` tells for each set whether its text can be searched, and ``tables`` maps set IDs to tables.
    """
    description: list[dict[str, Any]] = []
    for max_columns, max_text in _SIZES:
        description = [
            _describe_set(
                number=number,
                document_set=document_set,
                is_searchable=is_searchable,
                table=tables.get(document_set.document_set_id or ""),
                max_columns=max_columns,
                max_text=max_text,
            )
            for number, (document_set, is_searchable) in enumerate(zip(document_sets, searchable, strict=True), start=1)
        ]
        if len(json.dumps(description, ensure_ascii=False)) <= max_characters:
            break
    return description


def _describe_set(
    *,
    number: int,
    document_set: DocumentSetDerivative,
    is_searchable: bool,
    table: SqlTable | None,
    max_columns: int,
    max_text: int,
) -> dict[str, Any]:
    """Describe one document set. It names no store, connection or model."""
    described: dict[str, Any] = {
        "document_set": number,
        "name": document_set.name,
        "purpose": (document_set.purpose or "")[:max_text],
        "summary": (document_set.summary or "")[:max_text],
        "text": "can be searched" if is_searchable else "cannot be searched",
    }
    if table is None:
        described["table"] = "none, so its documents cannot be counted or listed"
        return {key: value for key, value in described.items() if value}

    described["table"] = {
        "name": table.target.table_name,
        "columns": [
            {"name": column.name, "type": column.type}
            | ({"description": column.description[:max_text]} if column.description else {})
            for column in table.columns[:max_columns]
        ],
    }
    if len(table.columns) > max_columns:
        described["table"]["columns_left_out"] = len(table.columns) - max_columns
    return {key: value for key, value in described.items() if value}
