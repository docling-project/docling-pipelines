# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for OpenSearchIndexManager."""

import json
import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock, create_autospec

import numpy as np
import pyarrow as pa
import pytest
from opensearchpy import OpenSearch
from opensearchpy.client.indices import IndicesClient
from opensearchpy.exceptions import ConflictError, RequestError

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.index_manager import (
    OpenSearchIndexManager,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException


@pytest.fixture
def mock_client():
    """Mock OpenSearch client"""
    client = MagicMock()
    client.indices.exists.return_value = False
    return client


@pytest.fixture
def basic_features():
    """Basic feature configuration"""
    return {
        "doc_id": {
            "name": "Document ID",
            "available_for_vector_db": True,
            "type": "string",
            "is_primary": True,
        },
        "content": {
            "name": "Content",
            "available_for_vector_db": True,
            "type": "string",
        },
        "embeddings": {
            "name": "Embeddings",
            "available_for_vector_db": True,
            "type": "vector",
        },
    }


@pytest.fixture
def feature_mappings():
    """Feature mappings"""
    return [
        {"feature_name": "doc_id", "mapped_column_name": "pk"},
        {"feature_name": "content", "mapped_column_name": "text"},
        {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
    ]


class TestIndexManagerInitialization:
    """Test index manager initialization"""

    def test_basic_initialization(self, mock_client):
        """Test basic initialization with default parameters"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        assert manager.client == mock_client
        assert manager.index_name == "test_index"
        assert manager.engine == "faiss"
        assert manager.algorithm == "hnsw"
        assert manager.space_type == "l2"

    def test_initialization_with_custom_parameters(self, mock_client):
        """Test initialization with custom parameters"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="custom_index",
            engine="lucene",
            algorithm="hnsw",
            space_type="cosine",
        )

        assert manager.index_name == "custom_index"
        assert manager.engine == "lucene"
        assert manager.algorithm == "hnsw"
        assert manager.space_type == "cosine"

    def test_initialization_with_features(self, mock_client, basic_features, feature_mappings):
        """Test initialization with feature configuration"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        assert manager.available_features == basic_features
        assert manager.feature_mappings == feature_mappings


class TestEngineAlgorithmValidation:
    """Test engine and algorithm validation"""

    def test_invalid_engine_raises_error(self, mock_client):
        """Test that invalid engine raises DocpipeException"""
        with pytest.raises(DocpipeException, match="Invalid engine"):
            OpenSearchIndexManager(
                client=mock_client,
                index_name="test_index",
                engine="invalid_engine",
            )

    def test_invalid_algorithm_raises_error(self, mock_client):
        """Test that invalid algorithm raises DocpipeException"""
        with pytest.raises(DocpipeException, match="Invalid algorithm"):
            OpenSearchIndexManager(
                client=mock_client,
                index_name="test_index",
                algorithm="invalid_algorithm",
            )

    def test_faiss_hnsw_compatibility(self, mock_client):
        """Test FAISS with HNSW is valid"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
        )
        assert manager.engine == "faiss"
        assert manager.algorithm == "hnsw"

    def test_faiss_ivf_compatibility(self, mock_client):
        """Test FAISS with IVF is valid"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="ivf",
        )
        assert manager.engine == "faiss"
        assert manager.algorithm == "ivf"

    def test_lucene_hnsw_compatibility(self, mock_client):
        """Test Lucene with HNSW is valid"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="lucene",
            algorithm="hnsw",
        )
        assert manager.engine == "lucene"
        assert manager.algorithm == "hnsw"

    def test_lucene_ivf_incompatibility(self, mock_client):
        """Test Lucene with IVF is invalid"""
        with pytest.raises(DocpipeException, match="not supported by engine"):
            OpenSearchIndexManager(
                client=mock_client,
                index_name="test_index",
                engine="lucene",
                algorithm="ivf",
            )

    def test_nmslib_hnsw_compatibility(self, mock_client):
        """Test NMSLIB with HNSW is valid"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="nmslib",
            algorithm="hnsw",
        )
        assert manager.engine == "nmslib"
        assert manager.algorithm == "hnsw"

    def test_jvector_hnsw_compatibility(self, mock_client):
        """Test JVector with HNSW is valid"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="jvector",
            algorithm="hnsw",
        )
        assert manager.engine == "jvector"
        assert manager.algorithm == "hnsw"


class TestEngineParameters:
    """Test engine parameter management"""

    def test_faiss_hnsw_default_parameters(self, mock_client):
        """Test FAISS HNSW default parameters"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
        )

        params = manager._get_engine_parameters()
        assert "ef_construction" in params
        assert "m" in params
        assert params["ef_construction"] == 128
        assert params["m"] == 24

    def test_faiss_ivf_default_parameters(self, mock_client):
        """Test FAISS IVF default parameters"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="ivf",
        )

        params = manager._get_engine_parameters()
        assert "nlist" in params
        assert "nprobe" in params
        assert params["nlist"] == 128
        assert params["nprobe"] == 8

    def test_lucene_hnsw_default_parameters(self, mock_client):
        """Test Lucene HNSW default parameters"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="lucene",
            algorithm="hnsw",
        )

        params = manager._get_engine_parameters()
        assert "ef_construction" in params
        assert "m" in params
        assert params["ef_construction"] == 128
        assert params["m"] == 16

    def test_custom_parameters_override_defaults(self, mock_client):
        """Test custom parameters override defaults"""
        custom_params = {"ef_construction": 256, "m": 32}
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
            engine_parameters=custom_params,
        )

        params = manager._get_engine_parameters()
        assert params["ef_construction"] == 256
        assert params["m"] == 32

    def test_partial_custom_parameters_merge(self, mock_client):
        """Test partial custom parameters merge with defaults"""
        custom_params = {"ef_construction": 256}
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
            engine_parameters=custom_params,
        )

        params = manager._get_engine_parameters()
        assert params["ef_construction"] == 256
        assert params["m"] == 24  # Default value


class TestDimensionDetection:
    """Test vector dimension detection"""

    def test_detect_dimension_from_flat_embeddings(self, mock_client):
        """Test dimension detection from flat embeddings using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        # Create table with flat embeddings
        data = {
            "doc_id": ["doc1", "doc2"],
            "embeddings": [
                np.random.rand(384).tolist(),
                np.random.rand(384).tolist(),
            ],
        }
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension == 384

    def test_detect_dimension_from_chunked_embeddings(self, mock_client):
        """Test dimension detection from chunked embeddings using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        # Create table with chunked embeddings
        data = {
            "doc_id": ["doc1", "doc2"],
            "embeddings": [
                [np.random.rand(384).tolist(), np.random.rand(384).tolist()],
                [np.random.rand(384).tolist()],
            ],
        }
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension == 384

    def test_detect_dimension_empty_table(self, mock_client):
        """Test dimension detection with empty table using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        empty_table = pa.table({"doc_id": [], "embeddings": []})

        dimension = detect_vector_dimension(table=empty_table, embeddings_column="embeddings")
        assert dimension is None

    def test_detect_dimension_missing_column(self, mock_client):
        """Test dimension detection with missing embeddings column using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        table = pa.table({"doc_id": ["doc1"], "content": ["test"]})

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension is None

    def test_detect_dimension_with_none_values(self, mock_client):
        """Test dimension detection skips None values using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        data = {
            "doc_id": ["doc1", "doc2", "doc3"],
            "embeddings": [None, None, np.random.rand(384).tolist()],
        }
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension == 384

    def test_detect_dimension_with_empty_lists(self, mock_client):
        """Test dimension detection skips empty lists using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        data = {
            "doc_id": ["doc1", "doc2"],
            "embeddings": [[], np.random.rand(384).tolist()],
        }
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension == 384

    def test_detect_dimension_malformed_data(self, mock_client):
        """Test dimension detection with malformed data using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        # Non-list value
        data = {"doc_id": ["doc1"], "embeddings": ["not a list"]}
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension is None

    def test_detect_dimension_with_different_dimensions(self, mock_client):
        """Test dimension detection uses first valid embedding using shared utility"""
        from docpipe.utils.operators.vectordb_utils import detect_vector_dimension

        # All embeddings have same dimension - should detect 384
        data = {
            "doc_id": ["doc1", "doc2", "doc3"],
            "embeddings": [
                np.random.rand(384).tolist(),
                np.random.rand(384).tolist(),
                np.random.rand(384).tolist(),
            ],
        }
        table = pa.table(data)

        dimension = detect_vector_dimension(table=table, embeddings_column="embeddings")
        assert dimension == 384


class TestIndexMapping:
    """Test index mapping creation"""

    def test_create_basic_mapping(self, mock_client, basic_features, feature_mappings):
        """Test creating basic index mapping"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        dimension_mapping = {"embeddings": 384, "vector_embeddings": 384}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)

        assert "mappings" in mapping
        assert "properties" in mapping["mappings"]

    def test_mapping_vector_field(self, mock_client, basic_features, feature_mappings):
        """Test vector field in mapping"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        dimension_mapping = {"embeddings": 384, "vector_embeddings": 384}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)
        properties = mapping["mappings"]["properties"]

        assert "vector_embeddings" in properties
        assert properties["vector_embeddings"]["type"] == "knn_vector"
        assert properties["vector_embeddings"]["dimension"] == 384
        assert properties["vector_embeddings"]["method"]["name"] == "hnsw"
        assert properties["vector_embeddings"]["method"]["engine"] == "faiss"

    def test_mapping_string_field(self, mock_client, basic_features, feature_mappings):
        """Test string field in mapping"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        dimension_mapping = {"embeddings": 384}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)
        properties = mapping["mappings"]["properties"]

        assert "text" in properties
        assert properties["text"]["type"] == "text"

    def test_mapping_metadata(self, mock_client, basic_features, feature_mappings):
        """Test metadata in mapping - now in settings"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="lucene",
            algorithm="hnsw",
            space_type="cosine",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        dimension_mapping = {"embeddings": 384}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)

        # Metadata is now stored in settings, not mappings._meta
        assert "settings" in mapping
        assert "mappings" in mapping

    def test_mapping_different_feature_types(self, mock_client):
        """Test mapping with different feature types"""
        features = {
            "text_field": {"available_for_vector_db": True, "type": "string"},
            "int_field": {"available_for_vector_db": True, "type": "int64"},
            "float_field": {"available_for_vector_db": True, "type": "float"},
            "bool_field": {"available_for_vector_db": True, "type": "boolean"},
            "object_field": {"available_for_vector_db": True, "type": "object"},
            "json_field": {"available_for_vector_db": True, "type": "json"},
            "nested_field": {"available_for_vector_db": True, "type": "nested"},
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=features,
        )

        dimension_mapping: dict[str, int] = {}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)
        properties = mapping["mappings"]["properties"]

        assert properties["text_field"]["type"] == "text"
        assert properties["int_field"]["type"] == "long"
        assert properties["float_field"]["type"] == "float"
        assert properties["bool_field"]["type"] == "boolean"
        assert properties["object_field"]["type"] == "object"
        assert properties["json_field"]["type"] == "object"
        assert properties["nested_field"]["type"] == "nested"

    def test_mapping_excludes_unavailable_features(self, mock_client):
        """Test mapping excludes features not available for vector db"""
        features = {
            "included": {"available_for_vector_db": True, "type": "string"},
            "excluded": {"available_for_vector_db": False, "type": "string"},
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=features,
        )

        dimension_mapping: dict[str, int] = {}
        mapping = manager.build_index_body(dimension_mapping=dimension_mapping)
        properties = mapping["mappings"]["properties"]

        assert "included" in properties
        assert "excluded" not in properties


class TestIndexCreation:
    """Test index creation"""

    def test_create_index_when_not_exists(self, mock_client, basic_features, feature_mappings):
        """Test creating index when it doesn't exist"""
        mock_client.indices.exists.return_value = False

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            available_features=basic_features,
            feature_mappings=feature_mappings,
        )

        dimension_mapping = {"embeddings": 384}
        manager.create_index(dimension_mapping=dimension_mapping)

        mock_client.indices.create.assert_called_once()
        call_args = mock_client.indices.create.call_args
        assert call_args[1]["index"] == "test_index"
        assert "body" in call_args[1]

    def test_create_index_with_custom_settings(self, mock_client):
        """Test creating index with custom settings"""
        mock_client.indices.exists.return_value = False
        custom_settings = {
            "index": {
                "number_of_shards": 5,
                "number_of_replicas": 2,
            }
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            index_settings=custom_settings,
        )

        dimension_mapping: dict[str, int] = {}
        manager.create_index(dimension_mapping=dimension_mapping)

        call_args = mock_client.indices.create.call_args
        body = call_args[1]["body"]
        assert body["settings"]["index"]["number_of_shards"] == 5
        assert body["settings"]["index"]["number_of_replicas"] == 2

    def test_create_index_with_default_settings(self, mock_client):
        """Test creating index with default KNN settings"""
        mock_client.indices.exists.return_value = False

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        dimension_mapping: dict[str, int] = {}
        manager.create_index(dimension_mapping=dimension_mapping)

        call_args = mock_client.indices.create.call_args
        body = call_args[1]["body"]
        assert "settings" in body
        assert body["settings"]["index"]["knn"] is True

    def test_create_index_when_exists(self, mock_client):
        """Test creating index when it already exists"""
        mock_client.indices.exists.return_value = True

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        dimension_mapping: dict[str, int] = {}
        manager.create_index(dimension_mapping=dimension_mapping)

        mock_client.indices.create.assert_not_called()


class TestIndexValidation:
    """Test index validation"""

    def test_validate_existing_index_matching(self, mock_client):
        """Test validation with matching configuration"""
        mock_client.indices.exists.return_value = True
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {
                        "engine": "faiss",
                        "algorithm": "hnsw",
                    },
                    "properties": {
                        "embeddings": {
                            "type": "knn_vector",
                            "dimension": 384,
                        }
                    },
                }
            }
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
        )

        manager.validate_existing_index(dimension_mapping={"embeddings": 384})

    def test_validate_existing_index_engine_mismatch(self, mock_client):
        """Test validation with engine mismatch"""
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {
                        "engine": "lucene",
                        "algorithm": "hnsw",
                    },
                    "properties": {
                        "embeddings": {
                            "type": "knn_vector",
                            "dimension": 384,
                        }
                    },
                }
            }
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
        )

        manager.validate_existing_index(dimension_mapping={"embeddings": 384})

    def test_validate_existing_index_dimension_mismatch(self, mock_client):
        """Test validation fails on dimension mismatch."""
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {
                        "engine": "faiss",
                        "algorithm": "hnsw",
                    },
                    "properties": {
                        "embeddings": {
                            "type": "knn_vector",
                            "dimension": 768,
                        }
                    },
                }
            }
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
            engine="faiss",
            algorithm="hnsw",
        )

        with pytest.raises(DocpipeException, match="existing dimension 768 but current run produced 384"):
            manager.validate_existing_index(dimension_mapping={"embeddings": 384})

    def test_validate_existing_index_no_metadata(self, mock_client):
        """Test validation when index has no metadata"""
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "properties": {
                        "embeddings": {
                            "type": "knn_vector",
                            "dimension": 384,
                        }
                    }
                }
            }
        }

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        manager.validate_existing_index(dimension_mapping={"embeddings": 384})

    def test_validate_existing_index_error(self, mock_client):
        """Test validation handles errors gracefully"""
        mock_client.indices.get_mapping.side_effect = Exception("API error")

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        manager.validate_existing_index(dimension_mapping={"embeddings": 384})


class TestIndexOperations:
    """Test index operations"""

    def test_index_exists_true(self, mock_client):
        """Test index_exists returns True when index exists"""
        mock_client.indices.exists.return_value = True

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        assert manager.index_exists() is True

    def test_index_exists_false(self, mock_client):
        """Test index_exists returns False when index doesn't exist"""
        mock_client.indices.exists.return_value = False

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        assert manager.index_exists() is False

    def test_index_exists_error(self, mock_client):
        """Test index_exists handles errors"""
        mock_client.indices.exists.side_effect = Exception("API error")

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        assert manager.index_exists() is False

    def test_delete_index_success(self, mock_client):
        """Test successful index deletion"""
        mock_client.indices.exists.return_value = True

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        result = manager.delete_index()

        assert result is True
        mock_client.indices.delete.assert_called_once_with(index="test_index")

    def test_delete_index_not_exists(self, mock_client):
        """Test deleting non-existent index"""
        mock_client.indices.exists.return_value = False

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        result = manager.delete_index()

        assert result is False
        mock_client.indices.delete.assert_not_called()

    def test_delete_index_error(self, mock_client):
        """Test delete index handles errors"""
        mock_client.indices.exists.return_value = True
        mock_client.indices.delete.side_effect = Exception("Delete error")

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        result = manager.delete_index()

        assert result is False

    def test_refresh_index_success(self, mock_client):
        """Test successful index refresh"""
        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        manager.refresh_index()

        mock_client.indices.refresh.assert_called_once_with(index="test_index")

    def test_refresh_index_error(self, mock_client):
        """Test refresh index handles errors"""
        mock_client.indices.refresh.side_effect = Exception("Refresh error")

        manager = OpenSearchIndexManager(
            client=mock_client,
            index_name="test_index",
        )

        # Should not raise exception
        manager.refresh_index()


class TestUpdateFeatureMappingsInIndex:
    """update_feature_mappings_in_index() writes _meta.feature_mappings via put_mapping."""

    def _manager(self, *, mock_client: MagicMock, feature_mappings: list | None = None) -> OpenSearchIndexManager:
        return OpenSearchIndexManager(
            mock_client,
            index_name="test_index",
            feature_mappings=feature_mappings,
        )

    def test_calls_put_mapping_with_correct_body(self, mock_client):
        mappings = [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ]
        manager = self._manager(mock_client=mock_client, feature_mappings=mappings)
        manager.update_feature_mappings_in_index()

        mock_client.indices.put_mapping.assert_called_once_with(
            index="test_index",
            body={OperatorConstants.VectorDB.SCHEMA_KEY_META: {"feature_mappings": mappings}},
        )

    def test_skips_put_mapping_when_feature_mappings_empty(self, mock_client):
        manager = self._manager(mock_client=mock_client, feature_mappings=[])
        manager.update_feature_mappings_in_index()
        mock_client.indices.put_mapping.assert_not_called()

    def test_skips_put_mapping_when_feature_mappings_is_none(self, mock_client):
        manager = self._manager(mock_client=mock_client, feature_mappings=None)
        manager.update_feature_mappings_in_index()
        mock_client.indices.put_mapping.assert_not_called()

    def test_does_not_raise_on_put_mapping_exception(self, mock_client):
        """put_mapping failure must be swallowed (logged as warning) — never raise."""
        mock_client.indices.put_mapping.side_effect = Exception("connection refused")
        manager = self._manager(
            mock_client=mock_client, feature_mappings=[{"feature_name": "feat", "mapped_column_name": "col"}]
        )
        manager.update_feature_mappings_in_index()  # must not raise

    def test_create_index_calls_update_on_new_index(self, mock_client):
        """create_index() calls update_feature_mappings_in_index() after creating a new index."""
        mock_client.indices.exists.return_value = False
        mock_client.indices.create.return_value = {}

        manager = self._manager(
            mock_client=mock_client,
            feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "pk"}],
        )
        manager.update_feature_mappings_in_index = MagicMock()  # type: ignore[method-assign]
        manager.create_index(dimension_mapping={})

        manager.update_feature_mappings_in_index.assert_called()

    def test_create_index_calls_update_on_existing_index(self, mock_client):
        """create_index() calls update_feature_mappings_in_index() for an already-existing index."""
        mock_client.indices.exists.return_value = True
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {"engine": "faiss", "algorithm": "hnsw"},
                    "properties": {"vector_embeddings": {"type": "knn_vector", "dimension": 384}},
                }
            }
        }

        manager = self._manager(
            mock_client=mock_client,
            feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "pk"}],
        )
        manager.update_feature_mappings_in_index = MagicMock()  # type: ignore[method-assign]
        manager.create_index(dimension_mapping={"vector_embeddings": 384})

        manager.update_feature_mappings_in_index.assert_called()


class TestOpenSearchConfig:
    """Tests for OpenSearchConfig — Literal constraints, defaults, JSON schema."""

    def setup_method(self):
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig

        self.Config = OpenSearchConfig

    # --- defaults ---

    def test_defaults(self):
        cfg = self.Config(index_name="my-index")
        assert cfg.host == "localhost"
        assert cfg.port == 9200
        assert cfg.engine == "faiss"
        assert cfg.algorithm == "hnsw"
        assert cfg.space_type == "l2"
        assert cfg.batch_size == 100
        assert cfg.use_ssl is True
        assert cfg.verify_certs is True
        assert cfg.aws_auth is False
        assert cfg.engine_parameters is None
        assert cfg.index_settings is None
        assert cfg.schema_template_path is None

    # --- index_name required ---

    def test_missing_index_name_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config()  # type: ignore[call-arg]

    # --- Literal: engine ---

    @pytest.mark.parametrize("value", ["faiss", "lucene", "nmslib", "jvector"])
    def test_engine_valid(self, value):
        cfg = self.Config(index_name="idx", engine=value)
        assert cfg.engine == value

    def test_engine_invalid_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(index_name="idx", engine="annoy")

    # --- Literal: algorithm ---

    @pytest.mark.parametrize("value", ["hnsw", "ivf"])
    def test_algorithm_valid(self, value):
        cfg = self.Config(index_name="idx", algorithm=value)
        assert cfg.algorithm == value

    def test_algorithm_invalid_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(index_name="idx", algorithm="flat")

    # --- Literal: space_type ---

    @pytest.mark.parametrize("value", ["l2", "cosine", "inner_product"])
    def test_space_type_valid(self, value):
        cfg = self.Config(index_name="idx", space_type=value)
        assert cfg.space_type == value

    def test_space_type_innerproduct_typo_rejected(self):
        """Regression: old description said 'innerproduct' — correct value is 'inner_product'."""
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(index_name="idx", space_type="innerproduct")

    def test_space_type_invalid_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(index_name="idx", space_type="dot_product")

    # --- extra fields ignored ---

    def test_extra_fields_ignored(self):
        cfg = self.Config(index_name="idx", unknown_field="value")
        assert not hasattr(cfg, "unknown_field")

    # --- valid_values surfaces in JSON schema ---

    def test_engine_enum_in_json_schema(self):
        schema = self.Config.model_json_schema()
        assert "enum" in schema["properties"]["engine"]

    def test_algorithm_enum_in_json_schema(self):
        schema = self.Config.model_json_schema()
        assert "enum" in schema["properties"]["algorithm"]

    def test_space_type_enum_in_json_schema(self):
        schema = self.Config.model_json_schema()
        assert "enum" in schema["properties"]["space_type"]

    def test_enum_values_match_index_manager_constants(self):
        """Config Literal values must match the runtime allowlists in index_manager.py."""
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.index_manager import (
            OpenSearchEngineTypes,
            VectorSimilarityTypes,
        )

        schema = self.Config.model_json_schema()
        assert set(schema["properties"]["engine"]["enum"]) == set(OpenSearchEngineTypes.ALL_ENGINES)
        assert set(schema["properties"]["space_type"]["enum"]) == set(VectorSimilarityTypes.ALL_TYPES)


@pytest.fixture
def os_client() -> MagicMock:
    """In-process fake of the OpenSearch client whose index API reports no existing index."""
    client = MagicMock(spec=OpenSearch)
    client.indices = create_autospec(IndicesClient, instance=True)
    client.indices.exists.return_value = False
    return client


@pytest.fixture
def logged_warnings(caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> Callable[[], list[str]]:
    """Return a function listing the WARNING messages logged on the docpipe logger so far."""
    monkeypatch.setattr(logging.getLogger("docpipe"), "propagate", True)
    caplog.set_level(logging.WARNING, logger="docpipe")
    return lambda: [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]


VECTOR_FEATURES: dict[str, Any] = {"embeddings": {"available_for_vector_db": True, "type": "vector"}}
VECTOR_MAPPINGS: list[dict[str, str]] = [{"feature_name": "embeddings", "mapped_column_name": "vec"}]


def _write_template(tmp_path: Path, schema: dict[str, Any]) -> str:
    """Write a schema template to an absolute JSON file path and return that path."""
    path = tmp_path / "template.json"
    path.write_text(json.dumps(schema), encoding="utf-8")
    return str(path)


def _full_schema(*, method: Any = None, extra_properties: dict[str, Any] | None = None) -> dict[str, Any]:
    """Formal full schema (with schema_name/schema_version) holding one knn_vector field 'vec'."""
    vector: dict[str, Any] = {"type": "knn_vector", "dimension": 4}
    vector["method"] = (
        {"name": "hnsw", "engine": "faiss", "space_type": "l2", "parameters": {}} if method is None else method
    )
    return {
        "schema_name": "custom",
        "schema_version": 1,
        "settings": {"index": {"knn": True}},
        "mappings": {"properties": {"vec": vector, **(extra_properties or {})}},
    }


def _manager(client: MagicMock, *, schema_template_path: str | None = None, **kwargs: Any) -> OpenSearchIndexManager:
    """Index manager for index 'docs' with one dense vector feature mapped to field 'vec'."""
    return OpenSearchIndexManager(
        client=client,
        index_name="docs",
        available_features=kwargs.pop("available_features", VECTOR_FEATURES),
        feature_mappings=kwargs.pop("feature_mappings", VECTOR_MAPPINGS),
        schema_template_path=schema_template_path,
        **kwargs,
    )


class TestSchemaTemplateLoadingFallback:
    """build_index_body falls back to the dynamic mapping when the template cannot be loaded."""

    def test_missing_absolute_path_falls_back_to_dynamic_mapping(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """A non-existent absolute template path yields the dynamic index body and logs a 'not found' warning."""
        missing = str(tmp_path / "missing.json")
        expected = _manager(os_client).build_index_body(dimension_mapping={"embeddings": 4})

        body = _manager(os_client, schema_template_path=missing).build_index_body(dimension_mapping={"embeddings": 4})

        assert body == expected
        assert any("Schema template file not found" in message for message in logged_warnings())

    def test_unreadable_absolute_path_falls_back_to_dynamic_mapping(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """A template path that exists but cannot be read as a file yields the dynamic index body and a warning."""
        expected = _manager(os_client).build_index_body(dimension_mapping={"embeddings": 4})

        body = _manager(os_client, schema_template_path=str(tmp_path)).build_index_body(
            dimension_mapping={"embeddings": 4}
        )

        assert body == expected
        assert any("Error loading schema template" in message for message in logged_warnings())


class TestPackagedSchemaTemplate:
    """A relative template path is resolved by file name against the packaged schemas directory."""

    def test_packaged_default_template_builds_template_index_body(self, os_client: MagicMock) -> None:
        """'default_schema.v1.json' builds the vector field from the packaged template with the runtime dimension."""
        manager = _manager(os_client, schema_template_path="default_schema.v1.json", engine="lucene")

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        vector_field = body["mappings"]["properties"]["vec"]
        assert vector_field["type"] == "knn_vector"
        assert vector_field["dimension"] == 4
        assert vector_field["method"]["engine"] == "lucene"
        assert body["settings"]["index"]["mapping.total_fields.limit"] == 2000

    def test_relative_path_only_uses_the_file_name(self, os_client: MagicMock) -> None:
        """Directory parts of a relative path are ignored, so '../x/default_schema.v1.json' loads the packaged file."""
        packaged = _manager(os_client, schema_template_path="default_schema.v1.json")
        traversal = _manager(os_client, schema_template_path="../outside/default_schema.v1.json")

        assert traversal.build_index_body(dimension_mapping={"embeddings": 4}) == packaged.build_index_body(
            dimension_mapping={"embeddings": 4}
        )


class TestTemplatePlaceholders:
    """Placeholders embedded in longer strings are substituted in place."""

    def test_embedded_placeholders_are_replaced(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """'__ENGINE__' and '__SPACE_TYPE__' inside a string are replaced, other text is kept."""
        schema = {"settings": {"index": {"knn": True}, "label": "knn-__ENGINE__-__SPACE_TYPE__"}}
        manager = _manager(
            os_client, schema_template_path=_write_template(tmp_path, schema), engine="nmslib", space_type="cosine"
        )

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert body["settings"]["label"] == "knn-nmslib-cosine"


class TestTemplateBodySections:
    """Only the settings and mappings sections a template provides end up in the index body."""

    def test_template_without_mappings_returns_settings_only(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A template with settings but neither mappings nor field_types yields a settings-only body."""
        schema = {"settings": {"index": {"knn": True}}}
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        assert manager.build_index_body(dimension_mapping={"embeddings": 4}) == {"settings": {"index": {"knn": True}}}

    def test_template_without_settings_returns_mappings_only(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A template with mappings but no settings yields a body without a settings section."""
        schema = {"mappings": {"properties": {"vec": {"type": "knn_vector", "dimension": 4}}}}
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert set(body) == {"mappings"}
        assert body["mappings"]["properties"] == schema["mappings"]["properties"]

    def test_existing_meta_is_extended_not_replaced(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A template's own _meta entries are kept and the runtime engine/feature_mappings are added."""
        schema = _full_schema()
        schema["mappings"]["_meta"] = {"owner": "team-a"}
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        meta = manager.build_index_body(dimension_mapping={"embeddings": 4})["mappings"]["_meta"]

        assert meta["owner"] == "team-a"
        assert meta["engine"] == "faiss"
        assert meta["feature_mappings"] == VECTOR_MAPPINGS


class TestFullSchemaTemplateValidation:
    """A formal full schema template is validated before its index body is returned."""

    @pytest.mark.parametrize(
        ("vector_field", "message"),
        [
            pytest.param(
                {"type": "knn_vector", "method": {"name": "hnsw", "engine": "faiss"}},
                "Vector field 'vec' missing required 'dimension' property",
                id="no-dimension",
            ),
            pytest.param(
                {"type": "knn_vector", "dimension": 4, "method": "hnsw"},
                "Vector field 'vec' method must be a dictionary",
                id="method-not-dict",
            ),
        ],
    )
    def test_invalid_vector_field_is_rejected(
        self, *, os_client: MagicMock, tmp_path: Path, vector_field: dict[str, Any], message: str
    ) -> None:
        """An invalid knn_vector definition raises a 400 DocpipeException naming the field."""
        schema = _full_schema()
        schema["mappings"]["properties"]["vec"] = vector_field
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        with pytest.raises(DocpipeException, match=re.escape(message)) as exc:
            manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert exc.value.status_code == 400

    def test_method_with_engine_only_is_accepted(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """A method naming only an engine (no algorithm) passes validation without warnings and is kept as is."""
        schema = _full_schema(method={"engine": "faiss", "parameters": {"m": 1}})
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert body["mappings"]["properties"]["vec"]["method"] == {"engine": "faiss", "parameters": {"m": 1}}
        assert logged_warnings() == []

    def test_non_dict_parameters_are_not_range_checked(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """HNSW parameters that are not a dictionary are passed through without range warnings."""
        method = {"name": "hnsw", "engine": "faiss", "parameters": [["m", 1]]}
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, _full_schema(method=method)))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert body["mappings"]["properties"]["vec"]["method"]["parameters"] == [["m", 1]]
        assert logged_warnings() == []

    def test_non_dict_property_is_passed_through(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """A property whose definition is not a dictionary is ignored by validation and kept unchanged."""
        schema = _full_schema(extra_properties={"legacy": "keyword"})
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert body["mappings"]["properties"]["legacy"] == "keyword"
        assert logged_warnings() == []

    def test_undefined_analyzer_in_multi_field_is_reported(
        self, *, os_client: MagicMock, tmp_path: Path, logged_warnings: Callable[[], list[str]]
    ) -> None:
        """An undefined analyzer on a multi-field sub-field logs a warning with the dotted field path."""
        title = {"type": "text", "fields": {"raw": {"type": "text", "analyzer": "my_custom"}}}
        schema = _full_schema(extra_properties={"title": title})
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, schema))

        manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert any("'title.raw' references undefined analyzer 'my_custom'" in m for m in logged_warnings())


HNSW_RANGE = "outside optimal range"


class TestHnswParameterWarnings:
    """HNSW parameters of a full schema template are range-checked and reported as warnings."""

    @pytest.mark.parametrize(
        ("parameters", "expected_warning"),
        [
            pytest.param({}, None, id="no-parameters"),
            pytest.param({"m": 1}, "'m' should be >= 2", id="m-1"),
            pytest.param({"m": "16"}, "'m' should be >= 2", id="m-not-int"),
            pytest.param({"m": 2}, f"'m' {HNSW_RANGE} [4-64]", id="m-2"),
            pytest.param({"m": 3}, f"'m' {HNSW_RANGE} [4-64]", id="m-3"),
            pytest.param({"m": 4}, None, id="m-4"),
            pytest.param({"m": 64}, None, id="m-64"),
            pytest.param({"m": 65}, f"'m' {HNSW_RANGE} [4-64]", id="m-65"),
            pytest.param({"ef_construction": 0}, "'ef_construction' should be >= 1", id="efc-0"),
            pytest.param({"ef_construction": 1}, f"'ef_construction' {HNSW_RANGE} [32-1024]", id="efc-1"),
            pytest.param({"ef_construction": 31}, f"'ef_construction' {HNSW_RANGE} [32-1024]", id="efc-31"),
            pytest.param({"ef_construction": 32}, None, id="efc-32"),
            pytest.param({"ef_construction": 1024}, None, id="efc-1024"),
            pytest.param({"ef_construction": 1025}, f"'ef_construction' {HNSW_RANGE} [32-1024]", id="efc-1025"),
            pytest.param({"ef_search": 0}, "'ef_search' should be >= 1", id="efs-0"),
            pytest.param({"ef_search": 1}, f"'ef_search' {HNSW_RANGE} [10-2000]", id="efs-1"),
            pytest.param({"ef_search": 9}, f"'ef_search' {HNSW_RANGE} [10-2000]", id="efs-9"),
            pytest.param({"ef_search": 10}, None, id="efs-10"),
            pytest.param({"ef_search": 2000}, None, id="efs-2000"),
            pytest.param({"ef_search": 2001}, f"'ef_search' {HNSW_RANGE} [10-2000]", id="efs-2001"),
        ],
    )
    def test_parameter_range_warning(
        self,
        *,
        os_client: MagicMock,
        tmp_path: Path,
        logged_warnings: Callable[[], list[str]],
        parameters: dict[str, Any],
        expected_warning: str | None,
    ) -> None:
        """Out-of-range values log one warning naming the parameter; values in range log none."""
        method = {"name": "hnsw", "engine": "faiss", "parameters": parameters}
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, _full_schema(method=method)))

        manager.build_index_body(dimension_mapping={"embeddings": 4})

        if expected_warning is None:
            assert logged_warnings() == []
        else:
            [warning] = logged_warnings()
            assert expected_warning in warning


class TestIvfParameterWarnings:
    """IVF parameters of a full schema template are range-checked and reported as warnings."""

    @pytest.mark.parametrize(
        ("parameters", "expected_warning"),
        [
            pytest.param({}, None, id="no-parameters"),
            pytest.param({"nlist": 0}, "'nlist' should be >= 1", id="nlist-0"),
            pytest.param({"nlist": 1}, None, id="nlist-1"),
            pytest.param({"nlist": 32768}, None, id="nlist-32768"),
            pytest.param({"nlist": 32769}, "'nlist' outside optimal range [1-32768]", id="nlist-32769"),
            pytest.param({"nprobes": 99}, None, id="nprobes-without-nlist"),
            pytest.param({"nlist": 8, "nprobes": 0}, "'nprobes' should be >= 1", id="nprobes-0"),
            pytest.param({"nlist": 8, "nprobes": 8}, None, id="nprobes-equal-nlist"),
            pytest.param({"nlist": 8, "nprobes": 9}, "'nprobes' (9) should be <= nlist (8)", id="nprobes-above-nlist"),
        ],
    )
    def test_parameter_range_warning(
        self,
        *,
        os_client: MagicMock,
        tmp_path: Path,
        logged_warnings: Callable[[], list[str]],
        parameters: dict[str, Any],
        expected_warning: str | None,
    ) -> None:
        """Out-of-range values log one warning naming the parameter; values in range log none."""
        method = {"name": "ivf", "engine": "faiss", "parameters": parameters}
        manager = _manager(
            os_client,
            schema_template_path=_write_template(tmp_path, _full_schema(method=method)),
            algorithm="ivf",
        )

        manager.build_index_body(dimension_mapping={"embeddings": 4})

        if expected_warning is None:
            assert logged_warnings() == []
        else:
            [warning] = logged_warnings()
            assert expected_warning in warning


def _field_type_template(**settings_index: Any) -> dict[str, Any]:
    """Formal field-type template with string and vector types."""
    return {
        "schema_name": "types",
        "schema_version": 1,
        "settings": {"index": {"knn": True, **settings_index}},
        "field_types": {
            "string": {"type": "text"},
            "vector": {"type": "knn_vector", "method": {"name": "hnsw", "engine": "__ENGINE__"}},
        },
    }


class TestFieldTypeTemplate:
    """Field-type templates are expanded into properties for the available features."""

    def test_configured_total_fields_limit_is_kept(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A mapping.total_fields.limit set by the template is not replaced by the default of 2000."""
        template = _field_type_template(**{"mapping.total_fields.limit": 500})
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, template))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert body["settings"]["index"]["mapping.total_fields.limit"] == 500

    def test_feature_unavailable_for_vector_db_is_not_mapped(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A feature with available_for_vector_db=False gets no property, available ones do."""
        features = {
            **VECTOR_FEATURES,
            "content": {"available_for_vector_db": True, "type": "string"},
            "secret": {"available_for_vector_db": False, "type": "string"},
        }
        manager = _manager(
            os_client,
            schema_template_path=_write_template(tmp_path, _field_type_template()),
            available_features=features,
        )

        properties = manager.build_index_body(dimension_mapping={"embeddings": 4})["mappings"]["properties"]

        assert set(properties) == {"vec", "content"}

    def test_vector_feature_without_dimension_raises(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A vector feature missing from dimension_mapping raises ValueError naming the column and field."""
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, _field_type_template()))

        with pytest.raises(ValueError, match=re.escape("No dimension found for vector column 'embeddings'")):
            manager.build_index_body(dimension_mapping={"other": 4})

    def test_formal_template_without_settings_is_rejected(self, *, os_client: MagicMock, tmp_path: Path) -> None:
        """A formal field-type template must include settings."""
        template = _field_type_template()
        template.pop("settings")
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, template))

        with pytest.raises(DocpipeException, match=re.escape("Schema missing required 'settings' section")):
            manager.build_index_body(dimension_mapping={"embeddings": 4})

    @pytest.mark.parametrize("schema_version", [0, -1, "1", None])
    def test_formal_template_with_invalid_version_is_rejected(
        self, *, os_client: MagicMock, tmp_path: Path, schema_version: Any
    ) -> None:
        """A field-type template with schema_name and an invalid schema_version is rejected like a full schema."""
        template = _field_type_template()
        template["schema_version"] = schema_version
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, template))

        with pytest.raises(DocpipeException, match=re.escape("Schema version must be a positive integer")):
            manager.build_index_body(dimension_mapping={"embeddings": 4})

    @pytest.mark.parametrize("analysis", [None, {"analyzer": None}])
    def test_formal_template_with_null_analysis_builds(
        self, *, os_client: MagicMock, tmp_path: Path, analysis: Any
    ) -> None:
        """Null analysis configuration is treated as empty."""
        template = _field_type_template()
        template["settings"]["analysis"] = analysis
        manager = _manager(os_client, schema_template_path=_write_template(tmp_path, template))

        body = manager.build_index_body(dimension_mapping={"embeddings": 4})

        assert "vec" in body["mappings"]["properties"]
        assert "analysis" not in body["settings"]


class TestDynamicIndexMapping:
    """create_index_mapping maps feature types to OpenSearch field types."""

    @pytest.mark.parametrize(
        ("feature_type", "expected_mapping"),
        [
            pytest.param("vector_sparse", {"type": "rank_features"}, id="sparse"),
            pytest.param("date", {"type": "text"}, id="unknown-type"),
        ],
    )
    def test_feature_type_mapping(
        self, *, os_client: MagicMock, feature_type: str, expected_mapping: dict[str, Any]
    ) -> None:
        """Sparse vectors map to rank_features and unknown types fall back to text."""
        features = {"field": {"available_for_vector_db": True, "type": feature_type}}
        manager = _manager(os_client, available_features=features, feature_mappings=[])

        mapping = manager.create_index_mapping(dimension_mapping={})

        assert mapping["mappings"]["properties"]["field"] == expected_mapping

    def test_vector_feature_without_dimension_raises(self, os_client: MagicMock) -> None:
        """A dense vector feature missing from dimension_mapping raises ValueError naming column and field."""
        manager = _manager(os_client)

        with pytest.raises(ValueError, match=re.escape("No dimension found for vector column 'embeddings'")):
            manager.create_index_mapping(dimension_mapping={})


class _IndexAlreadyExists(Exception):
    """Error whose message is empty, so only its repr reveals that the index already exists."""


def _existing_index_mapping(*, dimension: int) -> dict[str, Any]:
    """get_mapping response for index 'docs' with a knn_vector field 'vec' of the given dimension."""
    return {"docs": {"mappings": {"properties": {"vec": {"type": "knn_vector", "dimension": dimension}}}}}


class TestCreateIndexConcurrentCreation:
    """create_index tolerates an index created by another worker between its existence check and create call."""

    ALREADY_EXISTS_ERRORS: ClassVar[list[Any]] = [
        pytest.param(RequestError(400, "resource_already_exists_exception", {}), id="opensearch-request-error"),
        pytest.param(ConflictError(409, "index exists", {}), id="exists-with-409"),
        pytest.param(RuntimeError("index [docs] already exists"), id="already-exists-message"),
        pytest.param(_IndexAlreadyExists(), id="already-exists-repr"),
    ]

    @pytest.mark.parametrize("error", ALREADY_EXISTS_ERRORS)
    def test_already_exists_error_validates_existing_index(self, *, os_client: MagicMock, error: Exception) -> None:
        """The existing index is validated and its _meta.feature_mappings updated instead of raising."""
        os_client.indices.create.side_effect = error
        os_client.indices.get_mapping.return_value = _existing_index_mapping(dimension=4)

        _manager(os_client).create_index(dimension_mapping={"embeddings": 4})

        os_client.indices.get_mapping.assert_called_once_with(index="docs")
        os_client.indices.put_mapping.assert_called_once_with(
            index="docs", body={"_meta": {"feature_mappings": VECTOR_MAPPINGS}}
        )

    def test_concurrently_created_index_with_other_dimension_is_rejected(self, os_client: MagicMock) -> None:
        """An index created concurrently with a different vector dimension raises the dimension mismatch."""
        os_client.indices.create.side_effect = RequestError(400, "resource_already_exists_exception", {})
        os_client.indices.get_mapping.return_value = _existing_index_mapping(dimension=8)

        with pytest.raises(DocpipeException, match=re.escape("has existing dimension 8 but current run produced 4")):
            _manager(os_client).create_index(dimension_mapping={"embeddings": 4})

    @pytest.mark.parametrize(
        "error",
        [
            pytest.param(RequestError(400, "mapper_parsing_exception", {}), id="bad-request"),
            pytest.param(RuntimeError("field [vec] exists in another index"), id="exists-without-already-or-status"),
        ],
    )
    def test_other_creation_error_is_wrapped(self, *, os_client: MagicMock, error: Exception) -> None:
        """Any other creation error raises a 500 DocpipeException chained to the original error."""
        os_client.indices.create.side_effect = error

        with pytest.raises(DocpipeException, match=re.escape("Failed to create OpenSearch index 'docs'")) as exc:
            _manager(os_client).create_index(dimension_mapping={"embeddings": 4})

        assert exc.value.status_code == 500
        assert exc.value.__cause__ is error
        os_client.indices.get_mapping.assert_not_called()


class TestValidateExistingIndexFieldChecks:
    """validate_existing_index reports vector fields that are missing or not knn_vector fields."""

    @pytest.mark.parametrize(
        ("properties", "message"),
        [
            pytest.param({}, "field 'vec' (source 'embeddings') is missing from existing index mapping", id="missing"),
            pytest.param(
                {"vec": {"type": "float"}}, "field 'vec' (source 'embeddings') is not a knn_vector field", id="not-knn"
            ),
        ],
    )
    def test_mismatch_is_rejected(self, *, os_client: MagicMock, properties: dict[str, Any], message: str) -> None:
        """The problem is reported in a 400 DocpipeException for the index."""
        os_client.indices.get_mapping.return_value = {"docs": {"mappings": {"properties": properties}}}

        with pytest.raises(DocpipeException, match=re.escape(message)) as exc:
            _manager(os_client).validate_existing_index(dimension_mapping={"embeddings": 4})

        assert exc.value.status_code == 400


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
