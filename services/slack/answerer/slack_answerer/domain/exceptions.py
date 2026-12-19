# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Domain exceptions for the Slack answerer service."""


class AnswererError(Exception):
    """Base exception for all answerer errors."""


class MalformedChannelIdError(AnswererError):
    """Raised when a question event carries a channel_id that does not match ^[CG][A-Z0-9]+$."""


class IneligibleChannelTypeError(AnswererError):
    """Raised when a question event has a channel_type that cannot be answered via retrieval (im, mpim)."""


class EmbeddingConfigurationError(AnswererError):
    """Raised when the mapped flow embeddings node is missing or unsupported (binary, sparse-only)."""


class FlowLookupError(AnswererError):
    """Raised when the flow mapped to routing key slack.ingest cannot be found."""


class LeaseAcquisitionError(AnswererError):
    """Raised when a database error occurs while acquiring or updating an answer lease."""


class DLQPublishError(AnswererError):
    """Raised when publishing a dead-letter record to slack.questions.dlq fails."""
