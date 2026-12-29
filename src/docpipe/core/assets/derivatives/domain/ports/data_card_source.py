# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for what derivative resolution reads from document sets and libraries."""

from abc import ABC, abstractmethod
from datetime import datetime

from docpipe.core.assets.document_sets.domain.models.data_card import DataCard


class DataCardSourcePort(ABC):
    """Reads data cards, timestamps, and library memberships."""

    @abstractmethod
    def get_card(self, *, document_set_id: str) -> DataCard:
        """Return the document set's data card, or an empty card when none has been written.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def get_name(self, *, document_set_id: str) -> str:
        """Return the document set's name.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        """Return when the document set was last updated, or None when unset.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        """Return the library's document set IDs in ``document_set_ids`` order.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_LIBRARY_NOT_FOUND`` when the library does not exist.
        """
