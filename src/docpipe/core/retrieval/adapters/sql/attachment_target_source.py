# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Finds the table of a document set through its storage attachment."""

import re
from pathlib import Path
from typing import Any

from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.sql import SqlTableTarget
from docpipe.core.retrieval.domain.ports.sql_target_source_port import SqlTargetSourcePort


class AttachmentTargetSource(SqlTargetSourcePort):
    """Accepts only tables in the configured database file, so an altered attachment cannot open another one."""

    def __init__(self, *, document_sets: DocumentSetService, database_path: str) -> None:
        self._document_sets = document_sets
        self._database_path = database_path

    def target_for(self, *, document_set_id: str) -> SqlTableTarget | NoteCode:
        """Return the table, or the reason there is none to query. Whether the table exists is left to the engine."""
        attachment = self._document_sets.get_attachment_ref(document_set_id=document_set_id)
        if attachment is None:
            return NoteCode.SQL_TARGET_INVALID
        if attachment.backend_type != OperatorConstants.DocumentSet.ADAPTER_DUCKDB:
            return NoteCode.SQL_UNSUPPORTED_BACKEND

        table_name = attachment.details.get("table_name")
        is_identifier = isinstance(table_name, str) and re.fullmatch(r"\w+", table_name)
        if not is_identifier or not self._is_configured_file(
            path=attachment.details.get(OperatorConstants.DocumentSet.DATABASE_PATH)
        ):
            return NoteCode.SQL_TARGET_INVALID
        document_set = self._document_sets.get_document_set(document_set_id=document_set_id)
        return SqlTableTarget(
            document_set_id=document_set_id, document_set_name=document_set.name, table_name=table_name
        )

    def _is_configured_file(self, *, path: Any) -> bool:
        """Compare resolved paths, because the operator records an absolute one."""
        # All users of an in-memory database share one connection, which must not be locked down.
        if not isinstance(path, str) or path == ":memory:":
            return False
        return Path(path).resolve() == Path(self._database_path).resolve()
