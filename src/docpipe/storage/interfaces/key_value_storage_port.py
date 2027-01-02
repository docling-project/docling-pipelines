# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Key-value storage port — interface for JSON-serializable record storage."""

from abc import ABC, abstractmethod
from typing import Any


class KeyValueStoragePort(ABC):
    """
    Interface for key-value storage of JSON-serializable records.

    Used for storing asset metadata like flows and document set metadata.
    Collections represent logical groupings (e.g., "flows", "document_sets").
    Records are stored as dictionaries with a unique key.

    docling-pipelines implementations: KeyValueFileSystemStorage, DuckDBKeyValueStorage
    """

    @abstractmethod
    def save_record(self, *, collection: str, key: str, data: dict[str, Any]) -> None:
        """
        Save a record to a collection.

        Args:
            collection: Logical collection name (e.g., "flows")
            key: Unique identifier for the record
            data: Record data as dictionary

        Raises:
            ValueError: If collection or key is invalid
            RuntimeError: If storage operation fails
        """
        ...

    @abstractmethod
    def get_record(self, *, collection: str, key: str) -> dict[str, Any] | None:
        """
        Retrieve a record by key.

        Args:
            collection: Logical collection name
            key: Unique identifier for the record

        Returns:
            Record data as dictionary, or None if not found

        Raises:
            ValueError: If collection or key is invalid
            RuntimeError: If storage operation fails
        """
        ...

    def get_records(self, *, collection: str, keys: list[str]) -> dict[str, dict[str, Any]]:
        """
        Retrieve multiple records by keys.

        Args:
            collection: Logical collection name
            keys: List of unique identifiers for records

        Returns:
            Dictionary mapping key to record data for found records

        Raises:
            ValueError: If collection or any key is invalid
            RuntimeError: If storage operation fails
        """
        result = {}
        for key in keys:
            data = self.get_record(collection=collection, key=key)
            if data is not None:
                result[key] = data
        return result

    @abstractmethod
    def list_records(self, *, collection: str, filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """
        List all records in a collection.

        Args:
            collection: Logical collection name
            filters: Optional filters to apply (implementation-specific)

        Returns:
            List of record dictionaries

        Raises:
            ValueError: If collection is invalid
            RuntimeError: If storage operation fails
        """
        ...

    @abstractmethod
    def delete_record(self, *, collection: str, key: str) -> bool:
        """
        Delete a record by key.

        Args:
            collection: Logical collection name
            key: Unique identifier for the record

        Returns:
            True if record was deleted, False if not found

        Raises:
            ValueError: If collection or key is invalid
            RuntimeError: If storage operation fails
        """
        ...

    @abstractmethod
    def collection_exists(self, *, collection: str) -> bool:
        """
        Check if a collection exists.

        Args:
            collection: Logical collection name

        Returns:
            True if collection exists, False otherwise
        """
        ...

    @abstractmethod
    def record_exists(self, *, collection: str, key: str) -> bool:
        """
        Check if a record exists.

        Args:
            collection: Logical collection name
            key: Unique identifier for the record

        Returns:
            True if record exists, False otherwise
        """
        ...
