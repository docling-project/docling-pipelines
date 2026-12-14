# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DocumentLibrary domain model validation."""

import re
from typing import Any

import pytest

from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.constants.asset_constants import AssetType
from docpipe.core.constants.constants import DocumentLibraryConstants
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode

HREF_LENGTH_MESSAGE = (
    f"Field 'href' must be between {DocumentLibraryConstants.MIN_HREF_LENGTH} and "
    f"{DocumentLibraryConstants.MAX_HREF_LENGTH} characters"
)


class TestDocumentLibraryCreation:
    """Tests for DocumentLibrary creation and initialization."""

    def test_create_library_with_valid_data(self, sample_library_data):
        """Test creating a library with valid data."""
        # Arrange & Act
        library = DocumentLibrary.create(
            name=sample_library_data["name"],
            description=sample_library_data["description"],
        )

        # Assert
        assert library.name == sample_library_data["name"]
        assert library.description == sample_library_data["description"]
        assert library.library_id is not None
        assert len(library.library_id) > 0
        assert library.document_set_ids == []

    def test_create_library_generates_unique_ids(self, sample_library_data):
        """Test that create generates unique library IDs."""
        # Arrange & Act
        library1 = DocumentLibrary.create(
            name=sample_library_data["name"],
            description=sample_library_data["description"],
        )
        library2 = DocumentLibrary.create(
            name=sample_library_data["name"],
            description=sample_library_data["description"],
        )

        # Assert
        assert library1.library_id != library2.library_id

    def test_create_library_with_minimal_data(self):
        """Test creating a library with only required fields."""
        # Arrange & Act
        library = DocumentLibrary.create(name="Minimal Library")

        # Assert
        assert library.name == "Minimal Library"
        assert library.description is None
        assert library.library_id is not None


class TestDocumentLibraryNameValidation:
    """Tests for library name validation."""

    def test_create_library_with_empty_name_raises_error(self):
        """Test that creating a library with empty name raises validation error."""
        # Arrange & Act & Assert
        with pytest.raises(DocpipeException) as exc_info:
            DocumentLibrary.create(name="")

        assert "Field 'name'" in str(exc_info.value)

    def test_create_library_with_name_too_long_raises_error(self):
        """Test that creating a library with name exceeding max length raises validation error."""
        # Arrange
        long_name = "A" + "x" * 128  # Exceeds max length (128)

        # Act & Assert
        with pytest.raises(DocpipeException) as exc_info:
            DocumentLibrary.create(name=long_name)

        assert "128 characters" in str(exc_info.value)

    def test_create_library_with_max_length_name_succeeds(self):
        """Test that creating a library with name at max length succeeds."""
        # Arrange
        max_length_name = "A" + "x" * 127  # Exactly 128 characters, starts with letter

        # Act
        library = DocumentLibrary.create(name=max_length_name)

        # Assert
        assert library.name == max_length_name


class TestDocumentLibraryDescriptionValidation:
    """Tests for library description validation."""

    def test_create_library_with_none_description_succeeds(self):
        """Test that creating a library with None description succeeds."""
        # Arrange & Act
        library = DocumentLibrary.create(name="Test Library", description=None)

        # Assert
        assert library.description is None

    def test_create_library_with_empty_description_succeeds(self):
        """Test that creating a library with empty description succeeds."""
        # Arrange & Act
        library = DocumentLibrary.create(name="Test Library", description="")

        # Assert
        assert library.description == ""

    def test_create_library_with_description_too_long_raises_error(self):
        """Test that creating a library with description exceeding max length raises validation error."""
        # Arrange
        long_description = "x" * 2001  # Exceeds max length (2000)

        # Act & Assert
        with pytest.raises(DocpipeException) as exc_info:
            DocumentLibrary.create(name="Test Library", description=long_description)

        assert "2000 characters" in str(exc_info.value)

    def test_create_library_with_max_length_description_succeeds(self):
        """Test that creating a library with description at max length succeeds."""
        # Arrange
        max_length_description = "x" * 2000

        # Act
        library = DocumentLibrary.create(name="Test Library", description=max_length_description)

        # Assert
        assert library.description == max_length_description


class TestDocumentLibraryDocumentSetManagement:
    """Tests for managing document sets in a library."""

    def test_add_document_set_to_library(self, sample_library_domain):
        """Test adding a document set to a library."""
        # Arrange
        library = sample_library_domain
        document_set_id = "test-set-id-1"

        # Act
        library.add_document_set(document_set_id=document_set_id)

        # Assert
        assert document_set_id in library.document_set_ids
        assert len(library.document_set_ids) == 1

    def test_add_multiple_document_sets_to_library(self, sample_library_domain):
        """Test adding multiple document sets to a library."""
        # Arrange
        library = sample_library_domain
        set_ids = ["set-1", "set-2", "set-3"]

        # Act
        for set_id in set_ids:
            library.add_document_set(document_set_id=set_id)

        # Assert
        assert len(library.document_set_ids) == 3
        for set_id in set_ids:
            assert set_id in library.document_set_ids

    def test_add_duplicate_document_set_raises_error(self, sample_library_domain):
        """Test that adding a duplicate document set raises validation error."""
        # Arrange
        library = sample_library_domain
        document_set_id = "test-set-id-1"
        library.add_document_set(document_set_id=document_set_id)

        # Act & Assert
        with pytest.raises(DocpipeException) as exc_info:
            library.add_document_set(document_set_id=document_set_id)

        assert "already exists" in str(exc_info.value)

    def test_remove_document_set_from_library(self, sample_library_with_sets):
        """Test removing a document set from a library."""
        # Arrange
        library = sample_library_with_sets
        document_set_id = "set-1"
        initial_count = len(library.document_set_ids)

        # Act
        library.remove_document_set(document_set_id=document_set_id)

        # Assert
        assert document_set_id not in library.document_set_ids
        assert len(library.document_set_ids) == initial_count - 1

    def test_remove_nonexistent_document_set_raises_error(self, sample_library_domain):
        """Test that removing a nonexistent document set raises error."""
        # Arrange
        library = sample_library_domain
        document_set_id = "nonexistent-set-id"

        # Act & Assert
        with pytest.raises(DocpipeException) as exc_info:
            library.remove_document_set(document_set_id=document_set_id)

        assert document_set_id in str(exc_info.value)

    def test_has_document_set_returns_true_when_exists(self, sample_library_with_sets):
        """Test has_document_set returns True when set exists."""
        # Arrange
        library = sample_library_with_sets

        # Act & Assert
        assert library.has_document_set(document_set_id="set-1") is True

    def test_has_document_set_returns_false_when_not_exists(self, sample_library_domain):
        """Test has_document_set returns False when set doesn't exist."""
        # Arrange
        library = sample_library_domain

        # Act & Assert
        assert library.has_document_set(document_set_id="nonexistent") is False

    def test_get_document_set_count(self, sample_library_with_sets):
        """Test get_document_set_count returns correct count."""
        # Arrange
        library = sample_library_with_sets

        # Act
        count = library.get_document_set_count()

        # Assert
        assert count == 3


class TestDocumentLibraryAssetContract:
    """Tests for the Asset contract, the library_id alias and dict serialization."""

    def test_library_id_setter_updates_asset_id(self, sample_library_domain):
        """Assigning library_id changes asset_id, and library_id reads back the new value."""
        sample_library_domain.library_id = "replacement-id"

        assert sample_library_domain.asset_id == "replacement-id"
        assert sample_library_domain.library_id == "replacement-id"

    def test_asset_contract_identifiers(self, sample_library_domain):
        """The config key, collection name and asset type identify document libraries."""
        assert DocumentLibrary.get_config_key() == "documentlibrary"
        assert DocumentLibrary.get_collection_name() == "document_libraries"
        assert sample_library_domain.get_asset_type() is AssetType.DOCUMENT_LIBRARY

    def test_to_dict_from_dict_round_trip(self):
        """to_dict() writes the ID under library_id and asset_id, and from_dict() rebuilds an equal library."""
        library = DocumentLibrary(
            library_id="lib-1",
            name="Round Trip",
            description="desc",
            purpose="purpose",
            original_size=10,
            final_size=5,
            tags=["alpha"],
            created_by="alice",
            href="https://example.org/lib",
            document_set_ids=["set-1"],
        )

        data = library.to_dict()
        restored = DocumentLibrary.from_dict(data=data)

        assert data["library_id"] == data["asset_id"] == "lib-1"
        assert restored.to_dict() == data

    def test_from_dict_falls_back_to_asset_id(self):
        """from_dict() takes the ID from asset_id when library_id is absent and defaults the list fields."""
        restored = DocumentLibrary.from_dict(data={"asset_id": "lib-2", "name": "Only Asset Id"})

        assert restored.library_id == "lib-2"
        assert restored.tags == []
        assert restored.document_set_ids == []


class TestDocumentLibraryFieldValidation:
    """Tests for validate() on each optional field, including length and size boundaries."""

    @pytest.mark.parametrize(
        ("field_name", "value"),
        [
            ("purpose", "p" * DocumentLibraryConstants.MAX_PURPOSE_LENGTH),
            ("original_size", 0),
            ("original_size", DocumentLibraryConstants.MAX_SAFE_INTEGER),
            ("final_size", 0),
            ("final_size", DocumentLibraryConstants.MAX_SAFE_INTEGER),
            ("created_by", "u" * DocumentLibraryConstants.MAX_CREATED_BY_LENGTH),
            ("href", "h" * DocumentLibraryConstants.MIN_HREF_LENGTH),
            ("href", "h" * DocumentLibraryConstants.MAX_HREF_LENGTH),
            ("tags", ["alpha", "beta"]),
        ],
        ids=[
            "purpose-at-max",
            "original_size-zero",
            "original_size-at-max",
            "final_size-zero",
            "final_size-at-max",
            "created_by-at-max",
            "href-at-min",
            "href-at-max",
            "tags-strings",
        ],
    )
    def test_create_accepts_value_within_limits(self, field_name: str, value: Any):
        """create() keeps a value that lies on the allowed boundary of its field."""
        library = DocumentLibrary.create(name="Valid Library", **{field_name: value})

        assert getattr(library, field_name) == value

    @pytest.mark.parametrize(
        ("field_name", "value", "message"),
        [
            (
                "purpose",
                "p" * (DocumentLibraryConstants.MAX_PURPOSE_LENGTH + 1),
                f"Field 'purpose' must not exceed {DocumentLibraryConstants.MAX_PURPOSE_LENGTH} characters",
            ),
            ("original_size", -1, "Field 'original_size' must be a non-negative integer"),
            (
                "original_size",
                DocumentLibraryConstants.MAX_SAFE_INTEGER + 1,
                f"Field 'original_size' must not exceed {DocumentLibraryConstants.MAX_SAFE_INTEGER}",
            ),
            ("final_size", -1, "Field 'final_size' must be a non-negative integer"),
            (
                "final_size",
                DocumentLibraryConstants.MAX_SAFE_INTEGER + 1,
                f"Field 'final_size' must not exceed {DocumentLibraryConstants.MAX_SAFE_INTEGER}",
            ),
            (
                "created_by",
                "u" * (DocumentLibraryConstants.MAX_CREATED_BY_LENGTH + 1),
                f"Field 'created_by' must not exceed {DocumentLibraryConstants.MAX_CREATED_BY_LENGTH} characters",
            ),
            (
                "href",
                "h" * (DocumentLibraryConstants.MIN_HREF_LENGTH - 1),
                HREF_LENGTH_MESSAGE,
            ),
            (
                "href",
                "h" * (DocumentLibraryConstants.MAX_HREF_LENGTH + 1),
                HREF_LENGTH_MESSAGE,
            ),
        ],
        ids=[
            "purpose-above-max",
            "original_size-negative",
            "original_size-above-max",
            "final_size-negative",
            "final_size-above-max",
            "created_by-above-max",
            "href-below-min",
            "href-above-max",
        ],
    )
    def test_create_rejects_value_outside_limits(self, field_name: str, value: Any, message: str):
        """create() raises a 400 invalid-data error naming the field when a value is outside its limits."""
        with pytest.raises(DocpipeException, match=re.escape(message)) as exc_info:
            DocumentLibrary.create(name="Valid Library", **{field_name: value})

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA

    @pytest.mark.parametrize(
        ("field_name", "value", "message"),
        [
            ("asset_id", "", "Field 'library_id' must be a non-empty string"),
            ("asset_id", 123, "Field 'library_id' must be a non-empty string"),
            ("name", "1Library", "Field 'name' must start with an alphabetic character"),
            ("name", "Bad-Name", "Field 'name' can only contain letters, digits, spaces, and underscores"),
            ("description", 123, "Field 'description' must be a string"),
            ("purpose", 123, "Field 'purpose' must be a string"),
            ("original_size", "10", "Field 'original_size' must be a non-negative integer"),
            ("final_size", "10", "Field 'final_size' must be a non-negative integer"),
            ("tags", "alpha,beta", "Field 'tags' must be a list"),
            ("tags", ["alpha", 1], "Field 'tags' - all tags must be strings"),
            ("created_by", 123, "Field 'created_by' must be a string"),
            ("href", 123, "Field 'href' must be a string"),
            ("document_set_ids", "set-1", "Field 'document_set_ids' must be a list"),
            (
                "document_set_ids",
                ["set-1", ""],
                "Field 'document_set_ids' - all document set IDs must be non-empty strings",
            ),
            (
                "document_set_ids",
                ["set-1", 7],
                "Field 'document_set_ids' - all document set IDs must be non-empty strings",
            ),
        ],
        ids=[
            "library_id-empty",
            "library_id-not-string",
            "name-starts-with-digit",
            "name-with-hyphen",
            "description-not-string",
            "purpose-not-string",
            "original_size-not-int",
            "final_size-not-int",
            "tags-not-list",
            "tags-non-string-item",
            "created_by-not-string",
            "href-not-string",
            "document_set_ids-not-list",
            "document_set_ids-empty-item",
            "document_set_ids-non-string-item",
        ],
    )
    def test_validate_rejects_invalid_field_value(
        self, sample_library_domain, field_name: str, value: Any, message: str
    ):
        """validate() raises a 400 invalid-data error naming the field that holds an invalid value."""
        setattr(sample_library_domain, field_name, value)

        with pytest.raises(DocpipeException, match=re.escape(message)) as exc_info:
            sample_library_domain.validate()

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA

    def test_validate_accepts_non_empty_document_set_ids(self):
        """validate() passes for a library whose document_set_ids are all non-empty strings."""
        library = DocumentLibrary(library_id="lib-1", name="Valid Library", document_set_ids=["set-1", "set-2"])

        library.validate()

        assert library.document_set_ids == ["set-1", "set-2"]


class TestDocumentLibraryAddDocumentSetValidation:
    """Tests for the document_set_id guard of add_document_set()."""

    def test_add_empty_document_set_id_raises_and_leaves_library_unchanged(self, sample_library_with_sets):
        """An empty document_set_id raises a 400 invalid-data error and no ID is appended."""
        before = list(sample_library_with_sets.document_set_ids)

        with pytest.raises(
            DocpipeException, match=re.escape("Field 'document_set_id' must be a non-empty string")
        ) as exc_info:
            sample_library_with_sets.add_document_set(document_set_id="")

        assert exc_info.value.status_code == 400
        assert exc_info.value.error_code == ErrorCode.DOCUMENT_LIBRARY_INVALID_DATA
        assert sample_library_with_sets.document_set_ids == before
