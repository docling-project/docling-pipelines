# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL storage implementation for key-value records."""

from __future__ import annotations

import json
import re
from typing import Any, ClassVar

from sqlalchemy import text

from docpipe.exceptions.docpipe_exceptions import DocpipeException, PostgresConnectionException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.storage.exceptions import StorageConnectionError, StorageValidationError
from docpipe.storage.interfaces.key_value_storage_port import KeyValueStoragePort
from docpipe.storage.postgres.connection import get_shared_postgres_engine
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

DEFAULT_SCHEMA = "public"
_IDENTIFIER_RE = re.compile(r"^\w+$")
_MAX_IDENTIFIER_LENGTH = 63


class PostgresKeyValueStorage(KeyValueStoragePort):
    """PostgreSQL storage implementation for key-value records."""

    STORE_BACKEND = "postgres"
    _SCHEMA_LOCK_SQL: ClassVar[str] = "SELECT pg_advisory_xact_lock(hashtext(:schema))"

    def __init__(self, *, schema: str = DEFAULT_SCHEMA, postgres: dict[str, Any] | None = None) -> None:
        """Connect to PostgreSQL and create the schema if needed."""
        self._validate_identifier(identifier=schema, kind="schema name")
        self.schema = schema

        try:
            engine = get_shared_postgres_engine(postgres=postgres, owner=f"key-value storage in schema {schema}")
        except PostgresConnectionException as exc:
            raise StorageConnectionError(message=f"Failed to connect to PostgreSQL storage: {exc}") from exc

        if engine is None:
            raise StorageConnectionError(message="PostgreSQL connection is not configured. Set the password in config.")
        self.engine = engine

        try:
            with self.engine.begin() as connection:
                connection.execute(text("SELECT 1"))
                connection.execute(text(self._SCHEMA_LOCK_SQL), {"schema": schema})
                connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {self._quote_identifier(identifier=schema)}"))
        except Exception as exc:
            raise StorageConnectionError(message=f"Failed to connect to PostgreSQL storage: {exc}") from exc

        logger.info("Initialized PostgresKeyValueStorage in schema %s", schema)

    def save_record(self, *, collection: str, key: str, data: dict[str, Any]) -> None:
        """Save a record to a collection."""
        self._validate_key(key=key)
        self._ensure_collection_table(collection=collection)

        try:
            json_data = json.dumps(data)
            insert_sql = f"""
            INSERT INTO {self._qualified_table(collection=collection)} (key, data, updated_at)
            VALUES (:key, CAST(:data AS JSONB), CURRENT_TIMESTAMP)
            ON CONFLICT (key) DO UPDATE SET data = EXCLUDED.data, updated_at = CURRENT_TIMESTAMP
            """  # nosec B608
            with self.engine.begin() as connection:
                connection.execute(text(insert_sql), {"key": key, "data": json_data})
        except (TypeError, ValueError) as exc:
            raise DocpipeException(
                f"Failed to serialize data for {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_VALIDATION_ERROR,
            ) from exc
        except Exception as exc:
            raise DocpipeException(
                f"Failed to save record {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def get_record(self, *, collection: str, key: str) -> dict[str, Any] | None:
        """Retrieve a record by key."""
        self._validate_key(key=key)
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return None

        try:
            select_sql = f"SELECT data FROM {self._qualified_table(collection=collection)} WHERE key = :key"  # nosec B608
            with self.engine.connect() as connection:
                result = connection.execute(text(select_sql), {"key": key}).scalar()
                if result is None:
                    return None
                if isinstance(result, dict):
                    return result
                if isinstance(result, str):
                    return json.loads(result)
                return json.loads(json.dumps(result))
        except json.JSONDecodeError as exc:
            raise DocpipeException(
                f"Corrupted data for {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc
        except Exception as exc:
            raise DocpipeException(
                f"Failed to get record {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def list_records(self, *, collection: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """List all records in a collection."""
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return []

        try:
            select_sql = f"SELECT data FROM {self._qualified_table(collection=collection)}"  # nosec B608
            with self.engine.connect() as connection:
                rows = connection.execute(text(select_sql)).scalars().all()
                records = []
                for row in rows:
                    if isinstance(row, dict):
                        records.append(row)
                    elif isinstance(row, str):
                        try:
                            records.append(json.loads(row))
                        except json.JSONDecodeError:
                            continue
                    else:
                        records.append(json.loads(json.dumps(row)))
                return records
        except Exception as exc:
            raise DocpipeException(
                f"Failed to list records in {collection}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def delete_record(self, *, collection: str, key: str) -> bool:
        """Delete a record by key."""
        self._validate_key(key=key)
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return False

        try:
            delete_sql = f"DELETE FROM {self._qualified_table(collection=collection)} WHERE key = :key RETURNING key"  # nosec B608
            with self.engine.begin() as connection:
                deleted = connection.execute(text(delete_sql), {"key": key}).fetchall()
                return len(deleted) > 0
        except Exception as exc:
            raise DocpipeException(
                f"Failed to delete record {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def collection_exists(self, *, collection: str) -> bool:
        """Check if a collection exists."""
        self._validate_identifier(identifier=collection, kind="collection name")

        query = """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = :table_schema
                AND table_name = :table_name
            )
        """
        try:
            with self.engine.connect() as connection:
                params = {"table_schema": self.schema, "table_name": collection}
                return bool(connection.execute(text(query), params).scalar())
        except Exception:
            return False

    def record_exists(self, *, collection: str, key: str) -> bool:
        """Check if a record exists."""
        self._validate_key(key=key)
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return False

        try:
            check_sql = f"SELECT EXISTS(SELECT 1 FROM {self._qualified_table(collection=collection)} WHERE key = :key)"  # nosec B608
            with self.engine.connect() as connection:
                return bool(connection.execute(text(check_sql), {"key": key}).scalar())
        except Exception:
            return False

    def _qualified_table(self, *, collection: str) -> str:
        """Return the quoted table name qualified with the storage schema."""
        return f"{self._quote_identifier(identifier=self.schema)}.{self._quote_identifier(identifier=collection)}"

    def _ensure_collection_table(self, *, collection: str) -> None:
        """Ensure collection table exists."""
        self._validate_identifier(identifier=collection, kind="collection name")

        create_table_sql = f"""
        CREATE TABLE IF NOT EXISTS {self._qualified_table(collection=collection)} (
            key VARCHAR PRIMARY KEY,
            data JSONB NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
        try:
            with self.engine.begin() as connection:
                connection.execute(text(create_table_sql))
        except Exception as exc:
            raise DocpipeException(
                f"Failed to create collection table {collection}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    @staticmethod
    def _validate_identifier(*, identifier: str, kind: str) -> None:
        """Check that an identifier is safe to quote into SQL."""
        if not identifier or not isinstance(identifier, str):
            raise StorageValidationError(message=f"{kind} cannot be empty")

        if not _IDENTIFIER_RE.match(identifier):
            raise StorageValidationError(
                message=f"Invalid {kind}: {identifier}. Must contain only alphanumeric characters and underscores."
            )

        if len(identifier) > _MAX_IDENTIFIER_LENGTH:
            raise StorageValidationError(
                message=f"Invalid {kind}: {identifier}. Must be at most {_MAX_IDENTIFIER_LENGTH} characters."
            )

    @staticmethod
    def _quote_identifier(*, identifier: str) -> str:
        """Return the identifier in double quotes."""
        return f'"{identifier}"'

    @staticmethod
    def _validate_key(*, key: str) -> None:
        """Validate key for non-emptiness."""
        if not key or not isinstance(key, str):
            raise StorageValidationError(message="Key cannot be empty")
