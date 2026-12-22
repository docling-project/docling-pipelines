# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for DerivativeQueryService over an in-memory DataCardSourcePort."""

from datetime import UTC, datetime

import pytest

from docpipe.core.assets.derivatives.application.services.derivative_query_service import DerivativeQueryService
from docpipe.core.assets.derivatives.domain.models.derivative import AclState
from docpipe.core.assets.derivatives.domain.ports.data_card_source import DataCardSourcePort
from docpipe.core.assets.document_sets.domain.models.data_card import DataCard
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode

_T1 = datetime(2026, 1, 1, tzinfo=UTC)
_T2 = datetime(2026, 1, 2, tzinfo=UTC)

_Record = tuple[DataCard | None, datetime | None]


class FakeDataCardSource(DataCardSourcePort):
    """Serves records from dictionaries and can write one right after the first read of a set."""

    def __init__(
        self,
        *,
        records: dict[str, _Record] | None = None,
        libraries: dict[str, list[str]] | None = None,
        write_after_first_read: dict[str, _Record] | None = None,
    ) -> None:
        self._records = records or {}
        self._libraries = libraries or {}
        self._pending = write_after_first_read or {}

    def get_card(self, *, document_set_id: str) -> DataCard | None:
        return self._read(document_set_id)[0]

    def get_updated_at(self, *, document_set_id: str) -> datetime | None:
        return self._read(document_set_id)[1]

    def list_document_set_ids(self, *, library_id: str) -> list[str]:
        if library_id not in self._libraries:
            raise DocpipeException("no library", status_code=404, error_code=ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND)
        return self._libraries[library_id]

    def _read(self, document_set_id: str) -> _Record:
        if document_set_id not in self._records:
            raise DocpipeException("no set", status_code=404, error_code=ErrorCode.DOCUMENT_SET_NOT_FOUND)
        record = self._records[document_set_id]
        if document_set_id in self._pending:
            self._records[document_set_id] = self._pending.pop(document_set_id)
        return record


class BrokenCardSource(FakeDataCardSource):
    def get_card(self, *, document_set_id: str) -> DataCard | None:
        raise DocpipeException("storage down", status_code=500, error_code=ErrorCode.DOCUMENT_SET_STORAGE_ERROR)


def test_library_order_ids_and_timestamps_are_kept() -> None:
    source = FakeDataCardSource(
        records={"a": (DataCard(purpose="A"), _T1), "b": (DataCard(purpose="B"), _T2), "c": (None, None)},
        libraries={"lib": ["b", "c", "a"]},
    )

    results = DerivativeQueryService(source=source).list_for_library(library_id="lib")

    assert [(item.document_set_id, item.updated_at, item.purpose) for item in results] == [
        ("b", _T2, "B"),
        ("c", None, None),
        ("a", _T1, "A"),
    ]


def test_set_without_a_card_is_empty_and_protected() -> None:
    source = FakeDataCardSource(records={"a": (None, _T1)})

    result = DerivativeQueryService(source=source).get_for_document_set(document_set_id="a")

    assert result.vector_stores == []
    assert (result.acl_state, result.acl_protected) == (AclState.UNKNOWN, True)


def test_timestamp_is_not_newer_than_the_card_when_a_write_lands_between_reads() -> None:
    source = FakeDataCardSource(
        records={"a": (DataCard(purpose="old"), _T1)},
        write_after_first_read={"a": (DataCard(purpose="new"), _T2)},
    )

    result = DerivativeQueryService(source=source).get_for_document_set(document_set_id="a")

    assert (result.purpose, result.updated_at) == ("new", _T1)


def test_deleted_set_is_left_out_of_its_library() -> None:
    source = FakeDataCardSource(records={"a": (None, _T1), "c": (None, _T2)}, libraries={"lib": ["a", "deleted", "c"]})

    results = DerivativeQueryService(source=source).list_for_library(library_id="lib")

    assert [item.document_set_id for item in results] == ["a", "c"]


def test_other_errors_are_not_swallowed_for_a_library() -> None:
    source = BrokenCardSource(records={"a": (None, _T1)}, libraries={"lib": ["a"]})

    with pytest.raises(DocpipeException, match="storage down"):
        DerivativeQueryService(source=source).list_for_library(library_id="lib")


def test_unknown_document_set_raises_404() -> None:
    with pytest.raises(DocpipeException) as error:
        DerivativeQueryService(source=FakeDataCardSource()).get_for_document_set(document_set_id="missing")

    assert (error.value.status_code, error.value.error_code) == (404, ErrorCode.DOCUMENT_SET_NOT_FOUND)


def test_unknown_library_raises_404() -> None:
    with pytest.raises(DocpipeException) as error:
        DerivativeQueryService(source=FakeDataCardSource()).list_for_library(library_id="missing")

    assert (error.value.status_code, error.value.error_code) == (404, ErrorCode.DOCUMENT_LIBRARY_NOT_FOUND)
