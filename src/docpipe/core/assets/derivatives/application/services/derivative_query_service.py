# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""``DerivativeResolverPort`` implementation that resolves data cards on every read."""

from dataclasses import replace

from docpipe.core.assets.derivatives.application.services.derivative_resolution import DerivativeResolution
from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class DerivativeQueryService(DerivativeResolverPort):
    """Resolves derivatives from the data card at read time."""

    def __init__(self, *, source: DataCardSourcePort) -> None:
        self._source = source

    def get_for_document_set(self, *, document_set_id: str) -> DocumentSetDerivative:
        """Resolve one document set and attach its ID, name and ``updated_at``."""
        # Timestamp first: if the card changes in between, a consumer caching by updated_at just misses once.
        # The other way round it would keep the old card under the new timestamp.
        updated_at = self._source.get_updated_at(document_set_id=document_set_id)
        card = self._source.get_card(document_set_id=document_set_id)
        derivative = DerivativeResolution.resolve(card=card)
        name = self._source.get_name(document_set_id=document_set_id)
        return replace(derivative, document_set_id=document_set_id, name=name, updated_at=updated_at)

    def list_for_library(self, *, library_id: str) -> list[DocumentSetDerivative]:
        """Resolve every existing document set of a library, in library order."""
        derivatives = []
        for document_set_id in self._source.list_document_set_ids(library_id=library_id):
            try:
                derivatives.append(self.get_for_document_set(document_set_id=document_set_id))
            except DocpipeException as error:
                # Deleting a document set leaves its ID in the libraries that list it.
                if error.error_code != ErrorCode.DOCUMENT_SET_NOT_FOUND:
                    raise
                logger.warning("Skipping deleted document set %s in library %s", document_set_id, library_id)
        return derivatives
