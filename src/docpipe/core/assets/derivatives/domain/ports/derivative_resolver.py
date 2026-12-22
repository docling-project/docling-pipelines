# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port interface for resolving document set derivatives."""

from abc import ABC, abstractmethod

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative


class DerivativeResolverPort(ABC):
    """Read-only port for resolved document set derivatives."""

    @abstractmethod
    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Return resolved derivatives for one document set.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_SET_NOT_FOUND`` when the ID does not exist.
        """

    @abstractmethod
    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """Return resolved derivatives for a library's sets, in ``document_set_ids`` order.

        Sets that no longer exist are left out.

        Raises:
            DocpipeException: 404 with ``DOCUMENT_LIBRARY_NOT_FOUND`` when the library does not exist.
        """
