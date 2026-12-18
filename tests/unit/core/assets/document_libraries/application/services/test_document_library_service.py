# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DocumentLibraryService - Simplified working version."""

import re
from unittest.mock import Mock, create_autospec

import pytest

from docpipe.core.assets.document_libraries.application.services.document_library_service import (
    DocumentLibraryService,
)
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


@pytest.fixture
def mock_repository():
    """Create a properly configured mock repository."""
    repo = Mock()
    repo.save.return_value = None
    repo.find_by_id.return_value = None
    repo.find_by_name.return_value = None
    repo.list_all.return_value = []
    repo.update.return_value = None
    repo.delete.return_value = True
    repo.exists.return_value = False
    repo.exists_by_name.return_value = False
    repo.count_all.return_value = 0
    repo.add_document_set_to_library.return_value = None
    repo.remove_document_set_from_library.return_value = None
    repo.get_document_sets_for_library.return_value = []
    return repo


@pytest.fixture
def service(mock_repository):
    """Create service with mock repository."""
    return DocumentLibraryService(repository=mock_repository)


@pytest.fixture
def mock_document_set_service():
    """Create a properly configured mock document set service."""
    service = Mock()
    service.get_document_set.return_value = Mock(id="set-1")
    return service


@pytest.fixture
def service_with_document_set_validation(mock_repository, mock_document_set_service):
    """Create service with mock repository and document set validation."""
    return DocumentLibraryService(
        repository=mock_repository,
        document_set_service=mock_document_set_service,
    )


@pytest.fixture
def document_set_service_double():
    """Autospec'd DocumentSetService used for the existence checks of the library service."""
    return create_autospec(DocumentSetService, instance=True)


@pytest.fixture
def validating_service(mock_document_library_repository, document_set_service_double):
    """DocumentLibraryService wired to a spec'd repository and a document set service."""
    return DocumentLibraryService(
        repository=mock_document_library_repository,
        document_set_service=document_set_service_double,
    )


@pytest.fixture
def failing_library():
    """Autospec'd DocumentLibrary whose add/remove of a second document set fails unexpectedly."""
    library = create_autospec(DocumentLibrary, instance=True)
    library.add_document_set.side_effect = [None, RuntimeError("storage list broken")]
    library.remove_document_set.side_effect = [None, RuntimeError("storage list broken")]
    return library


class TestDocumentLibraryServiceCreate:
    """Tests for creating libraries via service."""

    def test_create_library_success(self, service, mock_repository, sample_library_domain):
        """Test successful library creation."""
        # Arrange
        mock_repository.save.return_value = sample_library_domain

        # Act
        result = service.create_library(
            name=sample_library_domain.name,
            description=sample_library_domain.description,
        )

        # Assert
        assert result == sample_library_domain
        mock_repository.save.assert_called_once()

    def test_create_library_with_invalid_name_raises_error(self, service):
        """Test that creating library with invalid name raises error."""
        # Act & Assert
        with pytest.raises(DocpipeException):
            service.create_library(name="")


class TestDocumentLibraryServiceGet:
    """Tests for retrieving libraries via service."""

    def test_get_library_success(self, service, mock_repository, sample_library_with_id):
        """Test successful library retrieval."""
        # Arrange
        mock_repository.find_by_id.return_value = sample_library_with_id

        # Act
        result = service.get_library(library_id=sample_library_with_id.library_id)

        # Assert
        assert result == sample_library_with_id
        mock_repository.find_by_id.assert_called_once_with(asset_id=sample_library_with_id.library_id)

    def test_get_library_not_found_raises_error(self, service, mock_repository):
        """Test that getting nonexistent library raises error."""
        # Arrange
        mock_repository.find_by_id.return_value = None

        # Act & Assert
        with pytest.raises(DocpipeException):
            service.get_library(library_id="nonexistent-id")


class TestDocumentLibraryServiceList:
    """Tests for listing libraries via service."""

    def test_list_libraries_success(self, service, mock_repository, multiple_sample_libraries):
        """Test successful listing of libraries."""
        # Arrange
        mock_repository.list_all.return_value = multiple_sample_libraries

        # Act
        result = service.list_libraries()

        # Assert
        assert result == multiple_sample_libraries
        assert len(result) == 5
        mock_repository.list_all.assert_called_once()

    def test_count_libraries(self, service, mock_repository, multiple_sample_libraries):
        """Test counting libraries — delegates to AssetService.count_all()."""
        mock_repository.find_all.return_value = multiple_sample_libraries

        result = service.count_all()

        assert result == len(multiple_sample_libraries)
        mock_repository.find_all.assert_called()


class TestDocumentLibraryServiceUpdate:
    """Tests for updating libraries via service."""

    def test_update_library_success(self, service, mock_repository, sample_library_with_id):
        """Test successful library update."""
        # Arrange
        mock_repository.find_by_id.return_value = sample_library_with_id
        updated_library = sample_library_with_id
        updated_library.name = "Updated Name"
        mock_repository.update.return_value = updated_library

        # Act
        result = service.update_library(
            library_id=sample_library_with_id.library_id,
            name="Updated Name",
        )

        # Assert
        assert result.name == "Updated Name"
        mock_repository.update.assert_called_once()


class TestDocumentLibraryServiceDelete:
    """Tests for deleting libraries via service."""

    def test_delete_library_success(self, service, mock_repository):
        """Test successful library deletion."""
        # Arrange
        mock_repository.delete.return_value = True

        # Act
        result = service.delete_library(library_id="test-id")

        # Assert
        assert result is True
        mock_repository.delete.assert_called_once_with(asset_id="test-id")


class TestDocumentLibraryServiceDocumentSets:
    """Tests for managing document sets in libraries."""

    def test_add_document_set_success(self, service, mock_repository, sample_library_domain):
        """Test successfully adding document set to library."""
        mock_repository.find_by_id.return_value = sample_library_domain
        mock_repository.update.return_value = sample_library_domain

        service.add_document_set(
            library_id=sample_library_domain.library_id,
            document_set_id="new-set-id",
        )

        mock_repository.update.assert_called_once()

    def test_add_document_sets_bulk_success(self, service, mock_repository, sample_library_domain):
        """Test successfully adding multiple document sets to library (bulk operation)."""
        mock_repository.find_by_id.return_value = sample_library_domain
        mock_repository.update.return_value = sample_library_domain
        document_set_ids = ["set-1", "set-2", "set-3"]

        service.add_document_sets_bulk(
            library_id=sample_library_domain.library_id,
            document_set_ids=document_set_ids,
        )

        # Single update call (not N individual calls)
        mock_repository.update.assert_called_once()

    def test_add_document_sets_bulk_validates_document_set_existence(
        self,
        service_with_document_set_validation,
        mock_repository,
        mock_document_set_service,
        sample_library_domain,
    ):
        """Test bulk add validates each document set exists before insert."""
        mock_repository.find_by_id.return_value = sample_library_domain
        mock_repository.update.return_value = sample_library_domain
        mock_document_set_service.exists.return_value = True
        document_set_ids = ["set-1", "set-2", "set-3"]

        service_with_document_set_validation.add_document_sets_bulk(
            library_id=sample_library_domain.library_id,
            document_set_ids=document_set_ids,
        )

        assert mock_document_set_service.exists.call_count == 3
        mock_repository.update.assert_called_once()

    def test_add_document_sets_bulk_raises_when_document_set_missing(
        self,
        service_with_document_set_validation,
        mock_repository,
        mock_document_set_service,
        sample_library_domain,
    ):
        """Test bulk add fails before insert when a document set does not exist."""
        mock_repository.find_by_id.return_value = sample_library_domain
        mock_document_set_service.exists.side_effect = [True, False]

        with pytest.raises(DocpipeException):
            service_with_document_set_validation.add_document_sets_bulk(
                library_id=sample_library_domain.library_id,
                document_set_ids=["set-1", "missing-set"],
            )

        mock_repository.update.assert_not_called()

    def test_remove_document_set_success(self, service, mock_repository, sample_library_with_id):
        """Test successfully removing document set from library."""
        mock_repository.find_by_id.return_value = sample_library_with_id
        mock_repository.update.return_value = sample_library_with_id

        service.remove_document_set(
            library_id=sample_library_with_id.library_id,
            document_set_id="set-1",
        )

        mock_repository.update.assert_called_once()

    def test_remove_document_sets_bulk_success(self, service, mock_repository, sample_library_with_id):
        """Test successfully removing multiple document sets from library (bulk operation)."""
        mock_repository.find_by_id.return_value = sample_library_with_id
        mock_repository.update.return_value = sample_library_with_id

        service.remove_document_sets_bulk(
            library_id=sample_library_with_id.library_id,
            document_set_ids=["set-1", "set-2"],
        )

        mock_repository.update.assert_called_once()

    def test_get_document_sets_success(self, service, mock_repository, sample_library_with_id):
        """Test getting document sets for library returns ids from the domain object."""
        mock_repository.find_by_id.return_value = sample_library_with_id

        result = service.get_document_sets(library_id=sample_library_with_id.library_id)

        assert result == sample_library_with_id.document_set_ids


class TestDocumentLibraryServiceLibraryIdValidation:
    """Tests for rejecting blank library IDs before the repository is used."""

    @pytest.mark.parametrize("library_id", ["", "   "], ids=["empty", "whitespace"])
    def test_blank_library_id_is_rejected(
        self, mock_document_library_service, mock_document_library_repository, library_id
    ):
        """A blank library_id raises a 400 invalid-data error and the repository is not queried."""
        with pytest.raises(DocpipeException, match=re.escape("library_id cannot be empty")) as exc_info:
            mock_document_library_service.get_library(library_id=library_id)

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA
        mock_document_library_repository.find_by_id.assert_not_called()


class TestDocumentLibraryServiceUpdateFields:
    """Tests for update_library() applying every optional field."""

    def test_update_library_applies_all_provided_fields(
        self, mock_document_library_service, mock_document_library_repository, sample_library_with_id
    ):
        """Every field passed to update_library() is applied, the omitted name is kept, and the library is persisted."""
        mock_document_library_repository.find_by_id.return_value = sample_library_with_id
        mock_document_library_repository.update.side_effect = lambda *, asset: asset
        updates = {
            "description": "New description",
            "purpose": "New purpose",
            "original_size": 2048,
            "final_size": 1024,
            "tags": ["updated"],
            "created_by": "alice",
            "href": "https://example.org/library",
        }

        result = mock_document_library_service.update_library(library_id=sample_library_with_id.library_id, **updates)

        assert {field: getattr(result, field) for field in updates} == updates
        assert result.name == "Test Library"
        mock_document_library_repository.update.assert_called_once_with(asset=sample_library_with_id)


class TestDocumentLibraryServiceDeleteMissing:
    """Tests for deleting a library that does not exist."""

    def test_delete_library_returns_false_when_not_found(
        self, mock_document_library_service, mock_document_library_repository
    ):
        """delete_library() passes through False from the repository when nothing was deleted."""
        mock_document_library_repository.delete.return_value = False

        assert mock_document_library_service.delete_library(library_id="missing-id") is False
        mock_document_library_repository.delete.assert_called_once_with(asset_id="missing-id")


class TestDocumentLibraryServiceDocumentSetExistence:
    """Tests for add_document_set() with a document set service configured."""

    def test_add_document_set_rejects_unknown_document_set(
        self,
        validating_service,
        mock_document_library_repository,
        document_set_service_double,
        sample_library_with_id,
    ):
        """An unknown document set raises a 404 not-found error and the library is neither loaded nor saved."""
        document_set_service_double.exists.return_value = False

        with pytest.raises(DocpipeException, match=re.escape("Document set 'unknown-set' does not exist")) as exc_info:
            validating_service.add_document_set(
                library_id=sample_library_with_id.library_id, document_set_id="unknown-set"
            )

        assert exc_info.value.status_code == 404
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_SET_NOT_FOUND
        document_set_service_double.exists.assert_called_once_with(asset_id="unknown-set")
        mock_document_library_repository.find_by_id.assert_not_called()
        mock_document_library_repository.update.assert_not_called()

    def test_add_document_set_appends_existing_document_set(
        self,
        validating_service,
        mock_document_library_repository,
        document_set_service_double,
        sample_library_with_id,
    ):
        """A document set confirmed by the document set service is appended and the library is persisted."""
        document_set_service_double.exists.return_value = True
        mock_document_library_repository.find_by_id.return_value = sample_library_with_id

        result = validating_service.add_document_set(
            library_id=sample_library_with_id.library_id, document_set_id="set-3"
        )

        assert result.document_set_ids == ["set-1", "set-2", "set-3"]
        mock_document_library_repository.update.assert_called_once_with(asset=sample_library_with_id)


class TestDocumentLibraryServiceBulkOperations:
    """Tests for the empty-input, failure and persistence paths of the bulk add/remove operations."""

    @pytest.mark.parametrize("operation", ["add_document_sets_bulk", "remove_document_sets_bulk"])
    def test_empty_bulk_request_is_a_no_op(
        self, mock_document_library_service, mock_document_library_repository, operation
    ):
        """An empty document_set_ids list returns None without loading or persisting the library."""
        result = getattr(mock_document_library_service, operation)(library_id="lib-1", document_set_ids=[])

        assert result is None
        mock_document_library_repository.find_by_id.assert_not_called()
        mock_document_library_repository.update.assert_not_called()

    def test_bulk_add_duplicate_raises_domain_error_unwrapped(
        self, mock_document_library_service, mock_document_library_repository, sample_library_with_id
    ):
        """A document set already in the library surfaces the domain's 400 error as-is and nothing is persisted."""
        mock_document_library_repository.find_by_id.return_value = sample_library_with_id

        with pytest.raises(
            DocpipeException, match=re.escape("Document set set-1 already exists in library")
        ) as exc_info:
            mock_document_library_service.add_document_sets_bulk(
                library_id=sample_library_with_id.library_id, document_set_ids=["set-9", "set-1"]
            )

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA
        mock_document_library_repository.update.assert_not_called()

    def test_bulk_remove_missing_raises_domain_error_unwrapped(
        self, mock_document_library_service, mock_document_library_repository, sample_library_with_id
    ):
        """A document set not in the library surfaces the domain's 400 error as-is and nothing is persisted."""
        mock_document_library_repository.find_by_id.return_value = sample_library_with_id

        with pytest.raises(DocpipeException, match=re.escape("Document set set-9 not found in library")) as exc_info:
            mock_document_library_service.remove_document_sets_bulk(
                library_id=sample_library_with_id.library_id, document_set_ids=["set-1", "set-9"]
            )

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA
        mock_document_library_repository.update.assert_not_called()

    @pytest.mark.parametrize(
        ("operation", "message", "status_code", "error_code"),
        [
            (
                "add_document_sets_bulk",
                "Bulk add failed at document_set_id=set-b. Successfully validated 1 before failure.",
                400,
                ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA,
            ),
            (
                "remove_document_sets_bulk",
                "Bulk remove failed at document_set_id=set-b. Successfully validated 1 before failure.",
                400,
                ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA,
            ),
        ],
        ids=["add", "remove"],
    )
    def test_bulk_unexpected_error_is_wrapped(
        self,
        mock_document_library_service,
        mock_document_library_repository,
        failing_library,
        operation,
        message,
        status_code,
        error_code,
    ):
        """A non-Docpipe error on the second set is wrapped in a DocpipeException chained to it; nothing is persisted."""
        mock_document_library_repository.find_by_id.return_value = failing_library

        with pytest.raises(DocpipeException, match=re.escape(message)) as exc_info:
            getattr(mock_document_library_service, operation)(
                library_id="lib-1", document_set_ids=["set-a", "set-b", "set-c"]
            )

        assert exc_info.value.status_code == status_code
        assert exc_info.value.error_code == error_code
        assert isinstance(exc_info.value.__cause__, RuntimeError)
        assert str(exc_info.value.__cause__) == "storage list broken"
        mock_document_library_repository.update.assert_not_called()

    @pytest.mark.parametrize(
        ("operation", "document_set_ids"),
        [
            ("add_document_sets_bulk", ["set-3", "set-4"]),
            ("remove_document_sets_bulk", ["set-1", "set-2"]),
        ],
        ids=["add", "remove"],
    )
    def test_bulk_persistence_error_propagates(
        self,
        mock_document_library_service,
        mock_document_library_repository,
        sample_library_with_id,
        operation,
        document_set_ids,
    ):
        """An error raised by repository.update() during a bulk operation reaches the caller unchanged."""
        mock_document_library_repository.find_by_id.return_value = sample_library_with_id
        storage_error = OSError("disk full")
        mock_document_library_repository.update.side_effect = storage_error

        with pytest.raises(OSError, match=re.escape("disk full")) as exc_info:
            getattr(mock_document_library_service, operation)(
                library_id=sample_library_with_id.library_id, document_set_ids=document_set_ids
            )

        assert exc_info.value is storage_error
