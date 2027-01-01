# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Errors raised by retrieval."""

from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


class RetrievalException(DocpipeException):
    """Base class for retrieval errors."""


class RetrievalDisabledException(RetrievalException):
    """Retrieval is switched off, or its configuration is invalid."""

    def __init__(self) -> None:
        super().__init__("Retrieval is disabled", status_code=503, error_code=ErrorCode.RETRIEVAL_DISABLED)


class QueueFullException(RetrievalException):
    """Too many asynchronous searches are pending."""

    def __init__(self) -> None:
        super().__init__(
            "Too many pending searches, try again later", status_code=503, error_code=ErrorCode.RETRIEVAL_QUEUE_FULL
        )
