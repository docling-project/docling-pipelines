# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port interface for resolving document set derivatives."""

from abc import ABC, abstractmethod

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative


class DerivativeResolverPort(ABC):
    """Tells in-process consumers where a document set's searchable data lives."""

    @abstractmethod
    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Return the derivatives of one document set.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """Return the derivatives of a library's document sets, in library order.

        Document sets that were deleted are left out.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_LIBRARY_NOT_FOUND`` when the library does not exist.
        """
