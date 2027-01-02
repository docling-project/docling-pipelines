# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for record mapping, writes, lookup, deletion and queries."""

from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import numpy as np
import pytest

from docpipe.exceptions.docpipe_exceptions import DocpipeException

from .conftest import FEATURES, MAPPINGS, Store, chunks
from .fakes import ChromaAuthError, FakeServer, InternalError, InvalidArgumentError, NotFoundError, RateLimitError


def _reasons(failures: list[dict[str, Any]]) -> dict[str, str]:
    return {item["index"]["_id"]: item["index"]["error"]["reason"] for item in failures}


# --- Record mapping ---


def test_record_mapping(server: FakeServer, make_store: Callable[..., Store]) -> None:
    mappings = [
        *MAPPINGS,
        {"feature_name": "bbox", "mapped_column_name": "boxes"},
        {"feature_name": "pages", "mapped_column_name": "pages"},
        {"feature_name": "mixed", "mapped_column_name": "mixed"},
        {"feature_name": "empty", "mapped_column_name": "empty"},
    ]
    store = make_store(mappings=mappings)
    store.prepare()
    documents = chunks(count=1, bbox=[{"l": 1}], pages=[1, 2], mixed=[1, "a"], empty=[])
    assert store.write(documents) == (1, [])

    pk, record = next(iter(server.collections["docs"].records.items()))
    metadata = record["metadata"]
    assert pk == f"{metadata.pop('docpipe_file_key')}_chunk_0"
    assert record["document"] == "text 0"
    assert metadata == {
        "document_id": "a.pdf",
        "document_name": "a.pdf",
        "boxes": '[{"l": 1}]',
        "pages": [1, 2],
        "mixed": '[1, "a"]',
    }


def test_chunk_id_fits_chroma_cloud(server: FakeServer) -> None:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import chunk_pk

    pk = chunk_pk(file_id="x" * 5000, chunk_index=99999)
    assert len(pk.encode()) <= 128


def test_reingest_clears_a_removed_value(server: FakeServer, ready_store: Store) -> None:
    ready_store.write(chunks(count=1))
    ready_store.write(chunks(count=1, name=None))
    (record,) = server.collections["docs"].records.values()
    assert "document_name" not in record["metadata"]


def test_text_is_stored_without_a_mapping(server: FakeServer, ready_store: Store) -> None:
    assert not any(entry["feature_name"] == "content" for entry in MAPPINGS)
    ready_store.write(chunks(count=1))
    (record,) = server.collections["docs"].records.values()
    assert record["document"] == "text 0"
    assert "text 0" not in record["metadata"].values()


def test_excluding_the_text_clears_what_an_earlier_run_stored(
    server: FakeServer, make_store: Callable[..., Store], ready_store: Store
) -> None:
    ready_store.write(chunks(count=1))
    features = {**FEATURES, "content": {"type": "string", "available_for_vector_db": False}}
    make_store(features=features).prepare().write(chunks(count=1))
    (record,) = server.collections["docs"].records.values()
    assert record["document"] == ""


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (float("nan"), None),
        (2**70, str(2**70)),
        (True, True),
        ({"a": 1}, '{"a": 1}'),
        ([1, 2.5], "[1, 2.5]"),
        ([1.0, float("nan")], "[1.0, null]"),
        ({"a": [float("inf"), {"b": np.float32(0.5)}]}, '{"a": [null, {"b": 0.5}]}'),
        ([2**70, 1], f"[{2**70}, 1]"),
        ([np.int64(1), 2], [1, 2]),
        ([True, False], [True, False]),
        ([True, 1], "[true, 1]"),
        (["a", None], '["a", null]'),
        ((), None),
        ("", ""),
        (np.float64("inf"), None),
        (date(2026, 1, 2), "2026-01-02"),
        ({1: date(2026, 1, 2)}, '{"1": "2026-01-02"}'),
    ],
)
def test_metadata_values(server: FakeServer, value: Any, expected: Any) -> None:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.batch_processor import to_metadata_value

    assert to_metadata_value(value) == expected


# --- Batches ---


def test_batches_respect_the_server_limit(server: FakeServer, make_store: Callable[..., Store]) -> None:
    server.max_batch_size = 166
    store = make_store(batch_size=1000)
    store.prepare()
    assert store.write(chunks(count=400)) == (400, [])
    assert server.requests("upsert") == [166, 166, 68]


def test_cloud_batches_hold_at_most_300(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(connection_type="cloud", api_key="k", batch_size=1000)
    store.prepare()
    store.write(chunks(count=700))
    assert server.requests("upsert") == [300, 300, 100]


def test_lists_count_towards_the_size_limit(server: FakeServer, make_store: Callable[..., Store]) -> None:
    mappings = [*MAPPINGS, {"feature_name": "tags", "mapped_column_name": "tags"}]
    store = make_store(mappings=mappings).prepare()
    assert store.write(chunks(count=3, tags=["a" * 1_000_000] * 5)) == (3, [])
    assert server.requests("upsert") == [1, 1, 1]


def test_batches_respect_the_size_limit(server: FakeServer, ready_store: Store) -> None:
    text = "é" * (1536 * 1024)  # 3 MB in UTF-8
    assert ready_store.write(chunks(count=5, content=text)) == (5, [])
    assert server.requests("upsert") == [2, 2, 1]


def test_duplicate_ids_write_the_last_and_count_both(server: FakeServer, ready_store: Store) -> None:
    first, second = chunks(count=1), chunks(count=1, content="newer")
    assert ready_store.write(first + second) == (2, [])
    (record,) = server.collections["docs"].records.values()
    assert record["document"] == "newer"


@pytest.mark.parametrize(
    ("values", "expected"), [({}, [400]), ({"connection_type": "cloud", "api_key": "k"}, [300, 100])]
)
def test_server_without_a_limit(
    server: FakeServer, make_store: Callable[..., Store], values: dict[str, Any], expected: list[int]
) -> None:
    store = make_store(batch_size=1000, **values).prepare()
    server.reported_batch_size = -1
    assert store.write(chunks(count=400)) == (400, [])
    assert server.requests("upsert") == expected


def test_records_are_prepared_one_batch_at_a_time(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(batch_size=10).prepare()
    prepared: list[str] = []
    original = store.processor._prepare_record

    def prepare(*, pk: str, row: dict[str, Any]) -> Any:
        prepared.append(pk)
        return original(pk=pk, row=row)

    store.processor._prepare_record = prepare
    seen: list[int] = []
    server.on_upsert = lambda ids: seen.append(len(prepared))
    store.write(chunks(count=30))
    assert seen == [11, 21, 30]


def test_nothing_to_write(server: FakeServer, ready_store: Store) -> None:
    assert ready_store.write([]) == (0, [])
    assert server.requests("upsert") == []


def test_writing_needs_a_collection(server: FakeServer, make_store: Callable[..., Store]) -> None:
    with pytest.raises(DocpipeException, match="does not exist"):
        make_store().write(chunks())


# --- Failures ---


@pytest.mark.parametrize("vector", [None, "text", [], [0.1, float("nan"), 0.3], [0.1, 0.2], [[0.1, 0.2, 0.3]]])
def test_bad_vector_fails_only_its_record(server: FakeServer, ready_store: Store, vector: Any) -> None:
    documents = chunks()
    documents[1][1]["embeddings"] = vector
    succeeded, failures = ready_store.write(documents)
    assert succeeded == 2
    assert list(_reasons(failures)) == [documents[1][0]]
    assert server.requests("upsert") == [2]


def test_one_rejected_record_is_isolated(server: FakeServer, ready_store: Store) -> None:
    documents = chunks(count=200)
    bad = documents[137][0]

    def reject(ids: list[str]) -> None:
        if bad in ids:
            raise InvalidArgumentError("document too large")

    server.on_upsert = reject
    succeeded, failures = ready_store.write(documents)
    assert succeeded == 199
    assert "document too large" in _reasons(failures)[bad]
    assert len(server.requests("upsert")) <= 17


def test_writing_stops_when_everything_is_rejected(server: FakeServer, ready_store: Store) -> None:
    def reject(ids: list[str]) -> None:
        raise InvalidArgumentError("no")

    server.on_upsert = reject
    succeeded, failures = ready_store.write(chunks(count=5000))
    assert (succeeded, len(failures)) == (0, 5000)
    assert len(server.requests("upsert")) <= 210


def test_temporary_failure_is_retried_without_splitting(server: FakeServer, ready_store: Store) -> None:
    failures = iter([RateLimitError("slow down"), httpx.ReadTimeout("slow")])

    def fail_twice(ids: list[str]) -> None:
        if error := next(failures, None):
            raise error

    server.on_upsert = fail_twice
    assert ready_store.write(chunks(count=10)) == (10, [])
    assert server.requests("upsert") == [10, 10, 10]


@pytest.mark.parametrize(
    ("error", "attempts"),
    [(httpx.ConnectError("gone"), 3), (ChromaAuthError("denied"), 1), (NotFoundError("deleted"), 1)],
)
def test_persistent_failure_stops_the_run(
    server: FakeServer, make_store: Callable[..., Store], error: Exception, attempts: int
) -> None:
    store = make_store(batch_size=10)
    store.prepare()
    documents = chunks(count=100)

    def fail_after_first(ids: list[str]) -> None:
        if documents[0][0] not in ids:
            raise error

    server.on_upsert = fail_after_first
    succeeded, failures = store.write(documents)
    assert (succeeded, len(failures)) == (10, 90)
    assert server.requests("upsert") == [10] * (1 + attempts)


def test_server_error_fails_one_batch_only(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(batch_size=10)
    store.prepare()
    documents = chunks(count=30)

    def fail_second(ids: list[str]) -> None:
        if documents[10][0] in ids:
            raise InternalError("oops")

    server.on_upsert = fail_second
    succeeded, failures = store.write(documents)
    assert (succeeded, len(failures)) == (20, 10)


def test_reasons_are_redacted(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(auth_type="token", api_key="s3cret")
    store.prepare()

    def reject(ids: list[str]) -> None:
        raise InvalidArgumentError("bad token s3cret")

    server.on_upsert = reject
    _, failures = store.write(chunks(count=1))
    assert "s3cret" not in str(failures)


# --- Lookup, deletion and queries ---


def test_lookup_uses_one_request_for_many_documents(server: FakeServer, ready_store: Store) -> None:
    files = [f"{number}.pdf" for number in range(100)]
    for file_id in files:
        ready_store.write(chunks(file_id=file_id, count=2))
    server.calls.clear()
    found = ready_store.processor.get_chunk_ids_for_documents(file_ids=[*files, "unknown.pdf"][:100])
    assert {file_id: len(pks) for file_id, pks in found.items()} == dict.fromkeys(files, 2)
    assert len(server.requests("get")) == 1


def test_lookup_pages_through_results(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(connection_type="cloud", api_key="k")
    store.prepare()
    store.write(chunks(count=650))
    assert len(store.processor.get_chunk_ids_for_documents(file_ids=["a.pdf"])["a.pdf"]) == 650
    assert server.requests("get") == [300, 300, 300]


def test_lookup_finds_rows_stored_without_chunks(server: FakeServer, ready_store: Store) -> None:
    row = {"id": "a.pdf", "name": "a.pdf", "content": "text", "embeddings": [0.1, 0.2, 0.3]}
    ready_store.write([("dochash", row), ("orphan", {**row, "id": None})])
    assert ready_store.processor.get_chunk_ids_for_documents(file_ids=["a.pdf", "orphan"]) == {
        "a.pdf": {"dochash"},
        "orphan": {"orphan"},
    }


def test_lookup_ignores_foreign_records_and_missing_collections(
    server: FakeServer, make_store: Callable[..., Store]
) -> None:
    assert make_store().processor.get_chunk_ids_for_documents(file_ids=["a.pdf"]) == {}
    collection = server.add_collection(name="docs", configuration={"hnsw": {"space": "cosine"}})
    collection.records["foreign"] = {"metadata": {"document_id": "a.pdf"}, "document": "x"}
    assert make_store().processor.get_chunk_ids_for_documents(file_ids=["a.pdf"]) == {}


def test_lookup_failure_is_raised_after_retries(server: FakeServer, ready_store: Store) -> None:
    def fail() -> None:
        raise httpx.ReadTimeout("slow")

    server.on_get = fail
    with pytest.raises(DocpipeException) as error:
        ready_store.processor.get_chunk_ids_for_documents(file_ids=["a.pdf"])
    assert error.value.status_code == 503
    assert len(server.requests("get")) == 3


def test_reading_nothing_sends_no_request(server: FakeServer, make_store: Callable[..., Store]) -> None:
    processor = make_store().processor
    connected = list(server.calls)
    assert processor.get_chunk_ids_for_documents(file_ids=[]) == {}
    assert processor.query_by_doc_names(doc_names=[]) == []
    assert server.calls == connected


def test_delete(server: FakeServer, make_store: Callable[..., Store]) -> None:
    store = make_store(batch_size=10)
    assert store.processor.delete_documents_by_ids(pks=["x"]) == (0, 0)  # no collection yet
    store.prepare()
    documents = chunks(count=25)
    store.write(documents)
    assert store.processor.delete_documents_by_ids(pks=[pk for pk, _ in documents[6:]]) == (19, 0)
    assert server.requests("delete") == [10, 9]
    assert store.processor.get_document_count() == 6


@pytest.mark.parametrize(
    ("error", "message", "requests"),
    [
        (InternalError("oops"), "10 of 25 records were not deleted", 3),  # the other groups are still attempted
        (ChromaAuthError("no"), "25 of 25 records were not deleted", 1),
        (httpx.ConnectError("gone"), "25 of 25 records were not deleted", 3),  # three attempts of the first group
    ],
)
def test_delete_failure_is_raised(
    server: FakeServer, make_store: Callable[..., Store], error: Exception, message: str, requests: int
) -> None:
    store = make_store(batch_size=10).prepare()
    documents = chunks(count=25)
    store.write(documents)

    def fail_first(ids: list[str]) -> None:
        if documents[0][0] in ids:
            raise error

    server.on_delete = fail_first
    with pytest.raises(DocpipeException, match=message):
        store.processor.delete_documents_by_ids(pks=[pk for pk, _ in documents])
    assert len(server.requests("delete")) == requests


def test_query_by_document_name(server: FakeServer, ready_store: Store) -> None:
    ready_store.write(chunks(count=2) + chunks(file_id="b.pdf"))
    rows = ready_store.processor.query_by_doc_names(doc_names=["a.pdf"])
    assert [row["document"] for row in rows] == ["text 0", "text 1"]
    assert "docpipe_file_key" not in rows[0]
    (first, *_) = ready_store.processor.query_by_doc_names(doc_names=["b.pdf"], fields=["document"])
    assert first == {"document": "text 0"}


def test_query_by_document_name_uses_the_mapped_column(server: FakeServer, make_store: Callable[..., Store]) -> None:
    mappings = [entry for entry in MAPPINGS if entry["feature_name"] != "name"]
    assert make_store().processor.query_by_doc_names(doc_names=["a.pdf"]) == []  # no collection yet
    store = make_store(mappings=[*mappings, {"feature_name": "name", "mapped_column_name": "title"}]).prepare()
    store.write(chunks(file_id="report.pdf", count=1))
    (row,) = store.processor.query_by_doc_names(doc_names=["report.pdf"])
    assert row["title"] == "report.pdf"


def test_query_by_document_name_without_a_mapping(server: FakeServer, make_store: Callable[..., Store]) -> None:
    make_store().prepare().write(chunks(count=1))
    store = make_store(mappings=[entry for entry in MAPPINGS if entry["feature_name"] != "name"])
    assert len(store.processor.query_by_doc_names(doc_names=["a.pdf"])) == 1
