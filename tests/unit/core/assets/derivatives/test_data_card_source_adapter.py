# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""DataCardSourceAdapter tests over the real services and local repositories."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.derivatives.adapters.data_card_source_adapter import DataCardSourceAdapter
from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.models.derivative import AclState
from docpipe.core.assets.document_libraries.application.services.document_library_service import DocumentLibraryService
from docpipe.core.assets.document_libraries.domain.models.document_library import DocumentLibrary
from docpipe.core.assets.document_sets.application.services.data_card_service import DataCardService
from docpipe.core.assets.document_sets.application.services.document_set_service import DocumentSetService
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode


@pytest.fixture
def set_repository(tmp_path: Path) -> LocalAssetRepository[DocumentSet]:
    return LocalAssetRepository[DocumentSet](asset_type=DocumentSet, storage_path=str(tmp_path / "sets"))


@pytest.fixture
def library_service(tmp_path: Path) -> DocumentLibraryService:
    repository = LocalAssetRepository[DocumentLibrary](asset_type=DocumentLibrary, storage_path=str(tmp_path / "libs"))
    return DocumentLibraryService(repository=repository)


@pytest.fixture
def adapter(
    set_repository: LocalAssetRepository[DocumentSet], library_service: DocumentLibraryService
) -> DataCardSourceAdapter:
    return DataCardSourceAdapter(
        data_card_service=DataCardService(repository=set_repository),
        document_set_service=DocumentSetService(
            metadata_repository=set_repository, data_store=MagicMock(), attachment_repository=MagicMock()
        ),
        document_library_service=library_service,
    )


def test_reads_card_timestamp_and_library_order(
    adapter: DataCardSourceAdapter,
    set_repository: LocalAssetRepository[DocumentSet],
    library_service: DocumentLibraryService,
) -> None:
    saved = set_repository.save(
        asset=DocumentSet(asset_id="set-1", name="First", data_card=DataCard(purpose="Contracts"))
    )
    library = library_service.create_library(name="Library")
    library_service.add_document_sets_bulk(library_id=library.library_id, document_set_ids=["set-2", "set-1"])

    card = adapter.get_card(document_set_id="set-1")

    assert card.purpose == "Contracts"
    assert adapter.get_name(document_set_id="set-1") == "First"
    assert adapter.get_updated_at(document_set_id="set-1") == saved.updated_at
    assert adapter.list_document_set_ids(library_id=library.library_id) == ["set-2", "set-1"]


def test_set_without_a_card_is_empty_and_protected(
    adapter: DataCardSourceAdapter, set_repository: LocalAssetRepository[DocumentSet]
) -> None:
    set_repository.save(asset=DocumentSet(asset_id="set-1", name="First", data_card=None))

    result = DerivativeQueryService(source=adapter).get_for_document_set(document_set_id="set-1")

    assert result.vector_stores == []
    assert (result.acl_state, result.acl_protected) == (AclState.UNKNOWN, True)


def test_user_metadata_does_not_reach_the_derivatives(
    adapter: DataCardSourceAdapter, set_repository: LocalAssetRepository[DocumentSet]
) -> None:
    forged = [{"provider": "milvus", "path": "forged"}]
    set_repository.save(
        asset=DocumentSet(
            asset_id="set-1", name="First", metadata={"derivatives": forged, "retrieval_derivatives": forged}
        )
    )

    result = DerivativeQueryService(source=adapter).get_for_document_set(document_set_id="set-1")

    assert result.vector_stores == []


def test_deleted_set_is_left_out_with_the_real_services(
    adapter: DataCardSourceAdapter,
    set_repository: LocalAssetRepository[DocumentSet],
    library_service: DocumentLibraryService,
) -> None:
    for asset_id in ("set-1", "set-2"):
        set_repository.save(asset=DocumentSet(asset_id=asset_id, name=asset_id))
    library = library_service.create_library(name="Library")
    library_service.add_document_sets_bulk(library_id=library.library_id, document_set_ids=["set-1", "set-2"])
    set_repository.delete(asset_id="set-1")

    results = DerivativeQueryService(source=adapter).list_for_library(library_id=library.library_id)

    assert [item.document_set_id for item in results] == ["set-2"]


def test_missing_ids_raise_404(adapter: DataCardSourceAdapter) -> None:
    with pytest.raises(DocpipeException) as set_error:
        adapter.get_updated_at(document_set_id="missing")
    with pytest.raises(DocpipeException) as library_error:
        adapter.list_document_set_ids(library_id="missing")

    assert (set_error.value.status_code, set_error.value.error_code) == (404, ErrorCode.DOCUMENT_SET_NOT_FOUND)
    assert (library_error.value.status_code, library_error.value.error_code) == (
        404,
        ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND,
    )
