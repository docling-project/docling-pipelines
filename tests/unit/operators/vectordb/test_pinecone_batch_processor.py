# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeBatchProcessor."""

import hashlib
import logging
from unittest.mock import MagicMock

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.batch_processor import PineconeBatchProcessor
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import (
    METADATA_MAX_BYTES,
    QUERY_TOP_K_MAX,
    UPSERT_REQUEST_MAX_BYTES,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


def _make_processor(
    *,
    mock_index: MagicMock,
    spec_type: str = "serverless",
    namespace: str = "ns1",
    batch_size: int = 100,
    feature_mappings: list[dict[str, str]] | None = None,
) -> PineconeBatchProcessor:
    client_mgr = MagicMock()
    client_mgr.get_index.return_value = mock_index
    mappings = feature_mappings or [
        {"feature_name": "id", "mapped_column_name": "document_id"},
        {"feature_name": "name", "mapped_column_name": "document_name"},
        {"feature_name": "content", "mapped_column_name": "text"},
        {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        {"feature_name": "extra", "mapped_column_name": "extra"},
    ]
    available_features = {
        "id": {"type": "text"},
        "name": {"type": "text"},
        "content": {"type": "text"},
        "embeddings": {"type": "vector"},
        "extra": {"type": "dict"},
    }
    return PineconeBatchProcessor(
        client_manager=client_mgr,
        index_name="my-idx",
        namespace=namespace,
        spec_type=spec_type,
        batch_size=batch_size,
        available_features=available_features,
        feature_mappings=mappings,
        embeddings_column="embeddings",
        secrets=["pcsk_secret"],
    )


class TestPineconeBatchProcessor:
    """Tests for PineconeBatchProcessor."""

    def test_prepare_document_strips_none_and_serializes_nested(self) -> None:
        proc = _make_processor(mock_index=MagicMock())
        meta, vec = proc.prepare_document(
            row_data={
                "id": "doc1",
                "name": None,
                "content": "hello",
                "embeddings": [0.1, 0.2, 0.3],
                "extra": {"a": 1, "b": [2, 3]},
            }
        )
        assert "document_name" not in meta
        assert meta["document_id"] == "doc1"
        assert meta["text"] == "hello"
        assert meta["extra"] == '{"a":1,"b":[2,3]}'
        assert vec == [0.1, 0.2, 0.3]

    def test_over_40kb_metadata_rejects_only_that_chunk(self) -> None:
        mock_index = MagicMock()
        proc = _make_processor(mock_index=mock_index)
        big_text = "x" * (METADATA_MAX_BYTES + 500)
        docs = [
            ("pk_bad", {"id": "doc1", "content": big_text, "embeddings": [0.1, 0.2]}),
            ("pk_good", {"id": "doc1", "content": "ok", "embeddings": [0.3, 0.4]}),
        ]
        success, failed = proc.index_documents(documents=docs)
        assert success == 1
        assert len(failed) == 1
        assert failed[0]["index"]["_id"] == "pk_bad"
        assert str(METADATA_MAX_BYTES) in failed[0]["index"]["error"]["reason"]
        mock_index.upsert.assert_called_once()
        upserted_vectors = mock_index.upsert.call_args.kwargs["vectors"]
        assert [v["id"] for v in upserted_vectors] == ["pk_good"]

    def test_byte_aware_batch_splitting(self) -> None:
        mock_index = MagicMock()
        proc = _make_processor(mock_index=mock_index, batch_size=100)
        # Each chunk has ~35KB metadata -> 60 chunks would be ~2.1MB > 1.9MB limit, so must split
        chunk_text = "y" * 35_000
        docs = [(f"pk_{i}", {"id": "doc1", "content": chunk_text, "embeddings": [0.1, 0.2]}) for i in range(60)]
        success, failed = proc.index_documents(documents=docs)
        assert success == 60
        assert failed == []
        assert mock_index.upsert.call_count >= 2

    def test_upsert_failure_attributes_error_and_redacts_secret(self) -> None:
        mock_index = MagicMock()
        mock_index.upsert.side_effect = RuntimeError("Pinecone error with pcsk_secret")
        proc = _make_processor(mock_index=mock_index)
        success, failed = proc.index_documents(
            documents=[("pk_1", {"id": "doc1", "content": "hi", "embeddings": [0.1, 0.2]})]
        )
        assert success == 0
        assert len(failed) == 1
        assert failed[0]["index"]["_id"] == "pk_1"
        assert "pcsk_secret" not in failed[0]["index"]["error"]["reason"]
        assert "***" in failed[0]["index"]["error"]["reason"]

    def test_serverless_get_chunk_ids_uses_list_prefix(self) -> None:
        mock_index = MagicMock()
        fid = "file-123"
        expected_prefix = f"{hashlib.sha3_512(fid.encode('utf-8')).hexdigest()}_chunk_"
        mock_index.list.return_value = [[f"{expected_prefix}0", f"{expected_prefix}1"]]
        proc = _make_processor(mock_index=mock_index, spec_type="serverless", namespace="ns1")

        res = proc.get_chunk_ids_for_documents(doc_ids=[fid])
        mock_index.list.assert_called_once_with(prefix=expected_prefix, namespace="ns1")
        assert res == {fid: {f"{expected_prefix}0", f"{expected_prefix}1"}}

    def test_pod_get_chunk_ids_uses_query_with_custom_id_mapping(self, caplog: pytest.LogCaptureFixture) -> None:
        mock_index = MagicMock()
        fid = "file-abc"
        prefix = f"{hashlib.sha3_512(fid.encode('utf-8')).hexdigest()}_chunk_"
        mock_index.query.return_value = {"matches": [{"id": f"{prefix}0"}, {"id": f"{prefix}1"}]}
        proc = _make_processor(
            mock_index=mock_index,
            spec_type="pod",
            namespace="ns1",
            feature_mappings=[{"feature_name": "id", "mapped_column_name": "custom_doc_id"}],
        )

        res = proc.get_chunk_ids_for_documents(doc_ids=[fid], index_dimension=4)
        mock_index.list.assert_not_called()
        mock_index.query.assert_called_once()
        call_kw = mock_index.query.call_args.kwargs
        assert call_kw["filter"] == {"custom_doc_id": {"$in": [fid]}}
        assert call_kw["top_k"] == QUERY_TOP_K_MAX
        assert call_kw["vector"] == [1.0, 0.0, 0.0, 0.0]
        assert res == {fid: {f"{prefix}0", f"{prefix}1"}}

        # Truncation warning when 10,000 matches returned
        mock_index.query.return_value = {"matches": [{"id": f"{prefix}{i}"} for i in range(QUERY_TOP_K_MAX)]}
        with caplog.at_level(logging.WARNING):
            proc.get_chunk_ids_for_documents(doc_ids=[fid], index_dimension=4)
        assert "top_k limit" in caplog.text

    def test_delete_documents_by_ids_batches_of_500(self) -> None:
        mock_index = MagicMock()
        proc = _make_processor(mock_index=mock_index, namespace="ns1")
        ids = [f"id_{i}" for i in range(1200)]
        success, failed = proc.delete_documents_by_ids(doc_ids=ids)
        assert (success, failed) == (1200, 0)
        assert mock_index.delete.call_count == 3

    def test_get_document_count_namespace_scoped(self) -> None:
        mock_index = MagicMock()
        mock_index.describe_index_stats.return_value = {
            "total_vector_count": 999,
            "namespaces": {"ns1": {"vector_count": 42}, "other": {"vector_count": 957}},
        }
        proc = _make_processor(mock_index=mock_index, namespace="ns1")
        assert proc.get_document_count() == 42

        proc_missing = _make_processor(mock_index=mock_index, namespace="absent")
        assert proc_missing.get_document_count() == 0

    def test_query_by_doc_names_projects_fields(self) -> None:
        mock_index = MagicMock()
        mock_index.query.return_value = {
            "matches": [{"id": "pk1", "metadata": {"document_name": "a.pdf", "text": "hello", "extra": "x"}}]
        }
        proc = _make_processor(mock_index=mock_index, namespace="ns1")
        rows = proc.query_by_doc_names(doc_names=["a.pdf"], fields=["document_name", "text"], index_dimension=3)
        assert rows == [{"document_name": "a.pdf", "text": "hello"}]

    def test_prepare_document_strips_nan_inf_handles_list_str_and_filters_unavailable(self) -> None:
        client_mgr = MagicMock()
        proc = PineconeBatchProcessor(
            client_manager=client_mgr,
            index_name="my-idx",
            available_features={
                "nan_col": {"type": "float"},
                "inf_col": {"type": "float"},
                "tags": {"type": "list"},
                "mixed": {"type": "list"},
                "hidden": {"type": "text", "available_for_vector_db": False},
                "embeddings": {"type": "vector"},
            },
            feature_mappings=[
                {"feature_name": "nan_col", "mapped_column_name": "nan_col"},
                {"feature_name": "inf_col", "mapped_column_name": "inf_col"},
                {"feature_name": "tags", "mapped_column_name": "tags"},
                {"feature_name": "mixed", "mapped_column_name": "mixed"},
                {"feature_name": "hidden", "mapped_column_name": "hidden"},
                {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
            ],
            embeddings_column="embeddings",
        )
        meta, vec = proc.prepare_document(
            row_data={
                "nan_col": float("nan"),
                "inf_col": float("inf"),
                "tags": ["a", "b"],
                "mixed": ["a", 1],
                "hidden": "secret",
                "embeddings": [0.1, 0.2],
            }
        )
        assert "nan_col" not in meta
        assert "inf_col" not in meta
        assert "hidden" not in meta
        assert meta["tags"] == ["a", "b"]
        assert meta["mixed"] == '["a",1]'
        assert vec == [0.1, 0.2]

    def test_prepare_document_raises_on_multiple_dense_vector_mappings(self) -> None:
        proc = PineconeBatchProcessor(
            client_manager=MagicMock(),
            index_name="my-idx",
            available_features={
                "emb_a": {"type": "vector"},
                "emb_b": {"type": "vector"},
            },
            feature_mappings=[
                {"feature_name": "emb_a", "mapped_column_name": "vec_a"},
                {"feature_name": "emb_b", "mapped_column_name": "vec_b"},
            ],
            embeddings_column="emb_a",
        )
        with pytest.raises(DocpipeException, match="only one dense vector"):
            proc.prepare_document(row_data={"emb_a": [0.1, 0.2], "emb_b": [0.3, 0.4]})

    def test_single_vector_exceeding_request_max_bytes_rejected_per_chunk(self) -> None:
        mock_index = MagicMock()
        proc = _make_processor(mock_index=mock_index)
        # Create a single vector whose JSON representation exceeds UPSERT_REQUEST_MAX_BYTES (~1.9 MB)
        huge_vector = [0.123456789] * 180_000
        success, failed = proc.index_documents(
            documents=[("pk_huge", {"id": "doc1", "content": "ok", "embeddings": huge_vector})]
        )
        assert success == 0
        assert len(failed) == 1
        assert failed[0]["index"]["_id"] == "pk_huge"
        assert str(UPSERT_REQUEST_MAX_BYTES) in failed[0]["index"]["error"]["reason"]
        mock_index.upsert.assert_not_called()
