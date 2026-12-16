# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Persistence of the data card with its document set in the DuckDB and local repositories."""

import json
from pathlib import Path

import pytest

from docpipe.core.assets.common.adapters.repositories.duckdb_asset_repository import DuckDBAssetRepository
from docpipe.core.assets.common.adapters.repositories.local_asset_repository import LocalAssetRepository
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.storage import StorageFactory

_FIXTURE = Path(__file__).parent / "fixtures" / "enterprise_data_card.json"


def _card() -> DataCard:
    return DataCard.from_dict(data=json.loads(_FIXTURE.read_text(encoding="utf-8")))


@pytest.fixture
def duckdb_repo(tmp_path: Path) -> DuckDBAssetRepository[DocumentSet]:
    database_path = str(tmp_path / "test.db")
    key_value_storage = StorageFactory.create_key_value_storage(storage_type="duckdb", database_path=database_path)
    repo = DuckDBAssetRepository(
        asset_type=DocumentSet, key_value_storage=key_value_storage, database_path=database_path
    )
    repo._collection = "document_sets"
    return repo


@pytest.fixture
def local_repo(tmp_path: Path) -> LocalAssetRepository[DocumentSet]:
    return LocalAssetRepository(asset_type=DocumentSet, storage_path=str(tmp_path / "document_sets"))


@pytest.fixture(params=["duckdb_repo", "local_repo"])
def repo(request: pytest.FixtureRequest):
    return request.getfixturevalue(request.param)


def test_data_card_survives_reload(repo) -> None:
    saved = repo.save(asset=DocumentSet(asset_id="set-1", name="Carded", data_card=_card()))

    loaded = repo.find_by_id(asset_id=saved.asset_id)

    assert loaded is not None
    assert loaded.data_card == _card()


def test_set_without_card_reloads_with_none(repo) -> None:
    repo.save(asset=DocumentSet(asset_id="set-2", name="Plain"))

    loaded = repo.find_by_id(asset_id="set-2")

    assert loaded is not None
    assert loaded.data_card is None


def test_description_update_keeps_card(repo) -> None:
    saved = repo.save(asset=DocumentSet(asset_id="set-3", name="Described", data_card=_card()))
    saved.description = "New description"

    repo.update(asset=saved)
    loaded = repo.find_by_id(asset_id="set-3")

    assert loaded is not None
    assert loaded.description == "New description"
    assert loaded.data_card == _card()


def test_deleting_the_set_removes_the_card(repo) -> None:
    repo.save(asset=DocumentSet(asset_id="set-4", name="Doomed", data_card=_card()))

    assert repo.delete(asset_id="set-4") is True

    assert repo.find_by_id(asset_id="set-4") is None
