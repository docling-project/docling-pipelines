# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for what a query sees of the table of a document set."""

from docpipe.core.retrieval.domain.document_table import visible_columns
from docpipe.core.retrieval.domain.models.sql import SqlColumn


def _names(*stored: str) -> dict[str, str]:
    columns = visible_columns(stored=[SqlColumn(name=name, type="VARCHAR") for name in stored])
    return {name: column.name for name, column in columns.items()}


def test_internal_columns_are_hidden_and_the_file_name_is_called_so() -> None:
    assert _names("id", "name", "Path", "source_id", "metadata", "doc_id_hash", "entities", "entity_total") == {
        "id": "id",
        "name": "document_name",
        "entity_total": "entity_total",
    }


def test_json_of_the_fields_stays_when_they_have_no_columns() -> None:
    assert _names("id", "entities") == {"id": "id", "entities": "entities"}


def test_name_is_kept_when_the_new_one_is_taken() -> None:
    assert _names("name", "document_name") == {"name": "name", "document_name": "document_name"}


def test_only_columns_of_the_file_are_described() -> None:
    columns = visible_columns(stored=[SqlColumn(name=name, type="VARCHAR") for name in ("name", "entity_total")])

    assert columns["name"].description is not None
    assert columns["entity_total"].description is None
