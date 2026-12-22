# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Adapter implementing ``DataCardSourcePort`` over the existing asset services."""

from datetime import datetime

from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard


class DataCardSourceAdapter(DataCardSourcePort):
    """Reads data cards, timestamps, and library memberships from the asset services."""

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

    def get_card(self, *, document_set_id: str) -> DataCard | None:
        """Return the document set's data card via DataCardService."""
        return self._data_card_service.get_card(document_set_id=document_set_id)

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        """Return the document set's updated_at timestamp via DocumentSetService."""
        return self._document_set_service.get_document_set(document_set_id=document_set_id).updated_at

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        """Return document set IDs in library order via DocumentLibraryService."""
        return self._document_library_service.get_document_sets(library_id=library_id)
