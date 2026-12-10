# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for OpenSearchAdapter flow-validation hooks and delegation to its index manager."""

import re
from collections.abc import Iterator
from unittest.mock import MagicMock, create_autospec, patch

import pyarrow as pa
import pytest
from opensearchpy import OpenSearch
from opensearchpy.client.indices import IndicesClient

from docpipe.core.operators.vectordb.adapters.outbound.opensearch.adapter import OpenSearchAdapter
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class TestValidateVectorFeatureTypes:
    """validate_vector_feature_types rejects binary vector features, which OpenSearch cannot index."""

    @staticmethod
    def _validate(*, feature_types: dict[str, str | None]) -> None:
        # The hook does not read instance state, so a mock instance avoids opening a connection.
        OpenSearchAdapter.validate_vector_feature_types(MagicMock(), feature_types=feature_types)

    def test_rejects_binary_vector_feature(self) -> None:
        with pytest.raises(DocpipeException, match=r"Binary vector features are not supported.*embeddings"):
            self._validate(feature_types={"embeddings": "vector_binary", "content": "string"})

    def test_accepts_dense_vector_feature(self) -> None:
        self._validate(feature_types={"embeddings": "vector", "content": "string"})

    def test_accepts_untyped_features(self) -> None:
        self._validate(feature_types={"embeddings": None})


@pytest.fixture
def opensearch_client() -> MagicMock:
    """In-process fake of the low-level OpenSearch client with an index API that reports no existing index."""
    client = MagicMock(spec=OpenSearch)
    client.indices = create_autospec(IndicesClient, instance=True)
    client.indices.exists.return_value = False
    return client


@pytest.fixture
def adapter(opensearch_client: MagicMock) -> Iterator[OpenSearchAdapter]:
    """OpenSearchAdapter whose connection manager hands out the fake client instead of connecting."""
    with patch(f"{OpenSearchAdapter.__module__}.OpenSearchClient", autospec=True) as client_manager_cls:
        client_manager_cls.return_value.get_client.return_value = opensearch_client
        yield OpenSearchAdapter(
            index_name="docs",
            available_features={"embeddings": {"available_for_vector_db": True, "type": "vector"}},
            feature_mappings=[{"feature_name": "embeddings", "mapped_column_name": "vec"}],
        )


class TestCreateIndex:
    """create_index builds the index through the index manager with the runtime vector dimensions."""

    def test_creates_missing_index_with_runtime_dimension(
        self, *, adapter: OpenSearchAdapter, opensearch_client: MagicMock
    ) -> None:
        """A missing index is created once, with the mapped vector field sized to the given dimension."""
        adapter.create_index(dimension_mapping={"embeddings": 8})

        opensearch_client.indices.create.assert_called_once()
        create_kwargs = opensearch_client.indices.create.call_args.kwargs
        assert create_kwargs["index"] == "docs"
        vector_field = create_kwargs["body"]["mappings"]["properties"]["vec"]
        assert vector_field["type"] == "knn_vector"
        assert vector_field["dimension"] == 8


class TestDetectVectorDimension:
    """detect_vector_dimension requires a column name and reads the dimension from that column."""

    def test_missing_column_name_raises(self, adapter: OpenSearchAdapter) -> None:
        """Calling without column_name raises ValueError naming the required parameter."""
        table = pa.table({"embeddings": [[0.1, 0.2, 0.3]]})

        with pytest.raises(ValueError, match=re.escape("column_name parameter is required")):
            adapter.detect_vector_dimension(table=table)

    def test_returns_dimension_of_named_column(self, adapter: OpenSearchAdapter) -> None:
        """The dimension of the first vector in the named column is returned."""
        table = pa.table({"embeddings": [[0.1, 0.2, 0.3]], "other": [[0.1, 0.2]]})

        assert adapter.detect_vector_dimension(table=table, column_name="embeddings") == 3
