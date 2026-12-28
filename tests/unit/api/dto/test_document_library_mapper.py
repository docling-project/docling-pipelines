# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DocumentLibraryMapper conversions between DTOs and the domain model.

Covers:
- create_request_to_domain(): prototype fields copied onto a new domain library
- create_request_to_domain(): missing tags and library_id default to [] and a generated UUID
- domain_to_response(): domain fields copied onto the response DTO
- domain_to_response_with_document_sets(): document_set_ids exposed as document_sets
- create_document_sets_retrieved_response(): document set dicts mapped field by field
- document_set_ids_to_retrieved(): one ID-only entry per document set ID, in order
"""

from typing import Any
from uuid import UUID

from docpipe.api.dto.document_library_dto import DocumentLibraryPrototype, DocumentLibraryWithDocumentSets
from docpipe.api.dto.document_library_mapper import DocumentLibraryMapper
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary

LIBRARY_ID = "11111111-1111-1111-1111-111111111111"
PROJECT_ID = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
SET_ID_A = "aaaaaaaa-0000-0000-0000-000000000001"
SET_ID_B = "bbbbbbbb-0000-0000-0000-000000000002"
PROJECT_ID = "cccccccc-0000-0000-0000-000000000003"


class TestCreateRequestToDomain:
    """Tests for DocumentLibraryMapper.create_request_to_domain()."""

    def test_copies_all_prototype_fields(self):
        """Every prototype field is copied onto the domain library, which starts without document sets."""
        dto = DocumentLibraryPrototype(
            library_id=LIBRARY_ID,
            name="Research Papers",
            description="Academic research collection",
            purpose="Research",
            original_size=4096,
            final_size=2048,
            tags=["research", "papers"],
            container_id=PROJECT_ID,
        )

        domain = DocumentLibraryMapper.create_request_to_domain(dto=dto)

        assert isinstance(domain, DocumentLibrary)
        assert domain.library_id == LIBRARY_ID
        assert domain.name == "Research Papers"
        assert domain.description == "Academic research collection"
        assert domain.purpose == "Research"
        assert domain.original_size == 4096
        assert domain.final_size == 2048
        assert domain.tags == ["research", "papers"]
        assert domain.document_set_ids == []
        assert domain.container_id == PROJECT_ID

    def test_defaults_tags_and_generates_library_id(self):
        """A prototype without tags or library_id maps to empty tags and a generated UUID library_id."""
        dto = DocumentLibraryPrototype(name="Minimal Library")

        domain = DocumentLibraryMapper.create_request_to_domain(dto=dto)

        assert domain.tags == []
        assert str(UUID(domain.library_id)) == domain.library_id


class TestDomainToResponse:
    """Tests for DocumentLibraryMapper.domain_to_response()."""

    def test_maps_all_fields(self):
        """Every domain field, including created_by, href and document_set_ids, appears on the response."""
        domain = DocumentLibrary(
            library_id=LIBRARY_ID,
            name="Research Papers",
            purpose="Research",
            tags=["research"],
            created_by="alice",
            href="https://example.org/library",
            document_set_ids=[SET_ID_A],
            container_id=PROJECT_ID,
        )

        response = DocumentLibraryMapper.domain_to_response(domain=domain)

        assert response.model_dump() == {
            "library_id": LIBRARY_ID,
            "name": "Research Papers",
            "description": None,
            "purpose": "Research",
            "original_size": None,
            "final_size": None,
            "tags": ["research"],
            "created_by": "alice",
            "href": "https://example.org/library",
            "document_set_ids": [SET_ID_A],
            "container_id": PROJECT_ID,
        }


class TestDomainToResponseWithDocumentSets:
    """Tests for DocumentLibraryMapper.domain_to_response_with_document_sets()."""

    def test_maps_fields_and_document_sets(self):
        """The response carries the library fields and lists the document set IDs under document_sets."""
        domain = DocumentLibrary(
            library_id=LIBRARY_ID,
            name="Research Papers",
            description="Academic research collection",
            purpose="Research",
            original_size=4096,
            final_size=2048,
            tags=["research"],
            created_by="alice",
            href="https://example.org/library",
            document_set_ids=[SET_ID_A, SET_ID_B],
        )

        response = DocumentLibraryMapper.domain_to_response_with_document_sets(domain=domain)

        assert isinstance(response, DocumentLibraryWithDocumentSets)
        assert response.library_id == LIBRARY_ID
        assert response.name == "Research Papers"
        assert response.description == "Academic research collection"
        assert response.purpose == "Research"
        assert response.original_size == 4096
        assert response.final_size == 2048
        assert response.tags == ["research"]
        assert response.created_by == "alice"
        assert response.href == "https://example.org/library"
        assert response.document_sets == [SET_ID_A, SET_ID_B]


class TestDocumentSetIdsToRetrieved:
    """Tests for DocumentLibraryMapper.document_set_ids_to_retrieved()."""

    def test_builds_one_id_only_entry_per_id(self):
        """Each ID becomes an entry with only id set (tags empty, other fields None), in input order."""
        result = DocumentLibraryMapper.document_set_ids_to_retrieved(document_set_ids=[SET_ID_A, SET_ID_B])

        assert [entry.id for entry in result.document_sets] == [SET_ID_A, SET_ID_B]
        for entry in result.document_sets:
            assert entry.model_dump(exclude={"id"}) == {
                "name": None,
                "container_id": None,
                "container_type": None,
                "description": None,
                "documents": None,
                "tags": [],
                "propagate_source_acls": None,
                "is_derivative_available": None,
            }

    def test_empty_id_list_yields_no_entries(self):
        """An empty ID list produces a response with no document sets."""
        result = DocumentLibraryMapper.document_set_ids_to_retrieved(document_set_ids=[])

        assert result.document_sets == []


class TestCreateDocumentSetsRetrievedResponse:
    """Tests for DocumentLibraryMapper.create_document_sets_retrieved_response()."""

    def test_maps_document_set_dicts(self):
        """Each dict becomes an entry with its values; a dict without tags maps to empty tags."""
        document_sets: list[dict[str, Any]] = [
            {
                "id": SET_ID_A,
                "name": "Contracts",
                "container_id": PROJECT_ID,
                "container_type": "project",
                "description": "Signed contracts",
                "tags": ["legal"],
                "propagate_source_acls": True,
                "is_derivative_available": False,
            },
            {"id": SET_ID_B},
        ]

        result = DocumentLibraryMapper.create_document_sets_retrieved_response(document_sets=document_sets)

        first, second = result.document_sets
        assert first.model_dump() == {
            "id": SET_ID_A,
            "name": "Contracts",
            "container_id": PROJECT_ID,
            "container_type": "project",
            "description": "Signed contracts",
            "documents": None,
            "tags": ["legal"],
            "propagate_source_acls": True,
            "is_derivative_available": False,
        }
        assert second.id == SET_ID_B
        assert second.name is None
        assert second.tags == []
