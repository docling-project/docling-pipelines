# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for Milvus flow-enrichment metadata built from a live collection schema.

Each test goes through VectorDBMetadataFetcher.fetch_metadata with the pymilvus client class replaced,
so the real MilvusClient, schema extraction and feature mapping resolution run.
"""

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pymilvus import DataType

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher

VB = OperatorConstants.VectorDB
PYMILVUS_PATH = "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.PyMilvusClient"
COLLECTION = "docs"


@pytest.fixture
def pymilvus() -> Iterator[MagicMock]:
    """Patch the pymilvus client class; the instance lists the test collection and has no indexes."""
    with patch(PYMILVUS_PATH, autospec=True) as cls:
        instance = cls.return_value
        instance.list_collections.return_value = [COLLECTION]
        instance.list_indexes.return_value = []
        yield instance


def _field(name: str | None, dtype: DataType, **extra: Any) -> dict[str, Any]:
    """Return a describe_collection field entry."""
    field: dict[str, Any] = {"dtype": dtype, **extra}
    if name is not None:
        field["name"] = name
    return field


def _fetch(*, operator_config: dict[str, Any], available_features: dict[str, Any]) -> dict[str, Any]:
    """Fetch Milvus metadata for the test collection on a standalone deployment."""
    config = {
        OperatorConstants.Config.PROVIDER_CONFIG: {
            "host": "localhost",
            "auth_type": "standalone",
            "collection_name": COLLECTION,
        },
        **operator_config,
    }
    return VectorDBMetadataFetcher().fetch_metadata(
        adapter_name=VB.MILVUS, operator_config=config, available_features=available_features
    )


def test_unnamed_field_is_left_out_of_the_schema(*, pymilvus: MagicMock) -> None:
    """A describe_collection field without a name does not appear in selected_resource_schema."""
    pymilvus.describe_collection.return_value = {
        "fields": [
            _field(None, DataType.VARCHAR),
            _field("pk", DataType.VARCHAR, is_primary=True),
        ]
    }

    result = _fetch(operator_config={}, available_features={})

    assert list(result[VB.SELECTED_RESOURCE_SCHEMA]) == ["pk"]


def test_live_schema_maps_each_field_kind_to_its_feature(*, pymilvus: MagicMock) -> None:
    """Without saved mappings, primary, dense, sparse and same-named fields map to their features in field order.

    A binary vector field without a binary feature and a field matching no feature are skipped.
    """
    pymilvus.describe_collection.return_value = {
        "fields": [
            _field("pk", DataType.VARCHAR, is_primary=True),
            _field("bin_vector", DataType.BINARY_VECTOR, params={"dim": 256}),
            _field("vector", DataType.FLOAT_VECTOR, params={"dim": 8}),
            _field("sparse", DataType.SPARSE_FLOAT_VECTOR),
            _field("unrelated", DataType.VARCHAR),
            _field("content", DataType.VARCHAR),
        ]
    }
    features = {
        "doc_id_hash": {"is_primary": True, "type": "string"},
        "embeddings": {"type": "vector"},
        "sparse_embeddings": {"type": "vector_sparse"},
        "content": {"type": "string"},
    }

    result = _fetch(operator_config={VB.ADD_SPARSE_VECTOR: True}, available_features=features)

    assert result[VB.FEATURE_MAPPINGS_RESPONSE] == [
        {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
        {"feature_name": "embeddings", "mapped_column_name": "vector"},
        {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse"},
        {"feature_name": "content", "mapped_column_name": "content"},
    ]


def test_live_schema_without_matches_falls_back_to_feature_defaults(*, pymilvus: MagicMock) -> None:
    """When no collection field matches a feature, the defaults derived from the features are returned."""
    pymilvus.describe_collection.return_value = {"fields": [_field("unrelated", DataType.VARCHAR)]}
    features = {
        OperatorConstants.Columns.ID: {"type": "string", OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True}
    }

    result = _fetch(operator_config={}, available_features=features)

    assert result[VB.FEATURE_MAPPINGS_RESPONSE] == [
        {"feature_name": OperatorConstants.Columns.ID, "mapped_column_name": "document_id"}
    ]
