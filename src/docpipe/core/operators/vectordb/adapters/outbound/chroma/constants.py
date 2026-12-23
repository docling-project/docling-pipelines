# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Limits, reserved names and defaults for the Chroma vector store adapter."""

from typing import Final

# Record layout
FILE_KEY_FIELD: Final[str] = "docpipe_file_key"
CHROMA_DOCUMENT_KEY: Final[str] = "chroma:document"
RESERVED_METADATA_KEYS: Final[frozenset[str]] = frozenset({FILE_KEY_FIELD, CHROMA_DOCUMENT_KEY})
RESERVED_METADATA_PREFIXES: Final[tuple[str, ...]] = ("#", "$")
DEFAULT_NAME_COLUMN: Final[str] = "document_name"

# Writes
DEFAULT_BATCH_SIZE: Final[int] = 500  # parallel writers with smaller batches slow a server down
MAX_BATCH_SIZE: Final[int] = 1000
# The server accepts 40 MB by default; a smaller request limits the cost of a retry.
MAX_REQUEST_BYTES: Final[int] = 8 * 1024 * 1024
MAX_ATTEMPTS: Final[int] = 3
RETRY_BASE_DELAY_SECONDS: Final[float] = 0.5
# This many rejected records in a row, with none accepted, means the problem is not in the records.
CONSECUTIVE_REJECTION_LIMIT: Final[int] = 100

# Reads
FILE_KEYS_PER_LOOKUP: Final[int] = 100
SERVER_PAGE_SIZE: Final[int] = 1000

# Connections
DEFAULT_TIMEOUT_SECONDS: Final[int] = 60
MAX_TIMEOUT_SECONDS: Final[int] = 300
IDLE_CLOSE_SECONDS: Final[float] = 60.0
DEFAULT_MAX_CONNECTIONS: Final[int] = 10
MAX_CONNECTIONS_LIMIT: Final[int] = 100

# Chroma Cloud: address, and default quotas that customers can have raised
CLOUD_HOST: Final[str] = "api.trychroma.com"
CLOUD_PORT: Final[int] = 443
CLOUD_MAX_RECORDS_PER_REQUEST: Final[int] = 300
CLOUD_MAX_COLLECTION_NAME_LENGTH: Final[int] = 128
CLOUD_MAX_METADATA_KEY_BYTES: Final[int] = 36
CLOUD_MAX_MAPPED_COLUMNS: Final[int] = 31  # 32 keys per record, one of which is docpipe_file_key

# Longest server text that is copied into an error message
MAX_REASON_LENGTH: Final[int] = 500
