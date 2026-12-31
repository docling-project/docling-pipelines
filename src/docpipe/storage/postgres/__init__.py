# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL storage implementations for tables and key-value records."""

from docpipe.storage.postgres.postgres_key_value_storage import PostgresKeyValueStorage
from docpipe.storage.postgres.postgres_table_storage import PostgresTableStorage

__all__ = [
    "PostgresKeyValueStorage",
    "PostgresTableStorage",
]
