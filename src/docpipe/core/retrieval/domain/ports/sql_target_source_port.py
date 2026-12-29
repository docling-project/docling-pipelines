# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for finding the table of a document set."""

from abc import ABC, abstractmethod

from docpipe.core.retrieval.domain.models.query import NoteCode
from docpipe.core.retrieval.domain.models.sql import SqlTableTarget


class SqlTargetSourcePort(ABC):
    """Knows which document sets have a table that may be queried."""

    @abstractmethod
    def target_for(self, *, document_set_id: str) -> SqlTableTarget | NoteCode:
        """Return the table, or the reason there is none to query. This call blocks."""
