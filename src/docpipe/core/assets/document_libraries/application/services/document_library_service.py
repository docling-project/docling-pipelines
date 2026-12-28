# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Application service for document library management operations.

Provides CRUD operations for document libraries with validation, filtering, and pagination.
Orchestrates business logic between domain models and repository layer.
Now extends AssetService[DocumentLibrary] for unified architecture participation.
"""

from typing import TYPE_CHECKING, ClassVar

from docpipe.core.assets.common.application.services.asset_service import AssetService
from docpipe.core.assets.common.domain.ports.asset_repository import AssetRepository
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

if TYPE_CHECKING:
    from docpipe.core.assets.document_sets.application.services.document_set_service import (
        DocumentSetService,
    )

logger = get_logger(__name__)


class DocumentLibraryService(AssetService[DocumentLibrary]):
    """Application service for document library management.

    Extends AssetService[DocumentLibrary] for unified architecture participation.
    Inherits: get_by_id, get_by_name, delete, exists, exists_by_name,
    list_all, count_all, health_check.

    Adds DocumentLibrary-specific operations: create_library, update_library,
    get_library, delete_library, list_libraries, and document set
    relationship management (add/remove single and bulk).
    """

    # Fields that can be updated via partial updates
    UPDATABLE_FIELDS: ClassVar[set[str]] = {
        "name",
        "description",
        "purpose",
        "original_size",
        "final_size",
        "tags",
        "created_by",
        "href",
        "container_id",
    }

    # Fields that cannot be modified after creation
    PROTECTED_FIELDS: ClassVar[set[str]] = {
        "library_id",
        "document_set_ids",
    }

    def __init__(
        self,
        *,
        repository: AssetRepository[DocumentLibrary],
        document_set_service: "DocumentSetService | None" = None,
    ):
        """Initialize the service with a document library repository.

        Args:
            repository: Repository implementation for persistence
            document_set_service: Optional document set service for relationship validation
        """
        super().__init__(repository=repository)
        self.document_set_service = document_set_service
        logger.debug("DocumentLibraryService initialized with repository: %s", type(repository).__name__)

    def _validate_library_id(self, *, library_id: str) -> str:
        """Validate that library_id is not None, empty, or whitespace.

        Args:
            library_id: The library identifier to validate

        Returns:
            The validated library_id

        Raises:
            DocpipeException: If library_id is invalid
        """
        if not library_id or not library_id.strip():
            raise DocpipeException(
                "library_id cannot be empty",
                status_code=400,
                error_code=ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA,
            )
        return library_id

    def create_library(
        self,
        *,
        name: str,
        description: str | None = None,
        purpose: str | None = None,
        original_size: int | None = None,
        final_size: int | None = None,
        tags: list[str] | None = None,
        created_by: str | None = None,
        href: str | None = None,
        container_id: str | None = None,
    ) -> DocumentLibrary:
        """Create and store a new document library.

        Creates a new library with validation and duplicate prevention.
        Ensures libraries with duplicate names cannot be created.

        Args:
            name: Library name (required, max 256 chars, must be unique)
            description: Optional description (max 1024 chars)
            purpose: Optional additional information (max 1024 chars)
            original_size: Optional input size in bytes
            final_size: Optional processed size in bytes
            tags: Optional list of tags
            created_by: Optional username of creator
            href: Optional hyperlink reference
            container_id: Optional ID of the project that the library belongs to

        Returns:
            The created library with generated metadata

        Raises:
            DocumentLibraryAlreadyExistsException: If library with same name exists
            DocumentLibraryInvalidDataException: If validation fails
            DocumentLibraryStorageException: If storage operation fails

        Example:
            >>> library = service.create_library(
            ...     name="Research Papers",
            ...     description="Collection of research documents",
            ...     purpose="Academic research",
            ...     tags=["research", "academic"]
            ... )
            >>> print(library.library_id)  # Auto-generated UUID
        """
        try:
            # Create domain entity (will validate and generate ID)
            library = DocumentLibrary.create(
                name=name,
                description=description,
                purpose=purpose,
                original_size=original_size,
                final_size=final_size,
                tags=tags or [],
                created_by=created_by,
                href=href,
                container_id=container_id,
            )

            logger.info("Creating library with name: %s", library.name)

            # Repository will check for duplicate names
            created_library = self._repository.save(asset=library)

            logger.info(
                "Successfully created library %s with name %s",
                created_library.library_id,
                created_library.name,
            )
            return created_library

        except DocpipeException:
            raise

    def get_library(self, *, library_id: str) -> DocumentLibrary:
        """Retrieve a document library by ID.

        Fetches a single library from the repository by its unique identifier.

        Args:
            library_id: Unique identifier of the library

        Returns:
            The requested library entity with all properties

        Raises:
            DocumentLibraryInvalidDataException: If library_id is invalid
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentLibraryStorageException: If retrieval fails

        Example:
            >>> library = service.get_library(library_id="abc-123")
            >>> print(f"Library: {library.name}")
            >>> print(f"Document sets: {len(library.document_set_ids)}")
        """
        self._validate_library_id(library_id=library_id)

        library = self._repository.find_by_id(asset_id=library_id)

        if library is None:
            raise DocpipeException(
                f"Library {library_id} not found",
                status_code=404,
                error_code=ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND,
            )

        logger.info("Successfully retrieved library %s", library_id)
        return library

    def update_library(
        self,
        *,
        library_id: str,
        name: str | None = None,
        description: str | None = None,
        purpose: str | None = None,
        original_size: int | None = None,
        final_size: int | None = None,
        tags: list[str] | None = None,
        created_by: str | None = None,
        href: str | None = None,
        container_id: str | None = None,
    ) -> DocumentLibrary:
        """Update an existing document library.

        Performs partial update of library metadata. Only provided fields are updated.

        Args:
            library_id: ID of the library to update
            name: New name (optional, must be unique if provided)
            description: New description (optional)
            purpose: New purpose (optional)
            original_size: New original size (optional)
            final_size: New final size (optional)
            tags: New tags list (optional)
            created_by: New created_by (optional)
            href: New href (optional)
            container_id: ID of the project to move the library to (optional)

        Returns:
            The updated library

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentLibraryInvalidDataException: If validation fails
            DocumentLibraryStorageException: If update fails

        Example:
            >>> updated = service.update_library(
            ...     library_id="abc-123",
            ...     name="Updated Name",
            ...     description="New description",
            ...     tags=["updated", "tags"]
            ... )
        """
        self._validate_library_id(library_id=library_id)

        # Get existing library
        library = self.get_library(library_id=library_id)

        # Update fields if provided
        if name is not None:
            library.name = name
        if description is not None:
            library.description = description
        if purpose is not None:
            library.purpose = purpose
        if original_size is not None:
            library.original_size = original_size
        if final_size is not None:
            library.final_size = final_size
        if tags is not None:
            library.tags = tags
        if created_by is not None:
            library.created_by = created_by
        if href is not None:
            library.href = href
        if container_id is not None:
            library.container_id = container_id

        # Validate updated library
        library.validate()

        # Save updates
        updated_library = self._repository.update(asset=library)

        logger.info("Successfully updated library %s", library_id)
        return updated_library

    def delete_library(self, *, library_id: str) -> bool:
        """Delete a document library by ID.

        Removes the library and all its document set associations.
        The actual document sets are not deleted, only the relationships.

        Args:
            library_id: ID of the library to delete

        Returns:
            True if library was deleted, False if not found

        Raises:
            DocumentLibraryStorageException: If deletion fails

        Example:
            >>> deleted = service.delete_library(library_id="abc-123")
            >>> if deleted:
            ...     print("Library deleted successfully")
        """
        self._validate_library_id(library_id=library_id)

        deleted = self._repository.delete(asset_id=library_id)

        if deleted:
            logger.info("Successfully deleted library %s", library_id)
        else:
            logger.warning("Library %s not found for deletion", library_id)

        return deleted

    def list_libraries(
        self,
        *,
        limit: int | None = None,
        offset: int | None = None,
        container_id: str | None = None,
    ) -> list[DocumentLibrary]:
        """Retrieve all document libraries with optional pagination.

        Args:
            limit: Maximum number of libraries to return (None for all)
            offset: Number of libraries to skip (for pagination)
            container_id: Return only the libraries of this project

        Returns:
            List of document libraries ordered by creation date (newest first)

        Raises:
            DocumentLibraryStorageException: If retrieval fails

        Example:
            >>> # Get all libraries
            >>> all_libs = service.list_libraries()
            >>>
            >>> # Get first page (10 items)
            >>> page1 = service.list_libraries(limit=10, offset=0)
            >>>
            >>> # Get second page
            >>> page2 = service.list_libraries(limit=10, offset=10)
        """
        if container_id is None:
            libraries = self._repository.list_all(limit=limit, offset=offset)
        else:
            in_project = [library for library in self._repository.list_all() if library.container_id == container_id]
            libraries = in_project[offset or 0 :][:limit]

        logger.info("Retrieved %d libraries", len(libraries))
        return libraries

    def add_document_set(self, *, library_id: str, document_set_id: str) -> DocumentLibrary:
        """Add a document set to a library.

        Creates a relationship between the library and document set.
        Updates the library's document_set_ids list.

        Args:
            library_id: ID of the library
            document_set_id: ID of the document set to add

        Returns:
            Updated library with new document set

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentLibraryInvalidDataException: If document set already in library
            DocumentLibraryStorageException: If operation fails

        Example:
            >>> library = service.add_document_set(
            ...     library_id="lib-123",
            ...     document_set_id="set-456"
            ... )
            >>> print(len(library.document_set_ids))  # Increased by 1
        """
        self._validate_library_id(library_id=library_id)

        # Validate document set exists (lightweight check)
        if self.document_set_service is not None:
            if not self.document_set_service.exists(asset_id=document_set_id):
                raise DocpipeException(
                    f"Document set '{document_set_id}' does not exist",
                    status_code=404,
                    error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
                )

        # Get library and update domain model
        library = self.get_library(library_id=library_id)
        library.add_document_set(document_set_id=document_set_id)

        # Persist the updated domain object
        self._repository.update(asset=library)

        logger.info("Added document set %s to library %s", document_set_id, library_id)

        # Return updated in-memory library (no DB call needed)
        return library

    def remove_document_set(self, *, library_id: str, document_set_id: str) -> DocumentLibrary:
        """Remove a document set from a library.

        Removes the relationship between library and document set.
        The document set itself is not deleted, only the association.

        Args:
            library_id: ID of the library
            document_set_id: ID of the document set to remove

        Returns:
            Updated library without the document set

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentSetNotFoundException: If document set not in library
            DocumentLibraryStorageException: If operation fails

        Example:
            >>> library = service.remove_document_set(
            ...     library_id="lib-123",
            ...     document_set_id="set-456"
            ... )
        """
        self._validate_library_id(library_id=library_id)

        # Get library and update domain model
        library = self.get_library(library_id=library_id)
        library.remove_document_set(document_set_id=document_set_id)

        # Persist the updated domain object
        self._repository.update(asset=library)

        logger.info("Removed document set %s from library %s", document_set_id, library_id)

        # Return updated in-memory library (no DB call needed)
        return library

    def add_document_sets_bulk(self, *, library_id: str, document_set_ids: list[str]) -> None:
        """Add multiple document sets to a library in bulk.

        Creates relationships between the library and multiple document sets.
        This is more efficient than calling add_document_set multiple times.

        Args:
            library_id: ID of the library
            document_set_ids: List of document set IDs to add

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentLibraryInvalidDataException: If any document set already in library
            DocumentLibraryStorageException: If operation fails

        Example:
            >>> service.add_document_sets_bulk(
            ...     library_id="lib-123",
            ...     document_set_ids=["set-1", "set-2", "set-3"]
            ... )
        """
        self._validate_library_id(library_id=library_id)

        if not document_set_ids:
            logger.warning("No document sets provided for bulk add to library %s", library_id)
            return

        # Get library to verify it exists
        library = self.get_library(library_id=library_id)

        # Validate document sets exist (lightweight check)
        if self.document_set_service is not None:
            for document_set_id in document_set_ids:
                if not self.document_set_service.exists(asset_id=document_set_id):
                    raise DocpipeException(
                        f"Document set '{document_set_id}' does not exist",
                        status_code=404,
                        error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
                    )

        # Validate all document sets can be added (domain logic)
        succeeded = []
        for document_set_id in document_set_ids:
            try:
                library.add_document_set(document_set_id=document_set_id)
                succeeded.append(document_set_id)
            except Exception as e:
                logger.exception(
                    "Failed to add document set %s to library %s. Succeeded: %d/%d",
                    document_set_id,
                    library_id,
                    len(succeeded),
                    len(document_set_ids),
                )
                # Re-raise DocpipeException directly, don't wrap it
                if isinstance(e, DocpipeException):
                    raise
                raise DocpipeException(
                    f"Bulk add failed at document_set_id={document_set_id}. "
                    f"Successfully validated {len(succeeded)} before failure.",
                    status_code=400,
                    error_code=ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA,
                ) from e

        # Persist in a single update call
        try:
            self._repository.update(asset=library)
        except Exception:
            logger.exception(
                "Failed to bulk insert document sets to library %s. Count: %d",
                library_id,
                len(document_set_ids),
            )
            raise

        logger.info("Added %d document sets to library %s", len(document_set_ids), library_id)

    def remove_document_sets_bulk(self, *, library_id: str, document_set_ids: list[str]) -> None:
        """Remove multiple document sets from a library in bulk.

        Removes relationships between library and multiple document sets.
        The document sets themselves are not deleted, only the associations.

        Args:
            library_id: ID of the library
            document_set_ids: List of document set IDs to remove

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentSetNotFoundException: If any document set not in library
            DocumentLibraryStorageException: If operation fails

        Example:
            >>> service.remove_document_sets_bulk(
            ...     library_id="lib-123",
            ...     document_set_ids=["set-1", "set-2", "set-3"]
            ... )
        """
        self._validate_library_id(library_id=library_id)

        if not document_set_ids:
            logger.warning("No document sets provided for bulk remove from library %s", library_id)
            return

        # Get library to verify it exists
        library = self.get_library(library_id=library_id)

        # Validate all document sets can be removed (domain logic)
        succeeded = []
        for document_set_id in document_set_ids:
            try:
                library.remove_document_set(document_set_id=document_set_id)
                succeeded.append(document_set_id)
            except Exception as e:
                logger.exception(
                    "Failed to remove document set %s from library %s. Succeeded: %d/%d",
                    document_set_id,
                    library_id,
                    len(succeeded),
                    len(document_set_ids),
                )
                # Re-raise DocpipeException directly, don't wrap it
                if isinstance(e, DocpipeException):
                    raise
                raise DocpipeException(
                    f"Bulk remove failed at document_set_id={document_set_id}. "
                    f"Successfully validated {len(succeeded)} before failure.",
                    status_code=404,
                    error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND,
                ) from e

        # Persist in a single update call
        try:
            self._repository.update(asset=library)
        except Exception:
            logger.exception(
                "Failed to bulk delete document sets from library %s. Count: %d",
                library_id,
                len(document_set_ids),
            )
            raise

        logger.info("Removed %d document sets from library %s", len(document_set_ids), library_id)

    def get_document_sets(self, *, library_id: str) -> list[str]:
        """Get all document set IDs associated with a library.

        Args:
            library_id: ID of the library

        Returns:
            List of document set IDs

        Raises:
            DocumentLibraryNotFoundException: If library doesn't exist
            DocumentLibraryStorageException: If retrieval fails

        Example:
            >>> doc_sets = service.get_document_sets(library_id="lib-123")
            >>> print(f"Library has {len(doc_sets)} document sets")
        """
        self._validate_library_id(library_id=library_id)

        library = self.get_library(library_id=library_id)
        doc_sets = list(library.document_set_ids)

        logger.info("Retrieved %d document sets for library %s", len(doc_sets), library_id)
        return doc_sets
