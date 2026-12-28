# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for finding the table of a document set."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.assets.common.domain.models.attachment_ref import AttachmentRef
from docpipe.core.retrieval.adapters.sql import attachment_target_source
from docpipe.core.retrieval.adapters.sql.attachment_target_source import AttachmentTargetSource
from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.sql import SqlTableTarget


def _target(
    attachment: AttachmentRef | None, *, database_path: str, set_names: tuple[str, ...] = ("Invoices",)
) -> SqlTableTarget | NoteCode:
    document_sets = MagicMock()
    document_sets.list_document_sets.return_value = [SimpleNamespace(name=name) for name in set_names]
    document_sets.get_attachment_ref.return_value = attachment
    # "name" is a parameter of MagicMock itself.
    document_sets.get_document_set.return_value.name = "Invoices 2024"
    source = AttachmentTargetSource(document_sets=document_sets, database_path=database_path)
    return source.target_for(document_set_id="set")


def _attachment(*, backend_type: str = "duckdb", **details: Any) -> AttachmentRef:
    return AttachmentRef(backend_type=backend_type, name="invoices", details=details)


def test_table_in_the_configured_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator records an absolute path, while the configured one is usually relative."""
    monkeypatch.chdir(tmp_path)
    attachment = _attachment(database_path=str(tmp_path / "sets.duckdb"), table_name="invoices")

    assert _target(attachment, database_path="./sets.duckdb") == SqlTableTarget(
        document_set_id="set", document_set_name="Invoices 2024", table_name="invoices"
    )


def test_other_backend() -> None:
    assert _target(_attachment(backend_type="filesystem"), database_path="sets.duckdb") == "sql_unsupported_backend"


@pytest.mark.parametrize(
    "details",
    [
        {"database_path": "/etc/other.duckdb", "table_name": "invoices"},
        {"database_path": "sets.duckdb/../other.duckdb", "table_name": "invoices"},
        {"table_name": "invoices"},
        {"database_path": None, "table_name": "invoices"},
        {"database_path": "sets.duckdb"},
        {"database_path": "sets.duckdb", "table_name": ""},
        {"database_path": "sets.duckdb", "table_name": 'invoices"; DROP TABLE x'},
        {"database_path": "sets.duckdb", "table_name": "main.invoices"},
        {"database_path": "sets.duckdb", "table_name": "invoices\n"},
        {"database_path": "sets.duckdb", "table_name": "請求書"},
    ],
    ids=[
        "forged-path",
        "forged-relative-path",
        "no-path",
        "null-path",
        "no-table",
        "empty-table",
        "quoted-table",
        "qualified-table",
        "line-break",
        "not-ascii",
    ],
)
def test_altered_attachment_is_refused(details: dict[str, Any]) -> None:
    assert _target(_attachment(**details), database_path="sets.duckdb") is NoteCode.SQL_TARGET_INVALID


def test_symlink_to_another_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "other.duckdb").touch()
    (tmp_path / "link.duckdb").symlink_to(tmp_path / "other.duckdb")
    attachment = _attachment(database_path=str(tmp_path / "link.duckdb"), table_name="invoices")

    assert _target(attachment, database_path=str(tmp_path / "sets.duckdb")) is NoteCode.SQL_TARGET_INVALID


def test_table_must_belong_to_the_set_alone(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Its rows do not say which set they belong to."""
    monkeypatch.setattr(attachment_target_source, "sanitize_table_name", lambda name: "invoices")
    attachment = _attachment(database_path="sets.duckdb", table_name="invoices")

    target = _target(attachment, database_path="sets.duckdb", set_names=("first", "second"))

    assert target is NoteCode.SQL_TARGET_INVALID
    assert "has no table of its own" in caplog.text


def test_document_set_without_data() -> None:
    assert _target(None, database_path="sets.duckdb") is NoteCode.SQL_TARGET_INVALID


def test_in_memory_database_is_refused() -> None:
    """Its only connection is shared, so locking it down would break every other user."""
    attachment = _attachment(database_path=":memory:", table_name="invoices")

    assert _target(attachment, database_path=":memory:") is NoteCode.SQL_TARGET_INVALID
