# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Lookup and error-path tests for PostgresAssetRepository (no database needed).

The engine and connection are ``create_autospec`` doubles of the SQLAlchemy
classes; statements are compiled with the PostgreSQL dialect to check the SQL.

Coverage:
- find_by_name: found row, driver errors wrapped as DocpipeException
- exists_by_name: True / False from the name lookup
- find_by_id / find_by_name / list_all: a DocpipeException raised while
  deserialising a stored row passes through unwrapped
- update: empty asset_id rejected before the database, driver errors wrapped
"""

import re
from typing import Any
from unittest.mock import create_autospec

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection, CursorResult, Engine
from sqlalchemy.exc import OperationalError

from docpipe.core.assets.common.adapters.repositories.postgres_asset_repository import PostgresAssetRepository
from docpipe.core.assets.document_sets.domain.models.document_set import DocumentSet
from docpipe.exceptions.docpipe_exceptions import AssetInvalidDataException, DocpipeException

_STORED_ROW_ERROR = "Stored document set has no valid name"


class _StrictDocumentSet(DocumentSet):
    """Document set type whose deserialiser rejects every stored row."""

    @classmethod
    def from_dict(cls, *, data: dict[str, Any]) -> "_StrictDocumentSet":
        """Raise AssetInvalidDataException as a validating deserialiser would."""
        raise AssetInvalidDataException(_STORED_ROW_ERROR, field_name="name")


@pytest.fixture
def connection():
    """Autospec of a SQLAlchemy connection."""
    return create_autospec(Connection, instance=True)


@pytest.fixture
def engine(connection):
    """Autospec of a SQLAlchemy engine whose connect() and begin() yield ``connection``."""
    engine = create_autospec(Engine, instance=True)
    engine.connect.return_value.__enter__.return_value = connection
    engine.begin.return_value.__enter__.return_value = connection
    return engine


@pytest.fixture
def repo(engine):
    """Document set repository over the engine double, without schema bootstrap."""
    return PostgresAssetRepository(asset_type=DocumentSet, engine=engine, ensure_schema=False)


@pytest.fixture
def strict_repo(engine):
    """Repository whose asset type fails to deserialise stored rows."""
    return PostgresAssetRepository(asset_type=_StrictDocumentSet, engine=engine, ensure_schema=False)


def _result(*, first: Any = None, scalar_one_or_none: Any = None, scalars_all: list[Any] | None = None) -> Any:
    """Autospec of a cursor result returning the given values."""
    result = create_autospec(CursorResult, instance=True)
    result.first.return_value = first
    result.scalar_one_or_none.return_value = scalar_one_or_none
    result.scalars.return_value.all.return_value = scalars_all or []
    return result


def _compiled_statement(*, connection: Any) -> Any:
    """Return the last statement run on the connection, compiled for PostgreSQL."""
    statement = connection.execute.call_args.args[0]
    return statement.compile(dialect=postgresql.dialect())


def _driver_error() -> OperationalError:
    """Return the error SQLAlchemy raises when the server is unreachable."""
    return OperationalError("SELECT ...", {}, Exception("server closed the connection"))


class TestFindByName:
    """find_by_name and exists_by_name."""

    def test_returns_the_stored_asset(self, repo, connection):
        """A stored row is deserialised into an equal asset of the repository type."""
        stored = DocumentSet(name="alpha", description="quarterly reports")
        connection.execute.return_value = _result(scalar_one_or_none=stored.to_dict())

        found = repo.find_by_name(name="alpha")

        assert isinstance(found, DocumentSet)
        assert found.to_dict() == stored.to_dict()
        compiled = _compiled_statement(connection=connection)
        assert "FROM docpipe_assets.asset_records" in str(compiled)
        assert compiled.params == {"collection_1": "document_sets", "name_1": "alpha"}

    def test_driver_errors_are_wrapped(self, repo, engine):
        """A driver error becomes a DocpipeException (500) naming the lookup, with the error as cause."""
        error = _driver_error()
        engine.connect.side_effect = error

        with pytest.raises(DocpipeException, match=re.escape("Failed to retrieve DocumentSet by name")) as exc_info:
            repo.find_by_name(name="alpha")

        assert exc_info.value.status_code == 500
        assert exc_info.value.__cause__ is error

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [(DocumentSet(name="alpha").to_dict(), True), (None, False)],
        ids=["found", "missing"],
    )
    def test_exists_by_name_reports_whether_the_name_is_stored(self, repo, connection, stored, expected):
        """exists_by_name is True exactly when the name lookup finds a row."""
        connection.execute.return_value = _result(scalar_one_or_none=stored)

        assert repo.exists_by_name(name="alpha") is expected


class TestStoredRowErrors:
    """A DocpipeException from the asset type's from_dict() reaches the caller unwrapped."""

    def test_find_by_id(self, strict_repo, connection):
        """find_by_id re-raises the deserialiser's AssetInvalidDataException as is."""
        connection.execute.return_value = _result(scalar_one_or_none={"name": ""})

        with pytest.raises(AssetInvalidDataException, match=re.escape(_STORED_ROW_ERROR)) as exc_info:
            strict_repo.find_by_id(asset_id="set-1")

        assert exc_info.value.__cause__ is None

    def test_find_by_name(self, strict_repo, connection):
        """find_by_name re-raises the deserialiser's AssetInvalidDataException as is."""
        connection.execute.return_value = _result(scalar_one_or_none={"name": ""})

        with pytest.raises(AssetInvalidDataException, match=re.escape(_STORED_ROW_ERROR)) as exc_info:
            strict_repo.find_by_name(name="alpha")

        assert exc_info.value.__cause__ is None

    def test_list_all(self, strict_repo, connection):
        """list_all re-raises the deserialiser's AssetInvalidDataException as is."""
        connection.execute.return_value = _result(scalars_all=[{"name": ""}])

        with pytest.raises(AssetInvalidDataException, match=re.escape(_STORED_ROW_ERROR)) as exc_info:
            strict_repo.list_all()

        assert exc_info.value.__cause__ is None


class TestUpdateErrors:
    """update() input check and driver error mapping."""

    @pytest.mark.parametrize("asset_id", ["", None])
    def test_requires_asset_id(self, repo, engine, asset_id):
        """An asset without asset_id is rejected before a transaction is opened."""
        asset = DocumentSet(name="alpha")
        asset.asset_id = asset_id

        with pytest.raises(AssetInvalidDataException, match=re.escape("DocumentSet asset_id cannot be None")):
            repo.update(asset=asset)

        engine.begin.assert_not_called()

    def test_driver_errors_are_wrapped(self, repo, engine):
        """A non-integrity driver error becomes a DocpipeException (500) with the error as cause."""
        error = _driver_error()
        engine.begin.side_effect = error

        with pytest.raises(DocpipeException, match=re.escape("Failed to update DocumentSet")) as exc_info:
            repo.update(asset=DocumentSet(name="alpha"))

        assert exc_info.value.status_code == 500
        assert exc_info.value.__cause__ is error
