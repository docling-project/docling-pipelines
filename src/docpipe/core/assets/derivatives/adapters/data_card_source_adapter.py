# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``DataCardSourcePort`` on top of the document set and library services."""

from datetime import datetime

from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard


class DataCardSourceAdapter(DataCardSourcePort):
    """Delegates each read to the service that owns the record."""

    def __init__(
        self,
        *,
        data_card_service: DataCardService,
        document_set_service: DocumentSetService,
        document_library_service: DocumentLibraryService,
    ) -> None:
        self._data_card_service = data_card_service
        self._document_set_service = document_set_service
        self._document_library_service = document_library_service

    def get_card(self, *, document_set_id: str) -> DataCard:
        """Return the stored card, or an empty one."""
        return self._data_card_service.get_card(document_set_id=document_set_id)

    def get_name(self, *, document_set_id: str) -> str:
        """Return the document set's name."""
        return self._document_set_service.get_document_set(document_set_id=document_set_id).name

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        """Return when the document set was last updated."""
        return self._document_set_service.get_document_set(document_set_id=document_set_id).updated_at

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        """Return the library's document set IDs in order."""
        return self._document_library_service.get_document_sets(library_id=library_id)
