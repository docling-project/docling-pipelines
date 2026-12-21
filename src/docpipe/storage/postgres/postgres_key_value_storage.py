# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""PostgreSQL storage implementation for key-value records."""

from __future__ import annotations

import json
import re
import threading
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
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")
_MAX_IDENTIFIER_LENGTH = 63


class PostgresKeyValueStorage(KeyValueStoragePort):
    """PostgreSQL storage implementation for key-value records."""

    STORE_BACKEND: ClassVar[str] = "postgres"
    _SCHEMA_LOCK_SQL: ClassVar[str] = "SELECT pg_advisory_xact_lock(hashtext(:schema))"
    _TABLE_LOCK_SQL: ClassVar[str] = "SELECT pg_advisory_xact_lock(hashtext(:lock_key))"

    def __init__(self, *, schema: str = DEFAULT_SCHEMA, postgres: dict[str, Any] | None = None) -> None:
        """Connect to PostgreSQL and create the schema if needed.

        Args:
            schema: PostgreSQL schema name used for collection tables.
            postgres: PostgreSQL connection configuration dictionary.

        Raises:
            StorageValidationError: If ``schema`` is empty, too long, or contains invalid characters.
            StorageConnectionError: If the PostgreSQL engine cannot be configured or reached.
        """
        self._validate_identifier(identifier=schema, kind="schema name")
        self.schema = schema
        self._ensured_collections: set[str] = set()
        self._collections_lock = threading.Lock()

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
        """Save or upsert a JSON object record in a collection.

        Args:
            collection: Collection (table) name.
            key: Record primary key.
            data: JSON-serializable dictionary payload.

        Raises:
            StorageValidationError: If ``collection`` or ``key`` is invalid.
            DocpipeException: If ``data`` cannot be JSON-serialized or the write fails.
        """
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
        """Retrieve a record by key.

        Args:
            collection: Collection (table) name.
            key: Record primary key.

        Returns:
            Stored JSON object dictionary, or ``None`` if the collection or key does not exist.

        Raises:
            StorageValidationError: If ``collection`` or ``key`` is invalid.
            DocpipeException: If the stored payload is corrupted/non-dict or a database error occurs.
        """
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
                    parsed = json.loads(result)
                    if isinstance(parsed, dict):
                        return parsed
                    raise DocpipeException(
                        f"Corrupted data for {collection}/{key}: expected JSON object",
                        error_code=ErrorCode.STORAGE_ERROR,
                    )
                raise DocpipeException(
                    f"Corrupted data for {collection}/{key}: expected JSON object",
                    error_code=ErrorCode.STORAGE_ERROR,
                )
        except DocpipeException:
            raise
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
        """List all valid JSON object records in a collection.

        Args:
            collection: Collection (table) name.
            filters: Accepted for ``KeyValueStoragePort`` compatibility; currently ignored.

        Returns:
            List of stored record dictionaries (empty if the collection does not exist).

        Raises:
            StorageValidationError: If ``collection`` is invalid.
            DocpipeException: If querying PostgreSQL fails.
        """
        _ = filters
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return []

        try:
            select_sql = f"SELECT data FROM {self._qualified_table(collection=collection)}"  # nosec B608
            with self.engine.connect() as connection:
                rows = connection.execute(text(select_sql)).scalars().all()
                records: list[dict[str, Any]] = []
                for row in rows:
                    if isinstance(row, dict):
                        records.append(row)
                    elif isinstance(row, str):
                        try:
                            parsed = json.loads(row)
                        except json.JSONDecodeError:
                            logger.warning("Skipping corrupted JSON record in collection %s", collection)
                            continue
                        if isinstance(parsed, dict):
                            records.append(parsed)
                        else:
                            logger.warning("Skipping non-object JSON record in collection %s", collection)
                    else:
                        logger.warning(
                            "Skipping non-dict record of type %s in collection %s",
                            type(row).__name__,
                            collection,
                        )
                return records
        except DocpipeException:
            raise
        except Exception as exc:
            raise DocpipeException(
                f"Failed to list records in {collection}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def delete_record(self, *, collection: str, key: str) -> bool:
        """Delete a record by key.

        Args:
            collection: Collection (table) name.
            key: Record primary key.

        Returns:
            ``True`` if a record was deleted, ``False`` if the collection or key did not exist.

        Raises:
            StorageValidationError: If ``collection`` or ``key`` is invalid.
            DocpipeException: If querying or deleting from PostgreSQL fails.
        """
        self._validate_key(key=key)
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return False

        try:
            delete_sql = f"DELETE FROM {self._qualified_table(collection=collection)} WHERE key = :key RETURNING key"  # nosec B608
            with self.engine.begin() as connection:
                deleted = connection.execute(text(delete_sql), {"key": key}).fetchall()
                return len(deleted) > 0
        except DocpipeException:
            raise
        except Exception as exc:
            raise DocpipeException(
                f"Failed to delete record {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def collection_exists(self, *, collection: str) -> bool:
        """Check whether a collection table exists in the configured schema.

        Args:
            collection: Collection (table) name.

        Returns:
            ``True`` if the table exists, ``False`` otherwise.

        Raises:
            StorageValidationError: If ``collection`` is invalid.
            DocpipeException: If the PostgreSQL catalog query fails.
        """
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
        except Exception as exc:
            raise DocpipeException(
                f"Failed to check collection existence for {collection}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def record_exists(self, *, collection: str, key: str) -> bool:
        """Check whether a record key exists in a collection.

        Args:
            collection: Collection (table) name.
            key: Record primary key.

        Returns:
            ``True`` if the collection and record exist, ``False`` otherwise.

        Raises:
            StorageValidationError: If ``collection`` or ``key`` is invalid.
            DocpipeException: If querying PostgreSQL fails.
        """
        self._validate_key(key=key)
        self._validate_identifier(identifier=collection, kind="collection name")

        if not self.collection_exists(collection=collection):
            return False

        try:
            check_sql = f"SELECT EXISTS(SELECT 1 FROM {self._qualified_table(collection=collection)} WHERE key = :key)"  # nosec B608
            with self.engine.connect() as connection:
                return bool(connection.execute(text(check_sql), {"key": key}).scalar())
        except DocpipeException:
            raise
        except Exception as exc:
            raise DocpipeException(
                f"Failed to check record existence for {collection}/{key}: {exc}",
                error_code=ErrorCode.STORAGE_ERROR,
            ) from exc

    def _qualified_table(self, *, collection: str) -> str:
        """Return the quoted table name qualified with the storage schema."""
        return f"{self._quote_identifier(identifier=self.schema)}.{self._quote_identifier(identifier=collection)}"

    def _ensure_collection_table(self, *, collection: str) -> None:
        """Ensure collection table exists, guarded by an advisory lock and per-instance cache."""
        self._validate_identifier(identifier=collection, kind="collection name")

        with self._collections_lock:
            if collection in self._ensured_collections:
                return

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
                    connection.execute(text(self._TABLE_LOCK_SQL), {"lock_key": f"{self.schema}.{collection}"})
                    connection.execute(text(create_table_sql))
            except Exception as exc:
                raise DocpipeException(
                    f"Failed to create collection table {collection}: {exc}",
                    error_code=ErrorCode.STORAGE_ERROR,
                ) from exc

            self._ensured_collections.add(collection)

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
