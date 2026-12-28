# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SingleStoreBatchProcessor with the client mocked."""

import json
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
import singlestoredb

from docpipe.core.operators.vectordb.adapters.outbound.singlestore.batch_processor import (
    SingleStoreBatchProcessor,
)
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import SingleStoreClient
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode

_CONNECT = "docpipe.core.operators.vectordb.adapters.outbound.singlestore.client.singlestoredb.connect"

MAPPINGS = [
    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
    {"feature_name": "id", "mapped_column_name": "document_id"},
    {"feature_name": "name", "mapped_column_name": "document_name"},
    {"feature_name": "content", "mapped_column_name": "text"},
    {"feature_name": "page_count", "mapped_column_name": "pages"},
    {"feature_name": "meta", "mapped_column_name": "metadata"},
    {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_col"},
    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
]
FEATURES: dict[str, Any] = {
    "page_count": {"type": "integer"},
    "meta": {"type": "object"},
    "embeddings": {"type": "vector"},
    "hidden": {"type": "text", "available_for_vector_db": False},
}
ROW: dict[str, Any] = {
    "id": "file-1",
    "name": "a.pdf",
    "content": "hello",
    "page_count": 3,
    "meta": {"k": "v"},
    "embeddings": [0.5, 0.25],
}


def _processor(*, client: MagicMock | None = None, **overrides: Any) -> SingleStoreBatchProcessor:
    """Build a batch processor over a mocked client."""
    kwargs: dict[str, Any] = {
        "client": client or MagicMock(),
        "table_name": "chunks",
        "feature_mappings": MAPPINGS,
        "available_features": FEATURES,
        "batch_size": 2,
    }
    kwargs.update(overrides)
    return SingleStoreBatchProcessor(**kwargs)


def _error() -> DocpipeException:
    return DocpipeException(message="boom hunter2", status_code=500, error_code=ErrorCode.OPERATOR_EXECUTION_FAILED)


class TestPrepareRow:
    """Conversion of one chunk row."""

    def test_columns_are_pk_identity_then_mapped(self) -> None:
        """The column order is stable and free of duplicates and the sparse column."""
        assert _processor().columns == [
            "pk",
            "document_id",
            "document_name",
            "text",
            "pages",
            "metadata",
            "vector_embeddings",
        ]

    def test_values(self) -> None:
        """Scalar, JSON, and vector values are converted for the driver."""
        row = _processor().prepare_row(chunk_pk="pk-1", row_data=ROW)
        assert row["pk"] == "pk-1"
        assert row["document_id"] == "file-1"
        assert row["document_name"] == "a.pdf"
        assert row["text"] == "hello"
        assert row["pages"] == 3
        assert json.loads(row["metadata"]) == {"k": "v"}
        assert json.loads(row["vector_embeddings"]) == [0.5, 0.25]

    def test_document_id_falls_back_to_hash_then_pk(self) -> None:
        """Without an id the document hash identifies the file, and without either the chunk key does."""
        processor = _processor()
        assert processor.prepare_row(chunk_pk="pk-1", row_data={"doc_id_hash": "h"})["document_id"] == "h"
        assert processor.prepare_row(chunk_pk="pk-1", row_data={})["document_id"] == "pk-1"

    def test_document_id_falls_back_to_the_configured_doc_id_column(self) -> None:
        """A custom doc_id_column identifies the file when the row has no id."""
        processor = _processor(doc_id_column="my_hash")
        assert processor.prepare_row(chunk_pk="pk-1", row_data={"my_hash": "h2"})["document_id"] == "h2"
        assert processor.prepare_row(chunk_pk="pk-1", row_data={"doc_id_hash": "h"})["document_id"] == "pk-1"

    def test_identity_defaults_apply_without_mappings(self) -> None:
        """The identity columns are filled even when the mapping list omits them."""
        processor = _processor(feature_mappings=[{"feature_name": "embeddings", "mapped_column_name": "vec"}])
        row = processor.prepare_row(chunk_pk="pk-1", row_data=ROW)
        assert row["document_id"] == "file-1"
        assert row["document_name"] == "a.pdf"

    def test_cased_identity_column_mappings_are_canonicalized(self) -> None:
        """Mapping to DOCUMENT_NAME or DOCUMENT_ID writes to canonical identity columns and is flattened."""
        mappings = [
            {"feature_name": "doc_id_hash", "mapped_column_name": "PK"},
            {"feature_name": "id", "mapped_column_name": "DOCUMENT_ID"},
            {"feature_name": "name", "mapped_column_name": "DOCUMENT_NAME"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ]
        processor = _processor(feature_mappings=mappings)
        assert processor.columns == ["pk", "document_id", "document_name", "vector_embeddings"]
        row = processor.prepare_row(chunk_pk="pk-1", row_data={"id": "f-1", "name": "my_doc.pdf", "embeddings": [0.1]})
        assert row["document_id"] == "f-1"
        assert row["document_name"] == "my_doc.pdf"
        flattened = processor._flatten(rows=[row])
        assert flattened[0] == "pk-1"
        assert flattened[1] == "f-1"
        assert flattened[2] == "my_doc.pdf"

    def test_missing_values_stay_null(self) -> None:
        """A feature absent from the row writes NULL."""
        row = _processor().prepare_row(chunk_pk="pk-1", row_data={"id": "f", "embeddings": [1.0]})
        assert row["text"] is None
        assert row["pages"] is None

    def test_numpy_vector_is_converted(self) -> None:
        """Numpy arrays are accepted as vectors."""
        row = _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "embeddings": np.array([1.0, 2.0])})
        assert json.loads(row["vector_embeddings"]) == [1.0, 2.0]

    def test_bytes_are_not_written(self) -> None:
        """Packed binary vectors are never stored."""
        row = _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "embeddings": b"\x01"})
        assert row["vector_embeddings"] is None

    def test_sparse_and_unavailable_features_are_not_written(self) -> None:
        """The sparse feature and features not available for the vector DB are skipped."""
        processor = _processor(
            feature_mappings=[*MAPPINGS, {"feature_name": "hidden", "mapped_column_name": "hidden_col"}]
        )
        assert "sparse_col" not in processor.columns
        assert "hidden_col" not in processor.columns

    def test_json_string_passes_through_and_plain_string_is_encoded(self) -> None:
        """A JSON column accepts valid JSON text unchanged and encodes other text as a JSON string."""
        processor = _processor()
        valid = processor.prepare_row(chunk_pk="p", row_data={"id": "f", "meta": '{"a": 1}'})
        plain = processor.prepare_row(chunk_pk="p", row_data={"id": "f", "meta": "not json"})
        assert valid["metadata"] == '{"a": 1}'
        assert json.loads(plain["metadata"]) == "not json"

    def test_non_text_value_in_text_column_is_stringified(self) -> None:
        """Numbers written to text features are converted to strings."""
        row = _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "content": 12})
        assert row["text"] == "12"

    def test_invalid_vector_raises(self) -> None:
        """A scalar in a vector feature cannot be stored."""
        with pytest.raises(TypeError):
            _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "embeddings": 1.0})


class TestValueSafety:
    """Values that the database would reject or silently alter."""

    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_finite_vector_value_is_rejected(self, bad: float) -> None:
        """NaN and Infinity are not valid JSON, so a vector holding them cannot be stored."""
        with pytest.raises(ValueError):
            _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "embeddings": [0.5, bad]})

    def test_non_finite_json_value_is_rejected(self) -> None:
        """NaN inside a JSON feature is rejected rather than serialized as invalid JSON."""
        with pytest.raises(ValueError):
            _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "meta": {"score": float("nan")}})

    def test_json_string_with_nan_is_stored_as_a_json_string(self) -> None:
        """A string that only Python parses as JSON ("NaN") is quoted into a valid JSON string."""
        row = _processor().prepare_row(chunk_pk="p", row_data={"id": "f", "meta": "NaN"})
        assert json.loads(row["metadata"]) == "NaN"

    def test_non_finite_row_is_reported_without_failing_others(self) -> None:
        """A row with NaN becomes a failed item and the other rows are kept."""
        bad = {**ROW, "embeddings": [float("nan")]}
        batches, failed = _processor().create_batches(documents=[("pk-1", ROW), ("pk-nan", bad)])
        assert sum(len(b) for b in batches) == 1
        assert [item["index"]["_id"] for item in failed] == ["pk-nan"]

    def test_document_id_and_name_are_cut_to_the_column_length(self) -> None:
        """Values longer than the VARCHAR(255) identity columns are truncated."""
        row = _processor().prepare_row(chunk_pk="p", row_data={"id": "i" * 300, "name": "n" * 300})
        assert row["document_id"] == "i" * 255
        assert row["document_name"] == "n" * 255

    def test_lookups_use_the_cut_values(self) -> None:
        """Stale-chunk and name lookups match what prepare_row stored, and results map back to the requested id."""
        long_id = "i" * 300
        client = MagicMock()
        client.fetch_all.return_value = [("i" * 255, "pk-1")]
        processor = _processor(client=client)
        assert processor.get_chunk_ids_for_documents(file_ids=[long_id]) == {long_id: ["pk-1"]}
        assert client.fetch_all.call_args.kwargs["params"] == ["i" * 255]
        client.fetch_all.return_value = [("n" * 255,)]
        processor.query_by_doc_names(doc_names=["n" * 300], fields=["document_name"])
        assert client.fetch_all.call_args.kwargs["params"] == ["n" * 255]


class TestCreateBatches:
    """Batching and preparation failures."""

    def test_batches_respect_batch_size(self) -> None:
        """Five rows with batch_size 2 form three batches."""
        batches, failed = _processor().create_batches(documents=[(f"pk-{i}", ROW) for i in range(5)])
        assert [len(b) for b in batches] == [2, 2, 1]
        assert failed == []

    def test_unpreparable_document_is_reported_without_failing_others(self) -> None:
        """A bad row becomes a failed item and the rest are kept."""
        bad = {**ROW, "embeddings": 1.0}
        batches, failed = _processor().create_batches(documents=[("pk-1", ROW), ("pk-bad", bad), ("pk-2", ROW)])
        assert sum(len(b) for b in batches) == 2
        assert [item["index"]["_id"] for item in failed] == ["pk-bad"]
        assert "reason" in failed[0]["index"]["error"]

    def test_empty_input(self) -> None:
        """No documents give no batches."""
        assert _processor().create_batches(documents=[]) == ([], [])


class TestProcessBatches:
    """Upsert statements and failure isolation."""

    def test_upsert_statement_and_parameters(self) -> None:
        """One multi-row INSERT ... ON DUPLICATE KEY UPDATE carries every row's values as parameters."""
        client = MagicMock()
        processor = _processor(client=client)
        batches, _ = processor.create_batches(documents=[("pk-1", ROW), ("pk-2", ROW)])
        success, failed = processor.process_batches(batches=batches)
        assert (success, failed) == (2, [])
        client.execute.assert_called_once()
        sql = client.execute.call_args.kwargs["sql"]
        params = client.execute.call_args.kwargs["params"]
        assert sql.startswith("INSERT INTO `chunks` (`pk`, `document_id`")
        assert sql.count("(%s, %s, %s, %s, %s, %s, %s)") == 2
        assert "ON DUPLICATE KEY UPDATE `document_id` = VALUES(`document_id`)" in sql
        assert "`pk` = VALUES" not in sql
        assert len(params) == 14
        assert params[0] == "pk-1"
        assert params[7] == "pk-2"

    def test_failed_batch_is_retried_per_row(self) -> None:
        """Only the rows the server rejects are reported."""
        client = MagicMock()

        def execute(*, sql: str, params: list[Any] | None = None) -> int:
            if params and "pk-bad" in params:
                raise _error()
            return 1

        client.execute.side_effect = execute
        processor = _processor(client=client)
        batches, _ = processor.create_batches(documents=[("pk-1", ROW), ("pk-bad", ROW)])
        success, failed = processor.process_batches(batches=batches)
        assert success == 1
        assert [item["index"]["_id"] for item in failed] == ["pk-bad"]

    def test_unreachable_server_stops_the_row_by_row_retry(self) -> None:
        """A 503 on a row fails the rest of the batch without a connect attempt per row."""
        client = MagicMock()
        client.execute.side_effect = DocpipeException(
            message="down", status_code=503, error_code=ErrorCode.OPERATOR_EXECUTION_FAILED
        )
        processor = _processor(client=client, batch_size=100)
        batches, _ = processor.create_batches(documents=[(f"pk-{i}", ROW) for i in range(10)])
        success, failed = processor.process_batches(batches=batches)
        assert success == 0
        assert [item["index"]["_id"] for item in failed] == [f"pk-{i}" for i in range(10)]
        assert client.execute.call_count == 2  # the batch statement, then the first row

    def test_connect_attempts_are_bounded_when_the_server_is_down(self) -> None:
        """With a real client and an unreachable server, a 100-row batch makes 2 connect attempts, not 101."""
        down = singlestoredb.exceptions.OperationalError(2003, "cannot connect")
        client = SingleStoreClient(database="docs")
        processor = _processor(client=client, batch_size=100)
        batches, _ = processor.create_batches(documents=[(f"pk-{i}", ROW) for i in range(100)])
        with patch(_CONNECT, side_effect=down) as connect:
            success, failed = processor.process_batches(batches=batches)
        assert success == 0
        assert len(failed) == 100
        assert connect.call_count == 2  # the batch statement, then the first row

    def test_failure_reasons_are_redacted(self) -> None:
        """Server errors echoing a secret are masked in failed items."""
        client = MagicMock()
        client.execute.side_effect = _error()
        processor = _processor(client=client, secrets=["hunter2"])
        batches, _ = processor.create_batches(documents=[("pk-1", ROW)])
        _, failed = processor.process_batches(batches=batches)
        assert "hunter2" not in failed[0]["index"]["error"]["reason"]


class TestDelete:
    """Deletion by primary key."""

    def test_empty_input(self) -> None:
        """Nothing to delete."""
        assert _processor().delete_documents_by_ids(chunk_pks=[]) == (0, 0)

    def test_deletes_in_chunks_of_500(self) -> None:
        """1200 keys need three statements of 500, 500, and 200 keys."""
        client = MagicMock()
        processor = _processor(client=client)
        assert processor.delete_documents_by_ids(chunk_pks=[f"pk-{i}" for i in range(1200)]) == (1200, 0)
        sizes = [len(call.kwargs["params"]) for call in client.execute.call_args_list]
        assert sizes == [500, 500, 200]
        assert "WHERE `pk` IN (" in client.execute.call_args_list[0].kwargs["sql"]

    def test_failed_chunk_is_counted_and_others_continue(self) -> None:
        """A failing statement counts its keys as failed without stopping the rest."""
        client = MagicMock()
        client.execute.side_effect = [_error(), 1]
        processor = _processor(client=client)
        assert processor.delete_documents_by_ids(chunk_pks=[f"pk-{i}" for i in range(600)]) == (100, 500)


class TestQueries:
    """Count and lookups."""

    def test_document_count(self) -> None:
        """COUNT(*) is returned as an int."""
        client = MagicMock()
        client.fetch_all.return_value = [(7,)]
        assert _processor(client=client).get_document_count() == 7

    def test_chunk_ids_are_grouped_by_document_and_batched(self) -> None:
        """Lookups of 600 ids need two statements and results are keyed by document id."""
        client = MagicMock()
        client.fetch_all.side_effect = [[("f1", "pk-1"), ("f1", "pk-2")], [("f550", "pk-9")]]
        ids = [f"f{i}" for i in range(600)]
        result = _processor(client=client).get_chunk_ids_for_documents(file_ids=ids)
        assert [len(c.kwargs["params"]) for c in client.fetch_all.call_args_list] == [500, 100]
        assert result["f1"] == ["pk-1", "pk-2"]
        assert result["f550"] == ["pk-9"]
        assert result["f2"] == []

    def test_chunk_ids_query_filters_on_document_id(self) -> None:
        """The lookup reads pk by document_id."""
        client = MagicMock()
        client.fetch_all.return_value = []
        _processor(client=client).get_chunk_ids_for_documents(file_ids=["f1"])
        sql = client.fetch_all.call_args.kwargs["sql"]
        assert sql.startswith("SELECT `document_id`, `pk` FROM `chunks` WHERE `document_id` IN (")

    def test_query_by_doc_names_returns_dicts(self) -> None:
        """Rows are returned as dicts of the requested fields."""
        client = MagicMock()
        client.fetch_all.return_value = [("a.pdf", "f1")]
        result = _processor(client=client).query_by_doc_names(
            doc_names=["a.pdf"], fields=["document_name", "document_id"]
        )
        assert result == [{"document_name": "a.pdf", "document_id": "f1"}]
        assert "WHERE `document_name` IN (%s)" in client.fetch_all.call_args.kwargs["sql"]

    def test_query_by_doc_names_defaults_to_scalar_columns(self) -> None:
        """Without fields every column except vectors is selected."""
        client = MagicMock()
        client.fetch_all.return_value = []
        _processor(client=client).query_by_doc_names(doc_names=["a.pdf"])
        sql = client.fetch_all.call_args.kwargs["sql"]
        assert "`text`" in sql
        assert "vector_embeddings" not in sql

    def test_query_by_doc_names_rejects_unsafe_field(self) -> None:
        """Field names are quoted into SQL, so only identifiers are accepted."""
        with pytest.raises(DocpipeException):
            _processor().query_by_doc_names(doc_names=["a"], fields=["x`; DROP TABLE t; --"])

    def test_query_by_doc_names_empty(self) -> None:
        """No names give no query."""
        client = MagicMock()
        assert _processor(client=client).query_by_doc_names(doc_names=[]) == []
        client.fetch_all.assert_not_called()
