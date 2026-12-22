# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port interface that decouples derivative resolution from document set storage."""

from abc import ABC, abstractmethod
from datetime import datetime

from docpipe.core.assets.document_sets.domain.models.data_card import DataCard


class DataCardSourcePort(ABC):
    """Minimal read port for the data cards and library memberships needed by resolution."""

    @abstractmethod
    def get_card(self, *, document_set_id: str) -> DataCard | None:
        """Return the document set's data card, or None when none has been written.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        """Return the document set's last-updated timestamp, or None when unset.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        """Return the library's document set IDs in ``document_set_ids`` order.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_LIBRARY_NOT_FOUND`` when the library does not exist.
        """
