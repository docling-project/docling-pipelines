# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for MilvusAdapter read, delete and validation operations over a mocked pymilvus client.

The adapter is built with its real client manager, index manager and batch processor; only the pymilvus
client class is replaced, so each test checks what the adapter returns for a given server response.
"""

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pymilvus.client.types import LoadState

from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter
from docpipe.exceptions.docpipe_exceptions import DocpipeException

PYMILVUS_PATH = "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.PyMilvusClient"
COLLECTION = "docs"


@pytest.fixture
def pymilvus() -> Iterator[MagicMock]:
    """Patch the pymilvus client class; yield the instance the adapter will talk to."""
    with patch(PYMILVUS_PATH, autospec=True) as cls:
        instance = cls.return_value
        instance.list_collections.return_value = [COLLECTION]
        instance.get_load_state.return_value = {"state": LoadState.Loaded}
        yield instance


def _adapter(**extra: Any) -> MilvusAdapter:
    """Build a standalone MilvusAdapter for the test collection."""
    return MilvusAdapter(collection_name=COLLECTION, host="localhost", auth_type="standalone", **extra)


class TestReadOperations:
    """Queries and counts return what the server reports for the configured collection."""

    def test_query_by_doc_names_returns_matching_rows(self, *, pymilvus: MagicMock) -> None:
        """Rows returned by the server query are passed back unchanged."""
        rows = [{"pk": "a", "doc_name": "a.pdf"}, {"pk": "b", "doc_name": "b.pdf"}]
        pymilvus.query.return_value = rows

        assert _adapter().query_by_doc_names(["a", "b"], fields=["pk", "doc_name"]) == rows

        pymilvus.query.assert_called_once_with(
            collection_name=COLLECTION, filter="pk in ['a', 'b']", output_fields=["pk", "doc_name"]
        )

    def test_get_document_count_reads_collection_row_count(self, *, pymilvus: MagicMock) -> None:
        """The document count is the row_count of the collection statistics."""
        pymilvus.get_collection_stats.return_value = {"row_count": 7}

        assert _adapter().get_document_count() == 7

    @pytest.mark.parametrize("exists", [True, False])
    def test_index_exists_reports_server_answer(self, *, pymilvus: MagicMock, exists: bool) -> None:
        """index_exists() is True exactly when the server has the collection."""
        pymilvus.has_collection.return_value = exists

        assert _adapter().index_exists() is exists

    def test_get_chunk_ids_for_documents_groups_pks_by_file(self, *, pymilvus: MagicMock) -> None:
        """Chunk PKs found under a file's hash prefix are returned grouped by that file ID."""
        prefix = hashlib.sha3_512(b"file-1").hexdigest()
        pymilvus.query.return_value = [{"pk": f"{prefix}_c1"}, {"pk": f"{prefix}_c2"}]

        assert _adapter().get_chunk_ids_for_documents(["file-1"]) == {"file-1": {f"{prefix}_c1", f"{prefix}_c2"}}


class TestDeleteDocuments:
    """delete_documents_by_ids reports deleted and failed counts per batch."""

    def test_reports_server_delete_count(self, *, pymilvus: MagicMock) -> None:
        """The delete_count returned by the server is the success count."""
        pymilvus.delete.return_value = {"delete_count": 2}

        assert _adapter().delete_documents_by_ids(["a", "b"]) == (2, 0)

    def test_failed_batch_counts_every_id_as_failed(self, *, pymilvus: MagicMock) -> None:
        """A batch whose delete raises counts all its IDs as failed instead of raising."""
        pymilvus.delete.side_effect = RuntimeError("server gone")

        assert _adapter().delete_documents_by_ids(["a", "b", "c"]) == (0, 3)


class TestValidation:
    """Schema and feature type validation run against the real index manager."""

    def test_validate_existing_schema_rejects_dimension_mismatch(self, *, pymilvus: MagicMock) -> None:
        """An existing vector field with another dimension than the run produces fails validation."""
        pymilvus.describe_collection.return_value = {
            "fields": [{"name": "pk", "params": {}}, {"name": "embeddings", "params": {"dim": 384}}]
        }

        with pytest.raises(
            DocpipeException, match=re.escape("has existing dimension 384 but current run produced 768")
        ):
            _adapter().validate_existing_schema(dimension_mapping={"embeddings": 768})

    def test_validate_existing_schema_accepts_matching_dimension(self, *, pymilvus: MagicMock) -> None:
        """An existing vector field with the run's dimension passes validation."""
        pymilvus.describe_collection.return_value = {"fields": [{"name": "embeddings", "params": {"dim": 768}}]}

        _adapter().validate_existing_schema(dimension_mapping={"embeddings": 768})

    def test_validate_vector_feature_types_rejects_binary_feature_on_lite(
        self, *, pymilvus: MagicMock, tmp_path: Path
    ) -> None:
        """Milvus Lite rejects an upstream binary vector feature with a 400."""
        adapter = MilvusAdapter(collection_name=COLLECTION, auth_type="lite", uri=str(tmp_path / "milvus.db"))

        with pytest.raises(DocpipeException, match=re.escape("not supported by Milvus Lite")) as exc_info:
            adapter.validate_vector_feature_types(feature_types={"embeddings": "vector_binary"})

        assert exc_info.value.status_code == 400


def test_close_closes_the_pymilvus_client(*, pymilvus: MagicMock) -> None:
    """close() closes the underlying pymilvus client once."""
    adapter = _adapter()

    adapter.close()

    pymilvus.close.assert_called_once_with()


@pytest.mark.parametrize(
    ("other_content", "same_pk"),
    [("chunk text", True), ("edited chunk text", False)],
)
def test_generate_chunk_pk_changes_only_with_chunk_content(
    *, pymilvus: MagicMock, other_content: str, same_pk: bool
) -> None:
    """The primary key ignores the chunk index and changes exactly when the chunk text changes."""
    adapter = _adapter()

    first = adapter.generate_chunk_pk(file_id="file-1", chunk_index=0, chunk_content="chunk text")
    second = adapter.generate_chunk_pk(file_id="file-1", chunk_index=5, chunk_content=other_content)

    assert (first == second) is same_pk
