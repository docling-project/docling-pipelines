# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Finds the table of a document set through its storage attachment."""

import re
from pathlib import Path
from typing import Any

from docpipe.core.assets.document_sets.adapters.duckdb.duckdb_utils import sanitize_table_name
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.sql import SqlTableTarget
from docpipe.core.retrieval.domain.ports.sql_target_source_port import SqlTargetSourcePort
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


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
        is_identifier = isinstance(table_name, str) and re.fullmatch(r"\w+", table_name, re.ASCII)
        if not is_identifier or not self._is_configured_file(
            path=attachment.details.get(OperatorConstants.DocumentSet.DATABASE_PATH)
        ):
            return NoteCode.SQL_TARGET_INVALID
        if self._is_shared(table_name=table_name):
            logger.warning("Document set %s has no table of its own, so it is not queried", document_set_id)
            return NoteCode.SQL_TARGET_INVALID
        document_set = self._document_sets.get_document_set(document_set_id=document_set_id)
        return SqlTableTarget(
            document_set_id=document_set_id, document_set_name=document_set.name, table_name=table_name
        )

    def _is_shared(self, *, table_name: str) -> bool:
        """Tell whether the table is not used by one document set alone, because its rows do not name their set."""
        names = [document_set.name for document_set in self._document_sets.list_document_sets()]
        return sum(sanitize_table_name(name) == table_name for name in names) > 1

    def _is_configured_file(self, *, path: Any) -> bool:
        """Compare resolved paths, because the operator records an absolute one."""
        # All users of an in-memory database share one connection, which must not be locked down.
        if not isinstance(path, str) or path == ":memory:":
            return False
        return Path(path).resolve() == Path(self._database_path).resolve()
