# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Configuration base and listing filter shared by the Azure Blob Storage and Google Cloud Storage adapters."""

import fnmatch
from pathlib import PurePosixPath

from pydantic import BaseModel, Field, field_validator


class ObjectStoreSourceConfig(BaseModel):
    """Listing and filtering settings common to object store sources (a prefix inside a container or bucket)."""

    prefix: str = Field(
        "",
        description="Key prefix to filter objects. Use 'documents/reports/' for a directory or 'documents/report.pdf' for an exact file",
    )

    recursive: bool = Field(True, description="Whether to recursively traverse nested prefixes")

    file_extensions: list[str] = Field(
        default_factory=list,
        description="List of file extensions to include (e.g., ['.pdf', '.docx']). Empty list means all files.",
    )

    exclude_patterns: list[str] = Field(
        default_factory=list,
        description="List of glob patterns to exclude (e.g., ['*.tmp', '.DS_Store'])",
    )

    max_file_size_mb: int | None = Field(
        None, description="Maximum file size in MB to process. None means no limit.", ge=1
    )

    skip_hidden_files: bool = Field(
        True, description="Whether to skip hidden files and directories (starting with '.')"
    )

    skip_empty_files: bool = Field(True, description="Whether to skip files with zero size")

    max_files: int | None = Field(
        None,
        description="Maximum number of files to ingest. Applied by the operator to newly processed documents, not while listing.",
    )

    @field_validator("file_extensions")
    @classmethod
    def validate_extensions(cls, v: list[str]) -> list[str]:
        """Ensure extensions start with a dot and are lowercase."""
        return [ext.lower() if ext.startswith(".") else f".{ext.lower()}" for ext in v]

    @field_validator("prefix")
    @classmethod
    def validate_prefix(cls, v: str) -> str:
        """Normalize prefix by removing the leading slash."""
        return v.lstrip("/") if v else ""

    def get_max_file_size_bytes(self) -> int | None:
        """Get max file size in bytes."""
        if self.max_file_size_mb is None:
            return None
        return self.max_file_size_mb * 1024 * 1024


class ObjectStoreFilter:
    """Decides whether a listed object is skipped, with the same rules as the S3 provider."""

    @staticmethod
    def should_skip(*, name: str, size: int | None, config: ObjectStoreSourceConfig) -> bool:
        """Return True when the object named ``name`` of ``size`` bytes must not become a document.

        Args:
            name: Full object name (blob name or object key).
            size: Object size in bytes; None is treated as zero.
            config: Configuration holding the filter settings.
        """
        size = size or 0

        if name.endswith("/"):
            return True

        if config.skip_empty_files and size == 0:
            return True

        max_size_bytes = config.get_max_file_size_bytes()
        if max_size_bytes and size > max_size_bytes:
            return True

        if config.skip_hidden_files and ObjectStoreFilter._is_hidden_path(name=name):
            return True

        if config.file_extensions and PurePosixPath(name).suffix.lower() not in config.file_extensions:
            return True

        if config.exclude_patterns:
            filename = PurePosixPath(name).name
            if any(
                fnmatch.fnmatch(filename, pattern) or fnmatch.fnmatch(name, pattern)
                for pattern in config.exclude_patterns
            ):
                return True

        return False

    @staticmethod
    def _is_hidden_path(*, name: str) -> bool:
        """Return True when any path segment starts with a dot (``.`` and ``..`` excluded)."""
        return any(part.startswith(".") and part not in (".", "..") for part in name.split("/"))
