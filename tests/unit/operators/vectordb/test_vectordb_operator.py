# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for VectorDB operator with OpenSearch adapter."""

from typing import Any, ClassVar
from unittest.mock import MagicMock, Mock, patch

import numpy as np
import pyarrow as pa
import pytest

from docpipe.core.constants.constants import DocpipeConstants, ExecutionStatus, Metrics
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.operator_utils import OperatorUtils
from docpipe.core.operators.vectordb import VectorDBOperator
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import VectorStoreFactory
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.utils.infrastructure.config import get_opensearch_config
from docpipe.utils.operators.vectordb_utils import generate_composite_pk, generate_positional_pk


@pytest.fixture
def basic_config():
    """Basic configuration for VectorDB operator with OpenSearch adapter"""
    env_config = get_opensearch_config()

    # The config structure now has all connection params and resource name in provider_config
    provider_cfg = env_config.get(OperatorConstants.Config.PROVIDER_CONFIG, {})
    provider_cfg["index_name"] = "test_index"
    return {
        OperatorConstants.Config.PROVIDER: "opensearch",
        OperatorConstants.Columns.DOC_ID_COLUMN: env_config.get(OperatorConstants.Columns.DOC_ID_COLUMN, "doc_id_hash"),
        OperatorConstants.Config.AVAILABLE_FEATURES: {
            "doc_id_hash": {
                "name": "Document ID",
                "available_for_vector_db": True,
                "mandatory_for_vector_db": True,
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
                "mandatory_for_vector_db": True,
                "type": "vector",
            },
        },
        OperatorConstants.Config.FEATURE_MAPPINGS: [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "content", "mapped_column_name": "text"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ],
        OperatorConstants.Config.PROVIDER_CONFIG: provider_cfg,
    }


@pytest.fixture
def sample_table():
    """Sample PyArrow table with documents"""
    data = {
        "doc_id_hash": ["doc1", "doc2", "doc3"],
        "content": [
            "This is the first document",
            "This is the second document",
            "This is the third document",
        ],
        "embeddings": [
            np.random.rand(384).tolist(),
            np.random.rand(384).tolist(),
            np.random.rand(384).tolist(),
        ],
    }
    return pa.table(data)


class TestVectorDBOperatorInitialization:
    """Test operator initialization and configuration"""

    def test_basic_initialization(self, basic_config):
        """Test basic operator initialization"""
        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(basic_config)
            assert operator.provider == "opensearch"
            assert operator.adapter is not None

    def test_missing_index_name_in_provider_config_raises_on_init(self, basic_config):
        """OpenSearch: missing index_name raises at construction (adapter guard fires before validate())."""
        config = basic_config.copy()
        provider_cfg = dict(config[OperatorConstants.Config.PROVIDER_CONFIG])
        provider_cfg.pop("index_name", None)
        config[OperatorConstants.Config.PROVIDER_CONFIG] = provider_cfg

        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            with pytest.raises(
                DocpipeException, match=r"Failed to create vector store adapter 'opensearch'.*index_name"
            ):
                VectorDBOperator(config=config)

    def test_missing_index_name_also_caught_by_schema_validation(self, basic_config):
        """OpenSearch: validate() also surfaces index_name via schema-driven check when adapter is mocked."""
        config = basic_config.copy()
        provider_cfg = dict(config[OperatorConstants.Config.PROVIDER_CONFIG])
        provider_cfg.pop("index_name", None)
        config[OperatorConstants.Config.PROVIDER_CONFIG] = provider_cfg

        mock_adapter = MagicMock()
        from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig

        mock_adapter.get_config_schema.return_value = OpenSearchConfig
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory.VectorStoreFactory.create"
        ) as mock_create:
            mock_create.return_value = mock_adapter
            operator = VectorDBOperator(config=config)

        errors: list = []
        operator.validate(errors=errors, warnings=[], available_features=[])
        assert any("index_name is not provided" in e for e in errors)

    def test_missing_collection_name_in_provider_config_raises_on_init(self):
        """Milvus: missing collection_name raises at construction (adapter guard fires before validate())."""
        config = {
            OperatorConstants.Config.PROVIDER: "milvus",
            OperatorConstants.Columns.DOC_ID_COLUMN: "doc_id_hash",
            OperatorConstants.Config.PROVIDER_CONFIG: {
                "host": "localhost",
                "port": 19530,
                # collection_name intentionally absent
            },
        }
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.MilvusClient.__init__",
            return_value=None,
        ):
            with pytest.raises(
                DocpipeException, match=r"Failed to create vector store adapter 'milvus'.*collection_name"
            ):
                VectorDBOperator(config=config)

    def test_missing_collection_name_also_caught_by_schema_validation(self):
        """Milvus: validate() also surfaces collection_name via schema-driven check when adapter is mocked."""
        config = {
            OperatorConstants.Config.PROVIDER: "milvus",
            OperatorConstants.Columns.DOC_ID_COLUMN: "doc_id_hash",
            OperatorConstants.Config.PROVIDER_CONFIG: {
                "host": "localhost",
                "port": 19530,
                # collection_name intentionally absent
            },
        }
        mock_adapter = MagicMock()
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig

        mock_adapter.get_config_schema.return_value = MilvusConfig
        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory.VectorStoreFactory.create"
        ) as mock_create:
            mock_create.return_value = mock_adapter
            operator = VectorDBOperator(config=config)

        errors: list = []
        operator.validate(errors=errors, warnings=[], available_features=[])
        assert any("collection_name is not provided" in e for e in errors)

    def test_invalid_provider(self, basic_config):
        """Test that invalid provider raises error"""
        config = basic_config.copy()
        config["provider"] = "invalid_db"

        with pytest.raises(DocpipeException, match="Unknown vector store adapter: 'invalid_db'") as exc_info:
            VectorDBOperator(config)
        assert exc_info.value.status_code == 400

    def test_missing_provider_config(self, basic_config):
        """Test that missing provider_config raises clear error"""
        config = basic_config.copy()
        del config[OperatorConstants.Config.PROVIDER_CONFIG]

        with pytest.raises(DocpipeException, match="'provider_config' is required but missing or empty"):
            VectorDBOperator(config)

    def test_empty_provider_config(self, basic_config):
        """Test that empty provider_config raises clear error"""
        config = basic_config.copy()
        config[OperatorConstants.Config.PROVIDER_CONFIG] = {}

        with pytest.raises(DocpipeException, match="'provider_config' is required but missing or empty"):
            VectorDBOperator(config)


class TestBatchProcessing:
    """Test batch processing functionality through public interface"""

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.batch_processor.helpers.bulk")
    def test_transform_basic(self, mock_bulk, mock_opensearch, basic_config, sample_table):
        """Test basic transform operation"""
        mock_client = MagicMock()
        mock_client.indices.exists.return_value = True
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {"engine": "faiss", "algorithm": "hnsw"},
                    "properties": {
                        "vector_embeddings": {"type": "knn_vector", "dimension": 384},
                    },
                }
            }
        }
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_opensearch.return_value = mock_client
        mock_bulk.return_value = (3, [])

        operator = VectorDBOperator(basic_config)
        result_tables, metadata = operator.transform(sample_table)

        assert len(result_tables) == 1
        assert result_tables[0].num_rows == 3
        assert metadata["documents_in_scope"] == 3
        assert metadata["processed_docs"] == 3
        assert metadata["failed_docs_count"] == 0

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    def test_transform_missing_doc_id_column(self, mock_opensearch, basic_config):
        """Test transform with missing doc_id column"""
        mock_client = MagicMock()
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_opensearch.return_value = mock_client

        table = pa.table({"content": ["Test"], "embeddings": [[0.1, 0.2]]})

        operator = VectorDBOperator(basic_config)
        _result_tables, metadata = operator.transform(table)

        assert metadata["node_status"] == "Failed"

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    def test_transform_empty_table(self, mock_opensearch, basic_config):
        """Test transform with empty table"""
        mock_client = MagicMock()
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_opensearch.return_value = mock_client

        empty_table = pa.table({"doc_id_hash": [], "content": [], "embeddings": []})

        operator = VectorDBOperator(basic_config)
        _result_tables, metadata = operator.transform(empty_table)

        assert metadata["documents_in_scope"] == 0
        assert metadata["processed_docs"] == 0

    def test_transform_validates_existing_schema_before_insert(self, basic_config, sample_table):
        """Test existing vector store schema is validated before insert on reruns."""
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.validate_existing_schema = Mock()
        mock_adapter.create_index = Mock()
        mock_adapter.index_documents.return_value = (3, [])

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(basic_config)
            _result_tables, metadata = operator.transform(sample_table)

        mock_adapter.create_index.assert_not_called()
        mock_adapter.validate_existing_schema.assert_called_once_with(dimension_mapping={"embeddings": 384})
        mock_adapter.index_documents.assert_called_once()
        assert metadata["processed_docs"] == 3
        assert metadata["failed_docs_count"] == 0

    def test_transform_creates_index_when_absent(self, basic_config, sample_table):
        """Index is created automatically, without any create_index option, when it does not exist."""
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = False
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.index_documents.return_value = (3, [])

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(basic_config)
            _result_tables, metadata = operator.transform(sample_table)

        mock_adapter.create_index.assert_called_once_with(dimension_mapping={"embeddings": 384})
        mock_adapter.validate_existing_schema.assert_not_called()
        mock_adapter.index_documents.assert_called_once()
        assert metadata["processed_docs"] == 3

    def test_doc_column_and_doc_id_column_are_forwarded_to_the_adapter(self, basic_config):
        """The operator-level column names reach the adapter configuration."""
        config = {**basic_config, "doc_column": "body", "doc_id_column": "my_hash"}
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=Mock(),
        ) as mock_create:
            VectorDBOperator(config)

        kwargs = mock_create.call_args.kwargs
        assert kwargs["doc_column"] == "body"
        assert kwargs["doc_id_column"] == "my_hash"

    @pytest.mark.parametrize("legacy_value", [True, False])
    def test_legacy_create_index_logs_deprecation_and_is_ignored(self, basic_config, sample_table, legacy_value):
        """A legacy create_index value logs a deprecation warning and never skips index handling."""
        basic_config["create_index"] = legacy_value
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = False
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.index_documents.return_value = (3, [])

        with (
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
                return_value=mock_adapter,
            ),
            patch("docpipe.core.operators.vectordb.vectordb_operator.logger") as mock_logger,
        ):
            operator = VectorDBOperator(basic_config)
            operator.transform(sample_table)

        warning_messages = [call.args[0] for call in mock_logger.warning.call_args_list]
        assert any("'create_index' configuration parameter is deprecated" in msg for msg in warning_messages)
        mock_adapter.create_index.assert_called_once_with(dimension_mapping={"embeddings": 384})

    def test_no_deprecation_warning_without_create_index(self, basic_config):
        """No deprecation warning is logged when create_index is not supplied."""
        with (
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
                return_value=Mock(),
            ),
            patch("docpipe.core.operators.vectordb.vectordb_operator.logger") as mock_logger,
        ):
            VectorDBOperator(basic_config)

        assert not any("create_index" in str(call.args[0]) for call in mock_logger.warning.call_args_list)

    def test_metadata_excludes_create_index(self):
        """get_metadata() no longer exposes the create_index parameter."""
        assert "create_index" not in VectorDBOperator.get_metadata()["attributes"]


class TestChunkedEmbeddings:
    """Test chunked embeddings produce correct OpenSearch documents"""

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.batch_processor.helpers.bulk")
    def test_chunks_store_chunk_specific_text(self, mock_bulk, mock_opensearch, basic_config):
        """Verify OpenSearch documents contain chunk-specific text, not full document content"""
        # Real scenario: 2 documents with 3 chunks each = 6 total chunks
        data = {
            "doc_id_hash": ["doc1_hash", "doc2_hash"],
            "content": [
                "Full content of document 1 that should NOT be in chunks",
                "Full content of document 2 that should NOT be in chunks",
            ],
            "chunked_content": [
                [
                    {"chunk": "First chunk of doc1", "start_index": 0},
                    {"chunk": "Second chunk of doc1", "start_index": 100},
                    {"chunk": "Third chunk of doc1", "start_index": 200},
                ],
                [
                    {"chunk": "First chunk of doc2", "start_index": 0},
                    {"chunk": "Second chunk of doc2", "start_index": 100},
                    {"chunk": "Third chunk of doc2", "start_index": 200},
                ],
            ],
            "embeddings": [
                [np.random.rand(384).tolist() for _ in range(3)],
                [np.random.rand(384).tolist() for _ in range(3)],
            ],
        }
        table = pa.table(data)

        mock_client = MagicMock()
        mock_client.indices.exists.return_value = True
        mock_client.indices.get_mapping.return_value = {
            "test_index": {
                "mappings": {
                    "_meta": {"engine": "faiss", "algorithm": "hnsw"},
                    "properties": {
                        "vector_embeddings": {"type": "knn_vector", "dimension": 384},
                    },
                }
            }
        }
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_opensearch.return_value = mock_client
        mock_bulk.return_value = (6, [])

        operator = VectorDBOperator(basic_config)
        operator.transform(table)

        # Extract documents sent to OpenSearch (like real query results)
        all_actions = []
        for call in mock_bulk.call_args_list:
            all_actions.extend(call[0][1])

        assert len(all_actions) == 6, "Should create 6 chunk documents"

        # Verify structure matches real OpenSearch output
        for action in all_actions:
            assert "_id" in action
            assert action["_op_type"] == "update"
            assert "doc" in action
            assert action["doc_as_upsert"] is True
            assert "text" in action["doc"]
            assert "vector_embeddings" in action["doc"]
            assert "pk" in action["doc"]

            # Key assertion: text field contains chunk content, not full document
            text_content = action["doc"]["text"]
            assert "Full content of document" not in text_content
            assert "chunk of doc" in text_content


class TestQueryCapabilities:
    """Test query and delete capabilities through public interface"""

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    def test_query_by_doc_names(self, mock_opensearch, basic_config):
        """Test querying documents by names"""
        mock_client = MagicMock()
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_client.search.return_value = {
            "hits": {
                "hits": [
                    {"_source": {"name": "doc1", "content": "Test 1"}},
                    {"_source": {"name": "doc2", "content": "Test 2"}},
                ]
            }
        }
        mock_opensearch.return_value = mock_client

        operator = VectorDBOperator(basic_config)
        docs = operator.query_by_doc_names(["doc1", "doc2"])

        assert len(docs) == 2
        assert docs[0]["name"] == "doc1"
        assert docs[1]["name"] == "doc2"

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.batch_processor.helpers.bulk")
    def test_delete_documents_by_ids(self, mock_bulk, mock_opensearch, basic_config):
        """Test deleting documents by IDs"""
        mock_client = MagicMock()
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_opensearch.return_value = mock_client
        mock_bulk.return_value = (2, [])

        operator = VectorDBOperator(basic_config)
        success, failed = operator.delete_documents_by_ids(["doc1", "doc2"])

        assert success == 2
        assert failed == 0

    @patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch")
    def test_get_document_count(self, mock_opensearch, basic_config):
        """Test getting document count"""
        mock_client = MagicMock()
        mock_client.info.return_value = {"version": {"number": "2.11.0"}}
        mock_client.count.return_value = {"count": 100}
        mock_opensearch.return_value = mock_client

        operator = VectorDBOperator(basic_config)
        count = operator.get_document_count()

        assert count == 100


class TestMetadata:
    """Test operator metadata"""

    def test_get_metadata(self):
        """Test get_metadata returns correct structure"""
        config = {
            "provider": "opensearch",
            "doc_id_column": "doc_id_hash",
            "embeddings_column": "embeddings",
            "vector_dimension": 384,
            "provider_config": {
                "index_name": "test_index",
                "host": "localhost",
                "port": 9200,
                "engine": "faiss",
                "algorithm": "hnsw",
            },
        }

        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(config)
            metadata = operator.get_metadata()

        assert metadata["sdk"] is True
        assert metadata["category"] == "VectorDB"
        assert metadata["is_operator_available"] is True
        assert "features" in metadata
        assert "attributes" in metadata
        assert OperatorConstants.Config.PROVIDER in metadata["attributes"]
        provider_attr = metadata["attributes"][OperatorConstants.Config.PROVIDER]
        assert OperatorConstants.Config.VALID_VALUES in provider_attr
        assert set(provider_attr[OperatorConstants.Config.VALID_VALUES]) == set(VectorStoreFactory.list_adapters())


class TestVectorDBOperatorValidateMandatoryFeatureMappings:
    """validate() reports an error when a mandatory_for_vector_db feature lacks a mapping."""

    def _config_with(
        self,
        *,
        feature_mappings: list | None = None,
        available_features: dict | None = None,
    ) -> dict:
        """Build a minimal config that passes __init__ (no real adapter needed)."""
        return {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "test_index", "host": "localhost"},
            OperatorConstants.Config.FEATURE_MAPPINGS: feature_mappings or [],
            OperatorConstants.Config.AVAILABLE_FEATURES: available_features or {},
        }

    def _run_validate(self, *, config: dict) -> tuple[list, list]:
        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(config)
        errors: list = []
        warnings: list = []
        operator.validate(errors=errors, warnings=warnings, available_features=[])
        return errors, warnings

    def test_mandatory_feature_with_mapping_produces_no_error(self):
        config = self._config_with(
            feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "pk"}],
            available_features={
                "doc_id_hash": {
                    OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True,
                }
            },
        )
        errors, _ = self._run_validate(config=config)
        mandatory_errors = [e for e in errors if "mandatory" in e.lower()]
        assert not mandatory_errors

    def test_mandatory_feature_missing_mapping_produces_error(self):
        config = self._config_with(
            feature_mappings=[{"feature_name": "content", "mapped_column_name": "text"}],
            available_features={
                "doc_id_hash": {
                    OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True,
                },
                "content": {
                    OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: False,
                },
            },
        )
        errors, _ = self._run_validate(config=config)
        assert any("mandatory" in e.lower() for e in errors)
        assert any("doc_id_hash" in e for e in errors)

    def test_multiple_mandatory_features_missing_all_reported(self):
        config = self._config_with(
            feature_mappings=[{"feature_name": "content", "mapped_column_name": "text"}],
            available_features={
                "doc_id_hash": {OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True},
                "embeddings": {OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True},
                "content": {OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: False},
            },
        )
        errors, _ = self._run_validate(config=config)
        assert any("doc_id_hash" in e and "embeddings" in e for e in errors)

    def test_skips_check_when_feature_mappings_empty(self):
        """No feature_mappings configured → skip the mandatory check entirely."""
        config = self._config_with(
            feature_mappings=[],
            available_features={
                "doc_id_hash": {OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True},
            },
        )
        errors, _ = self._run_validate(config=config)
        mandatory_errors = [e for e in errors if "mandatory" in e.lower()]
        assert not mandatory_errors

    def test_skips_check_when_available_features_empty(self):
        """No available_features in config → skip the mandatory check entirely."""
        config = self._config_with(
            feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "pk"}],
            available_features={},
        )
        errors, _ = self._run_validate(config=config)
        mandatory_errors = [e for e in errors if "mandatory" in e.lower()]
        assert not mandatory_errors


# ---------------------------------------------------------------------------
# Shared helper — builds an operator with a fully mocked adapter
# ---------------------------------------------------------------------------


def _make_operator_with_mock_adapter(extra_config: dict | None = None) -> tuple["VectorDBOperator", Mock]:
    """Return (operator, mock_adapter) with VectorStoreFactory.create patched."""
    mock_adapter = Mock()
    mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
    mock_adapter.index_exists.return_value = False
    mock_adapter.index_documents.return_value = (0, [])
    mock_adapter.refresh_index.return_value = None

    base = {
        OperatorConstants.Config.PROVIDER: "opensearch",
        OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
        OperatorConstants.Config.AVAILABLE_FEATURES: {
            "embeddings": {
                OperatorConstants.Misc.TYPE: "vector",
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
            }
        },
        OperatorConstants.Config.FEATURE_MAPPINGS: [
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
        ],
    }
    if extra_config:
        base.update(extra_config)

    with patch(
        "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
    ):
        op = VectorDBOperator(base)
    return op, mock_adapter


# ---------------------------------------------------------------------------
# __init__ — branch-specific config paths (this PR)
# ---------------------------------------------------------------------------


class TestConnectionLabel:
    """The optional ``connection`` label is validated and has no effect on the write path."""

    @staticmethod
    def _config(*, connection: Any = None, with_connection: bool = True) -> dict:
        config: dict[str, Any] = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "test_index", "host": "localhost"},
        }
        if with_connection:
            config[OperatorConstants.VectorDB.CONNECTION] = connection
        return config

    @staticmethod
    def _validate(*, config: dict) -> list[str]:
        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(config)
        errors: list[str] = []
        operator.validate(errors=errors, warnings=[], available_features=[])
        return [error for error in errors if OperatorConstants.VectorDB.CONNECTION in error]

    @pytest.mark.parametrize("label", ["opensearch-prod", "a", "OS_1.eu-west", "9cluster", "x" * 64])
    def test_valid_label_is_accepted(self, label):
        assert self._validate(config=self._config(connection=label)) == []

    def test_node_without_label_is_unchanged(self):
        assert self._validate(config=self._config(with_connection=False)) == []

    def test_null_label_counts_as_absent(self):
        assert self._validate(config=self._config(connection=None)) == []

    @pytest.mark.parametrize(
        "label",
        [
            "https://user:pass@host:9200",  # pragma: allowlist secret
            "${SECRET_HOST}",
            "$SECRET_HOST",
            "",
            "-leading-dash",
            "has space",
            "x" * 65,
            12,
            True,
            ["opensearch-prod"],
            "opensearch-prod\n",
            ".leading-dot",
            "_leading_underscore",
        ],
    )
    def test_unusable_label_is_rejected_without_echo(self, label):
        errors = self._validate(config=self._config(connection=label))

        assert len(errors) == 1
        assert str(label) not in errors[0] or str(label) == ""

    def test_reference_in_label_is_refused_naming_the_key(self):
        from docpipe.integrations.secrets.resolver import SecretResolutionError

        with pytest.raises(SecretResolutionError) as excinfo:
            self._validate(config=self._config(connection="vault://hashicorp/opensearch/prod#host"))

        assert OperatorConstants.VectorDB.CONNECTION in str(excinfo.value)
        assert "opensearch/prod" not in str(excinfo.value)

    def test_label_does_not_reach_the_adapter(self):
        with patch.object(VectorStoreFactory, "create") as create:
            create.return_value = MagicMock()
            VectorDBOperator(self._config(connection="opensearch-prod"))
            with_label = create.call_args
            create.reset_mock()
            VectorDBOperator(self._config(with_connection=False))
            without_label = create.call_args

        assert with_label == without_label
        assert OperatorConstants.VectorDB.CONNECTION not in with_label.kwargs

    def test_metadata_lists_the_label_as_optional_string(self):
        attribute = VectorDBOperator.get_metadata()["attributes"][OperatorConstants.VectorDB.CONNECTION]

        assert attribute[OperatorConstants.Config.REQUIRED] is False
        assert attribute[OperatorConstants.Misc.TYPE] == "string"
        assert attribute[OperatorConstants.Config.DESCRIPTION]


class TestVectorDBOperatorInitConfig:
    """__init__ config extraction paths added/changed in this branch."""

    def test_add_sparse_vector_forwarded_to_adapter_config(self):
        """add_sparse_vector in config is forwarded into provider_config passed to the adapter factory."""
        captured = {}

        def capture_create(name, **kwargs):
            captured.update(kwargs)
            m = Mock()
            m.detect_all_vector_dimensions.return_value = {}
            m.index_exists.return_value = False
            m.index_documents.return_value = (0, [])
            m.refresh_index.return_value = None
            return m

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True,
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", side_effect=capture_create
        ):
            VectorDBOperator(config)

        assert captured.get(OperatorConstants.VectorDB.ADD_SPARSE_VECTOR) is True

    def test_schema_template_path_forwarded_to_adapter_config(self):
        """schema_template_path in config is forwarded into provider_config passed to the adapter factory."""
        captured = {}

        def capture_create(name, **kwargs):
            captured.update(kwargs)
            m = Mock()
            m.detect_all_vector_dimensions.return_value = {}
            m.index_exists.return_value = False
            m.index_documents.return_value = (0, [])
            m.refresh_index.return_value = None
            return m

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            "schema_template_path": "/tmp/schema.json",
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", side_effect=capture_create
        ):
            VectorDBOperator(config)

        assert captured.get("schema_template_path") == "/tmp/schema.json"

    def test_opensearch_import_error_falls_back_gracefully(self):
        """ImportError during OpenSearch eager registration is caught and logged, not raised."""
        with patch.dict("sys.modules", {"docpipe.core.operators.vectordb.adapters.outbound.opensearch.adapter": None}):
            # Re-importing the module would raise — the try/except at module level means the
            # operator is still constructable with a mocked factory.
            with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create"):
                op = VectorDBOperator(
                    {
                        OperatorConstants.Config.PROVIDER: "opensearch",
                        OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
                    }
                )
            assert op.provider == "opensearch"


# ---------------------------------------------------------------------------
# transform() — error / edge-case paths
# ---------------------------------------------------------------------------


class TestVectorDBOperatorTransformEdgeCases:
    """transform() branches not covered by existing tests."""

    def _table_with_embeddings(self, *, doc_ids: list) -> pa.Table:
        return pa.table(
            {
                "doc_id_hash": doc_ids,
                "embeddings": [Mock() for _ in doc_ids],
            }
        )

    def test_transform_no_vector_columns_dense_mode_returns_failed(self, basic_config):
        """Dense-only mode with no vector-typed available_features → FAILED status."""
        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "doc_id_hash": {
                    OperatorConstants.Misc.TYPE: "string",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: [{"feature_name": "doc_id_hash", "mapped_column_name": "pk"}],
        }
        mock_adapter = Mock()
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(config)

        table = pa.table({"doc_id_hash": ["doc1"]})
        _, metadata = op.transform(table)
        assert metadata["node_status"] == "Failed"

    def test_transform_dimension_detection_fails_returns_failed(self, basic_config):
        """detect_all_vector_dimensions returns {} in dense mode → FAILED status."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.detect_all_vector_dimensions.return_value = {}

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2]]})
        _, metadata = op.transform(table)
        assert metadata["node_status"] == "Failed"

    def test_transform_index_creation_failure_marks_all_docs_failed(self, basic_config):
        """Exception during create_index marks all documents as failed."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_exists.return_value = False
        mock_adapter.create_index.side_effect = RuntimeError("connection refused")

        table = pa.table({"doc_id_hash": ["doc1", "doc2"], "embeddings": [[0.1], [0.2]]})
        _, metadata = op.transform(table)

        assert metadata["node_status"] == "Failed"
        assert metadata["processed_docs"] == 0
        assert metadata["failed_docs_count"] == 2

    def test_transform_null_doc_id_row_is_skipped(self, basic_config):
        """Rows where doc_id_hash is null are skipped, not failed."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (1, [])

        table = pa.table(
            {
                "doc_id_hash": pa.array([None, "doc2"], type=pa.string()),
                "embeddings": [[0.1], [0.2]],
            }
        )
        _, metadata = op.transform(table)
        assert metadata.get("skipped_docs_count", 0) >= 1

    def test_transform_refresh_index_exception_is_warned_not_failed(self, basic_config):
        """refresh_index() raising does not change the final status to Failed."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (1, [])
        mock_adapter.refresh_index.side_effect = RuntimeError("refresh failed")

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1]]})
        _, metadata = op.transform(table)
        assert metadata.get("node_status") != "Failed"

    def test_transform_table_with_id_column_builds_hash_to_id_map(self):
        """Table with both doc_id_hash and id columns — hash-to-id mapping is built (lines 213-215)."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (2, [])

        table = pa.table(
            {
                "doc_id_hash": ["hash1", "hash2"],
                "id": ["orig_id_1", "orig_id_2"],
                "embeddings": [[0.1], [0.2]],
            }
        )
        _, metadata = op.transform(table)
        assert metadata["processed_docs"] == 2

    def test_transform_index_documents_exception_marks_all_docs_failed(self):
        """index_documents() raising marks all documents as failed (lines 538-557)."""
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.side_effect = RuntimeError("bulk write error")

        table = pa.table({"doc_id_hash": ["doc1", "doc2"], "embeddings": [[0.1], [0.2]]})
        _, metadata = op.transform(table)

        assert metadata["node_status"] == "Failed"
        assert metadata["processed_docs"] == 0

    def test_transform_sparse_only_mode_no_dense_vectors(self):
        """add_sparse_vector=True with no dense vector columns → pure sparse mode, no dimension detection."""
        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True,
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "doc_id_hash": {
                    OperatorConstants.Misc.TYPE: "string",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: {"doc_id_hash": "pk"},
        }
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (1, [])
        mock_adapter.refresh_index.return_value = None

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(config)

        table = pa.table({"doc_id_hash": ["doc1"]})
        _, metadata = op.transform(table)

        mock_adapter.detect_all_vector_dimensions.assert_not_called()
        assert metadata.get("node_status") != "Failed"


class TestVectorDBOperatorIndexCreationFailure:
    """Test transform() when index creation fails."""

    def test_index_creation_failure_marks_all_docs_failed(self, basic_config, sample_table):
        """When create_index raises, all documents are marked failed."""
        mock_adapter = MagicMock()
        mock_adapter.index_exists.return_value = False
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.create_index.side_effect = Exception("Connection refused")

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(basic_config)
            _result_tables, metadata = operator.transform(sample_table)

        assert metadata["node_status"] == "Failed"
        assert metadata["failed_docs_count"] == 3

    def test_schema_validation_failure_marks_all_docs_failed(self, basic_config, sample_table):
        """When validate_existing_schema raises, all documents are marked failed."""
        mock_adapter = MagicMock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.validate_existing_schema.side_effect = ValueError("Dimension mismatch")

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(basic_config)
            _result_tables, metadata = operator.transform(sample_table)

        assert metadata["node_status"] == "Failed"


class TestVectorDBOperatorMissingDocId:
    """Test rows with missing doc_id are skipped."""

    def test_row_with_null_doc_id_is_skipped(self, basic_config):
        mock_adapter = MagicMock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.validate_existing_schema = MagicMock()
        mock_adapter.index_documents.return_value = (1, [])

        table = pa.table(
            {
                "doc_id_hash": [None, "valid_hash"],
                "content": ["text1", "text2"],
                "embeddings": [
                    np.random.rand(384).tolist(),
                    np.random.rand(384).tolist(),
                ],
            }
        )

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(basic_config)
            _result_tables, metadata = operator.transform(table)

        assert metadata["skipped_docs_count"] >= 1


class TestVectorDBOperatorNoVectorColumns:
    """Test dense-only mode fails gracefully when no vector columns found."""

    def test_no_vector_columns_fails_with_status(self, basic_config, sample_table):
        config = dict(basic_config)
        config["available_features"] = {
            "doc_id_hash": {"available_for_vector_db": True, "type": "string"},
            "content": {"available_for_vector_db": True, "type": "string"},
        }

        mock_adapter = MagicMock()
        mock_adapter.index_exists.return_value = False

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            operator = VectorDBOperator(config)
            _result_tables, metadata = operator.transform(sample_table)

        assert metadata["node_status"] == "Failed"


class TestVectorDBOperatorGetMetadataProviders:
    """Test that get_metadata includes providers schema for opensearch and milvus."""

    def test_metadata_provider_config_has_providers(self):
        config = {
            "provider": "opensearch",
            "provider_config": {
                "index_name": "test_index",
                "host": "localhost",
            },
        }
        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(config)
            metadata = operator.get_metadata()

        attributes = metadata["attributes"]
        provider_config = attributes["provider_config"]
        assert "providers" in provider_config
        assert "opensearch" in provider_config["providers"]
        assert "milvus" in provider_config["providers"]
        assert "weaviate" in provider_config["providers"]


class TestVectorDBOperatorWeaviateMetadata:
    """Weaviate is published in operator metadata."""

    @pytest.fixture
    def metadata(self):
        return VectorDBOperator.get_metadata()

    def test_provider_valid_values_include_weaviate(self, metadata):
        provider = metadata["attributes"]["provider"]
        assert "weaviate" in provider["valid_values"]
        assert "weaviate" in provider["description"].lower()

    def test_operator_description_mentions_weaviate(self, metadata):
        assert "Weaviate" in metadata["description"]

    def test_weaviate_provider_config_schema(self, metadata):
        props = metadata["attributes"]["provider_config"]["providers"]["weaviate"]["properties"]
        assert props["collection_name"]["required"] is True
        assert set(props["index_type"]["valid_values"]) == {"hnsw", "flat", "dynamic"}
        assert set(props["distance_metric"]["valid_values"]) == {
            "cosine",
            "dot",
            "l2-squared",
            "manhattan",
            "hamming",
        }

    @pytest.mark.parametrize("field_name", ["api_key", "bearer_token", "password"])
    def test_weaviate_credentials_are_sensitive(self, metadata, field_name):
        props = metadata["attributes"]["provider_config"]["providers"]["weaviate"]["properties"]
        assert props[field_name]["sensitive"] is True


class TestVectorDBOperatorSingleStoreMetadata:
    """SingleStore is published in operator metadata."""

    @pytest.fixture
    def metadata(self):
        return VectorDBOperator.get_metadata()

    def test_provider_valid_values_include_singlestore(self, metadata):
        provider = metadata["attributes"]["provider"]
        assert {"opensearch", "milvus", "weaviate", "singlestore"} <= set(provider["valid_values"])
        assert "singlestore" in provider["description"].lower()

    def test_operator_description_mentions_singlestore(self, metadata):
        assert "SingleStore" in metadata["description"]

    def test_singlestore_provider_config_schema(self, metadata):
        props = metadata["attributes"]["provider_config"]["providers"]["singlestore"]["properties"]
        assert props["database"]["required"] is True
        assert props["table_name"]["required"] is True
        assert props["host"]["default"] == "localhost"
        assert props["port"]["default"] == 3306
        assert props["user"]["default"] == "root"
        assert set(props["ssl_mode"]["valid_values"]) == {"disable", "require", "verify_ca", "verify_identity"}
        assert set(props["distance_metric"]["valid_values"]) == {"dot_product", "euclidean_distance"}
        assert set(props["index_type"]["valid_values"]) == {"hnsw_flat", "ivf_flat", "flat"}

    def test_singlestore_password_is_sensitive(self, metadata):
        props = metadata["attributes"]["provider_config"]["providers"]["singlestore"]["properties"]
        assert props["password"]["sensitive"] is True
        assert props["user"].get("sensitive") is not True

    def test_singlestore_secret_fields_are_declared(self, metadata):
        assert metadata["secret_fields_by_provider"]["provider"]["singlestore"] == ["provider_config.password"]

    def test_other_providers_are_unchanged(self, metadata):
        providers = metadata["attributes"]["provider_config"]["providers"]
        assert "collection_name" in providers["weaviate"]["properties"]
        assert "table_name" not in providers["weaviate"]["properties"]
        assert "table_name" not in providers["opensearch"]["properties"]


class TestVectorDBOperatorChunkFailureAttribution:
    """Failed chunks are attributed to their parent document; the adapter is always closed."""

    def test_failed_chunk_marks_parent_document_failed(self):
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index: f"{file_id}_{chunk_index}"
        mock_adapter.index_documents.return_value = (
            0,
            [{"index": {"_id": "doc1_0", "error": {"reason": "bad property"}}}],
        )

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2]]})
        _, metadata = op.transform(table)

        assert metadata[Metrics.External.CHUNKS_FAILED_TO_INDEX] == 1
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        failed = metadata[Metrics.External.FAILED_DOCS]
        assert [entry["reason"] for entry in failed] == ["One or more chunks failed to index"]

    def test_adapter_exception_during_transform_still_closes_adapter(self):
        op, mock_adapter = _make_operator_with_mock_adapter()
        mock_adapter.index_documents.side_effect = RuntimeError("boom")

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2]]})
        op.transform(table)

        mock_adapter.close.assert_called_once()


class TestGeneratePositionalPk:
    """Tests for generate_positional_pk() from vectordb_utils."""

    def test_returns_expected_format(self) -> None:
        """PK must be a 128-char SHA3-512 hex digest followed by _chunk_{index}."""
        import hashlib

        pk = generate_positional_pk(file_id="file.pdf", chunk_index=0)
        file_hash = hashlib.sha3_512(b"file.pdf").hexdigest()
        assert pk == f"{file_hash}_chunk_0"

    def test_different_files_same_index_produce_different_pks(self) -> None:
        """Two files at the same chunk position must not collide."""
        pk1 = generate_positional_pk(file_id="/docs/file_a.pdf", chunk_index=0)
        pk2 = generate_positional_pk(file_id="/docs/file_b.pdf", chunk_index=0)
        assert pk1 != pk2

    def test_same_file_different_indices_produce_different_pks(self) -> None:
        """Different chunk positions in the same file must produce different PKs."""
        pk1 = generate_positional_pk(file_id="/docs/file.pdf", chunk_index=0)
        pk2 = generate_positional_pk(file_id="/docs/file.pdf", chunk_index=1)
        assert pk1 != pk2

    def test_deterministic(self) -> None:
        """Same inputs must always produce the same PK."""
        pk1 = generate_positional_pk(file_id="file.pdf", chunk_index=3)
        pk2 = generate_positional_pk(file_id="file.pdf", chunk_index=3)
        assert pk1 == pk2

    def test_handles_zero_index(self) -> None:
        """Chunk index 0 is valid and must not raise."""
        pk = generate_positional_pk(file_id="file.pdf", chunk_index=0)
        assert "_chunk_0" in pk

    def test_handles_special_characters_in_file_id(self) -> None:
        """Special characters in file_id must not raise."""
        pk = generate_positional_pk(
            file_id="/path/with spaces/and-dashes/file (1).pdf",
            chunk_index=2,
        )
        assert "_chunk_2" in pk

    def test_content_change_does_not_change_pk(self) -> None:
        """PK must be identical regardless of chunk content — only position matters."""
        pk1 = generate_positional_pk(file_id="file.pdf", chunk_index=1)
        pk2 = generate_positional_pk(file_id="file.pdf", chunk_index=1)
        assert pk1 == pk2


class TestGenerateCompositePk:
    """Tests for generate_composite_pk() from vectordb_utils."""

    def test_returns_expected_format(self) -> None:
        """PK must be two full 128-char SHA3-512 hex segments joined by underscore."""
        pk = generate_composite_pk(file_id="file.pdf", chunk_content="hello world")
        parts = pk.split("_")
        assert len(parts) == 2
        assert all(len(p) == 128 for p in parts)
        assert all(c in "0123456789abcdef" for p in parts for c in p)

    def test_different_files_same_content_produce_different_pks(self) -> None:
        """Two files with identical content must not collide."""
        pk1 = generate_composite_pk(file_id="/docs/file_a.pdf", chunk_content="same text")
        pk2 = generate_composite_pk(file_id="/docs/file_b.pdf", chunk_content="same text")
        assert pk1 != pk2

    def test_same_file_different_content_produces_different_pks(self) -> None:
        """Different chunks of the same file must produce different PKs."""
        pk1 = generate_composite_pk(file_id="/docs/file.pdf", chunk_content="chunk one")
        pk2 = generate_composite_pk(file_id="/docs/file.pdf", chunk_content="chunk two")
        assert pk1 != pk2

    def test_deterministic(self) -> None:
        """Same inputs must always produce the same PK."""
        pk1 = generate_composite_pk(file_id="file.pdf", chunk_content="text")
        pk2 = generate_composite_pk(file_id="file.pdf", chunk_content="text")
        assert pk1 == pk2

    def test_matches_expected_hash_values(self) -> None:
        """PK must equal the full SHA3-512 hex pair."""
        import hashlib

        file_id = "/path/to/doc.pdf"
        chunk_content = "some chunk text"
        fh = hashlib.sha3_512(file_id.encode()).hexdigest()
        ch = hashlib.sha3_512(chunk_content.encode()).hexdigest()
        expected = f"{fh}_{ch}"
        assert generate_composite_pk(file_id=file_id, chunk_content=chunk_content) == expected

    def test_handles_empty_strings(self) -> None:
        """Empty inputs are valid — SHA3-512 of empty string is well-defined."""
        pk = generate_composite_pk(file_id="", chunk_content="")
        assert len(pk) == 257  # 128 + "_" + 128

    def test_handles_special_characters_in_file_id(self) -> None:
        """Special characters in file_id must not raise."""
        pk = generate_composite_pk(
            file_id="/path/with spaces/and-dashes/file (1).pdf",
            chunk_content="text",
        )
        assert len(pk) == 257  # 128 + "_" + 128


class TestStalePkCleanup:
    """Tests for stale PK cleanup logic in VectorDBOperator.transform()."""

    @pytest.fixture
    def mock_adapter(self):
        adapter = MagicMock()
        adapter.index_exists.return_value = False
        adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        adapter.index_documents.return_value = (1, [])
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.delete_documents_by_ids.return_value = (0, 0)
        return adapter

    @pytest.fixture
    def stale_cleanup_config(self):
        return {
            "provider": "opensearch",
            "provider_config": {"index_name": "test_index"},
            "available_features": {
                "doc_id_hash": {
                    "type": "string",
                    "available_for_vector_db": True,
                    "mandatory_for_vector_db": True,
                    "is_primary": True,
                },
                "embeddings": {
                    "type": "vector",
                    "available_for_vector_db": True,
                    "mandatory_for_vector_db": True,
                },
            },
            "feature_mappings": {"doc_id_hash": "doc_id_hash", "embeddings": "embeddings"},
        }

    @pytest.fixture
    def chunked_table(self):
        import pyarrow as pa

        return pa.table(
            {
                "id": ["/docs/file_a.pdf"],
                "doc_id_hash": ["abc123"],
                "content": ["full doc text"],
                "chunked_content": [[{"chunk": "chunk one"}, {"chunk": "chunk two"}]],
                "embeddings": [[[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]],
            }
        )

    def test_no_cleanup_when_no_existing_pks(self, mock_adapter, stale_cleanup_config, chunked_table) -> None:
        """When the store has no existing PKs, delete_documents_by_ids must not be called."""
        mock_adapter.get_chunk_ids_for_documents.return_value = {}
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        mock_adapter.delete_documents_by_ids.assert_not_called()

    def test_stale_pks_are_deleted_before_insert(self, mock_adapter, stale_cleanup_config, chunked_table) -> None:
        """PKs present in the store but absent from the new run must be deleted."""
        stale_pk = "old_stale_pk_that_no_longer_exists"
        # Existing PKs are keyed by stable file ID (the 'id' column value).
        mock_adapter.get_chunk_ids_for_documents.return_value = {"/docs/file_a.pdf": {stale_pk}}
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        mock_adapter.delete_documents_by_ids.assert_called_once()
        deleted = mock_adapter.delete_documents_by_ids.call_args[0][0]
        assert stale_pk in deleted

    def test_existing_pks_are_deleted_before_reinsert(self, mock_adapter, stale_cleanup_config, chunked_table) -> None:
        """All existing PKs for a file are deleted before re-inserting (delete-then-insert upsert)."""
        pk0 = "existing_pk_0"
        pk1 = "existing_pk_1"
        mock_adapter.get_chunk_ids_for_documents.return_value = {"/docs/file_a.pdf": {pk0, pk1}}
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        mock_adapter.delete_documents_by_ids.assert_called_once()
        deleted = mock_adapter.delete_documents_by_ids.call_args[0][0]
        assert pk0 in deleted
        assert pk1 in deleted

    def test_failed_stale_deletions_are_warned_and_insert_proceeds(
        self, mock_adapter, stale_cleanup_config, chunked_table
    ) -> None:
        """Deletions the store reports as failed are logged with their count and do not block the insert."""
        mock_adapter.get_chunk_ids_for_documents.return_value = {"/docs/file_a.pdf": {"stale_a", "stale_b"}}
        mock_adapter.delete_documents_by_ids.return_value = (0, 2)
        with (
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
                return_value=mock_adapter,
            ),
            patch("docpipe.core.operators.vectordb.vectordb_operator.logger") as mock_logger,
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        warnings = [call.args for call in mock_logger.warning.call_args_list]
        assert any("could not be deleted" in args[0] and args[1] == 2 for args in warnings)
        mock_adapter.index_documents.assert_called_once()

    def test_no_warning_when_all_stale_deletions_succeed(
        self, mock_adapter, stale_cleanup_config, chunked_table
    ) -> None:
        mock_adapter.get_chunk_ids_for_documents.return_value = {"/docs/file_a.pdf": {"stale_a"}}
        mock_adapter.delete_documents_by_ids.return_value = (1, 0)
        with (
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
                return_value=mock_adapter,
            ),
            patch("docpipe.core.operators.vectordb.vectordb_operator.logger") as mock_logger,
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        assert not any("could not be deleted" in call.args[0] for call in mock_logger.warning.call_args_list)

    def test_insert_proceeds_even_if_cleanup_raises(self, mock_adapter, stale_cleanup_config, chunked_table) -> None:
        """A failure in stale PK cleanup must not prevent index_documents from being called."""
        mock_adapter.get_chunk_ids_for_documents.side_effect = Exception("network error")
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=mock_adapter
        ):
            op = VectorDBOperator(stale_cleanup_config)
            op.transform(chunked_table)
        mock_adapter.index_documents.assert_called_once()


class TestChunkPkBranching:
    """Tests verifying that transform() picks the correct PK method based on adapter.ADAPTER_NAME."""

    @pytest.fixture
    def branching_config(self):
        return {
            "provider": "opensearch",
            "provider_config": {"index_name": "test_index"},
            "available_features": {
                "doc_id_hash": {
                    "type": "string",
                    "available_for_vector_db": True,
                    "mandatory_for_vector_db": True,
                },
                "embeddings": {
                    "type": "vector",
                    "available_for_vector_db": True,
                    "mandatory_for_vector_db": True,
                },
            },
            "feature_mappings": {"doc_id_hash": "doc_id_hash", "embeddings": "embeddings"},
        }

    @pytest.fixture
    def chunked_table(self):
        return pa.table(
            {
                "id": ["/docs/file_a.pdf"],
                "doc_id_hash": ["abc123"],
                "content": ["full doc text"],
                "chunked_content": [[{"chunk": "chunk one"}, {"chunk": "chunk two"}]],
                "embeddings": [[[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]]],
            }
        )

    def test_opensearch_adapter_uses_positional_pk(self, branching_config, chunked_table) -> None:
        """Adapter configured with positional strategy produces hash_chunk_{index} PKs."""
        mock_adapter = MagicMock()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content: (
            generate_positional_pk(file_id=file_id, chunk_index=chunk_index)
        )
        mock_adapter.index_exists.return_value = False
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_documents.return_value = (2, [])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(branching_config)
            op.transform(chunked_table)

        documents_arg = mock_adapter.index_documents.call_args[0][0]
        chunk_pks = [pk for pk, _ in documents_arg]
        expected_pk0 = generate_positional_pk(file_id="/docs/file_a.pdf", chunk_index=0)
        expected_pk1 = generate_positional_pk(file_id="/docs/file_a.pdf", chunk_index=1)
        assert chunk_pks == [expected_pk0, expected_pk1]

    def test_non_opensearch_adapter_uses_composite_pk(self, branching_config, chunked_table) -> None:
        """Adapter configured with content-hash strategy produces file_hash_content_hash PKs."""
        mock_adapter = MagicMock()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content: (
            generate_composite_pk(file_id=file_id, chunk_content=chunk_content)
        )
        mock_adapter.index_exists.return_value = False
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_documents.return_value = (2, [])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(branching_config)
            op.transform(chunked_table)

        documents_arg = mock_adapter.index_documents.call_args[0][0]
        chunk_pks = [pk for pk, _ in documents_arg]
        expected_pk0 = generate_composite_pk(file_id="/docs/file_a.pdf", chunk_content="chunk one")
        expected_pk1 = generate_composite_pk(file_id="/docs/file_a.pdf", chunk_content="chunk two")
        assert chunk_pks == [expected_pk0, expected_pk1]


# ---------------------------------------------------------------------------
# _build_doc_id_mappings
# ---------------------------------------------------------------------------


class TestBuildDocIdMappings:
    """Direct unit tests for the columnar _build_doc_id_mappings."""

    @pytest.fixture
    def op(self):
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create"):
            return VectorDBOperator(
                {
                    OperatorConstants.Config.PROVIDER: "opensearch",
                    OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
                }
            )

    def test_builds_all_mappings(self, op):
        table = pa.table({"doc_id_hash": ["h1"], "id": ["f1"], "name": ["doc.pdf"]})
        unique_doc_ids, doc_hash_to_id, doc_hash_to_name, file_ids = op._build_doc_id_mappings(table=table)
        assert unique_doc_ids == {"h1"}
        assert doc_hash_to_id == {"h1": "f1"}
        assert file_ids == {"f1"}
        assert doc_hash_to_name == {"h1": "doc.pdf"}

    def test_null_original_id_falls_back_to_document_id(self, op):
        table = pa.table({"doc_id_hash": ["h1"], "id": pa.array([None], type=pa.string())})
        unique_doc_ids, doc_hash_to_id, _, file_ids = op._build_doc_id_mappings(table=table)
        assert unique_doc_ids == {"h1"}
        assert doc_hash_to_id == {"h1": "h1"}
        assert file_ids == {"h1"}

    def test_null_name_not_added_to_name_map(self, op):
        table = pa.table({"doc_id_hash": ["h1"], "name": pa.array([None], type=pa.string())})
        _, _, doc_hash_to_name, _ = op._build_doc_id_mappings(table=table)
        assert doc_hash_to_name == {}

    def test_no_id_col_falls_back_to_document_id(self, op):
        table = pa.table({"doc_id_hash": ["h1"]})
        unique_doc_ids, doc_hash_to_id, _, file_ids = op._build_doc_id_mappings(table=table)
        assert unique_doc_ids == {"h1"}
        assert doc_hash_to_id == {"h1": "h1"}
        assert file_ids == {"h1"}

    def test_rows_with_empty_doc_hash_are_skipped(self, op):
        table = pa.table({"doc_id_hash": ["h1", None, ""], "id": ["f1", "f2", "f3"]})
        unique_doc_ids, _, _, file_ids = op._build_doc_id_mappings(table=table)
        assert unique_doc_ids == {"h1"}
        assert file_ids == {"f1"}

    def test_missing_doc_id_column_returns_empty(self, op):
        table = pa.table({"other": ["x"]})
        assert op._build_doc_id_mappings(table=table) == (set(), {}, {}, set())


# ---------------------------------------------------------------------------
# _resolve_vector_dimensions — sparse + dense path
# ---------------------------------------------------------------------------


class TestResolveVectorDimensionsSparse:
    """Covers the sparse+dense branch of _resolve_vector_dimensions (lines 363-368)."""

    def test_sparse_with_dense_columns_detects_dimensions(self):
        mock_adapter = Mock()
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 384}
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (0, [])
        mock_adapter.refresh_index.return_value = None

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True,
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: [{"feature_name": "embeddings", "mapped_column_name": "vec"}],
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2]]})
        metadata: dict = {}
        vec_cols, dim_map = op._resolve_vector_dimensions(table=table, metadata=metadata)

        mock_adapter.detect_all_vector_dimensions.assert_called_once()
        assert dim_map == {"embeddings": 384}
        assert vec_cols == ["embeddings"]
        assert metadata.get("node_status") != "Failed"


# ---------------------------------------------------------------------------
# _prepare_file_based_chunks
# ---------------------------------------------------------------------------


class TestPrepareFileBasedChunks:
    """Direct unit tests for _prepare_file_based_chunks."""

    @pytest.fixture
    def op(self):
        mock_adapter = Mock()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content: (
            f"{file_id}_{chunk_index}"
        )
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            return VectorDBOperator(
                {
                    OperatorConstants.Config.PROVIDER: "opensearch",
                    OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
                }
            )

    def test_produces_one_chunk_per_yielded_item(self, op):
        import json

        chunk_data = [json.dumps({"chunk": "hello"}), json.dumps({"chunk": "world"})]
        # The memmap generator yields numpy arrays; .tolist() is called on each
        embeddings = iter([np.array([0.1, 0.2]), np.array([0.3, 0.4])])

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.yield_chunks_from_file",
            return_value=iter(chunk_data),
        ):
            result = op._prepare_file_based_chunks(
                row_data={"id": "file.pdf", "content": "full text"},
                doc_id="hash1",
                chunks_filepath="/tmp/chunks.bin",
                vector_column_generators={"embeddings": embeddings},
                id_column="id",
            )

        assert len(result) == 2
        pks = [pk for pk, _ in result]
        assert pks[0] == "file.pdf_0"
        assert pks[1] == "file.pdf_1"

    def test_chunk_text_set_on_content_column(self, op):
        import json

        chunk_data = [json.dumps({"chunk": "chunk text"})]
        embeddings = iter([np.array([0.1])])

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.yield_chunks_from_file",
            return_value=iter(chunk_data),
        ):
            result = op._prepare_file_based_chunks(
                row_data={"id": "file.pdf", "content": "original full text"},
                doc_id="hash1",
                chunks_filepath="/tmp/chunks.bin",
                vector_column_generators={"embeddings": embeddings},
                id_column="id",
            )

        _, row = result[0]
        assert row[OperatorConstants.Columns.DOC_COLUMN_DEFAULT] == "chunk text"

    def test_empty_chunk_text_does_not_overwrite_content(self, op):
        import json

        chunk_data = [json.dumps({"chunk": ""})]
        embeddings = iter([np.array([0.1])])

        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.yield_chunks_from_file",
            return_value=iter(chunk_data),
        ):
            result = op._prepare_file_based_chunks(
                row_data={"id": "f.pdf", "content": "original"},
                doc_id="hash1",
                chunks_filepath="/tmp/chunks.bin",
                vector_column_generators={"embeddings": embeddings},
                id_column="id",
            )

        _, row = result[0]
        assert row.get("content") == "original"


# ---------------------------------------------------------------------------
# _prepare_memory_based_chunks — empty chunk text path
# ---------------------------------------------------------------------------


class TestPrepareMemoryBasedChunks:
    """Direct unit tests for _prepare_memory_based_chunks."""

    @pytest.fixture
    def op(self):
        mock_adapter = Mock()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content: (
            f"{file_id}_{chunk_index}"
        )
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            return VectorDBOperator(
                {
                    OperatorConstants.Config.PROVIDER: "opensearch",
                    OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
                }
            )

    def test_empty_chunk_text_leaves_content_unchanged(self, op):
        row_data = {
            "id": "file.pdf",
            "content": "original",
            OperatorConstants.Columns.CHUNKED_CONTENT: [{"chunk": ""}],
        }
        result = op._prepare_memory_based_chunks(
            row_data=row_data,
            doc_id="h1",
            num_chunks=1,
            vector_column_data={},
            id_column="id",
        )
        _, chunk_row = result[0]
        assert chunk_row.get("content") == "original"

    def test_chunk_text_replaces_content_column(self, op):
        row_data = {
            "id": "file.pdf",
            "content": "original full text",
            OperatorConstants.Columns.CHUNKED_CONTENT: [{"chunk": "chunk one text"}],
        }
        result = op._prepare_memory_based_chunks(
            row_data=row_data,
            doc_id="h1",
            num_chunks=1,
            vector_column_data={},
            id_column="id",
        )
        _, chunk_row = result[0]
        assert chunk_row[OperatorConstants.Columns.DOC_COLUMN_DEFAULT] == "chunk one text"

    def test_embeddings_sliced_per_chunk(self, op):
        row_data = {
            "id": "file.pdf",
            OperatorConstants.Columns.CHUNKED_CONTENT: [{"chunk": "a"}, {"chunk": "b"}],
        }
        emb0 = [0.1, 0.2]
        emb1 = [0.3, 0.4]
        result = op._prepare_memory_based_chunks(
            row_data=row_data,
            doc_id="h1",
            num_chunks=2,
            vector_column_data={"embeddings": [emb0, emb1]},
            id_column="id",
        )
        assert result[0][1]["embeddings"] == emb0
        assert result[1][1]["embeddings"] == emb1

    def test_num_chunks_beyond_content_list_uses_empty_text(self, op):
        """num_chunks > len(chunked_content_list) → chunk_text stays empty."""
        row_data = {
            "id": "file.pdf",
            "content": "original",
            OperatorConstants.Columns.CHUNKED_CONTENT: [],
        }
        result = op._prepare_memory_based_chunks(
            row_data=row_data,
            doc_id="h1",
            num_chunks=2,
            vector_column_data={},
            id_column="id",
        )
        assert len(result) == 2
        for _, chunk_row in result:
            assert chunk_row.get("content") == "original"


# ---------------------------------------------------------------------------
# _collect_embedding_for_column
# ---------------------------------------------------------------------------


class TestCollectEmbeddingForColumn:
    """Direct unit tests for _collect_embedding_for_column."""

    @pytest.fixture
    def op(self):
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create"):
            return VectorDBOperator(
                {
                    OperatorConstants.Config.PROVIDER: "opensearch",
                    OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
                }
            )

    def test_file_based_registers_generator(self, op):
        from docpipe.core.constants.constants import DocpipeConstants

        filepath = "/tmp/emb.bin"
        embeddings_value = {DocpipeConstants.EMBEDDINGS_MEMMAP_FILE: filepath}
        filepaths: dict = {}
        generators: dict = {}

        fake_gen = iter([[0.1]])
        with (
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.read_embedding_metadata",
                return_value=3,
            ),
            patch(
                "docpipe.core.operators.vectordb.vectordb_operator.yield_embeddings_from_memmap_file",
                return_value=fake_gen,
            ),
        ):
            result = op._collect_embedding_for_column(
                vec_col="embeddings",
                embeddings_value=embeddings_value,
                doc_id="doc1",
                num_chunks=None,
                vector_column_data={},
                vector_column_filepaths=filepaths,
                vector_column_generators=generators,
            )

        assert filepaths["embeddings"] == filepath
        assert generators["embeddings"] is fake_gen
        assert result is None  # num_chunks unchanged for file-based

    def test_in_memory_sets_num_chunks(self, op):
        data: dict = {}
        result = op._collect_embedding_for_column(
            vec_col="embeddings",
            embeddings_value=[[0.1], [0.2], [0.3]],
            doc_id="doc1",
            num_chunks=None,
            vector_column_data=data,
            vector_column_filepaths={},
            vector_column_generators={},
        )
        assert result == 3
        assert data["embeddings"] == [[0.1], [0.2], [0.3]]

    def test_inconsistent_chunk_count_raises(self, op):
        with pytest.raises(ValueError, match="Inconsistent chunk counts"):
            op._collect_embedding_for_column(
                vec_col="embeddings_alt",
                embeddings_value=[[0.1], [0.2]],  # 2 chunks
                doc_id="doc1",
                num_chunks=3,  # already set to 3 → mismatch
                vector_column_data={},
                vector_column_filepaths={},
                vector_column_generators={},
            )

    def test_unrecognised_value_type_returns_num_chunks_unchanged(self, op):
        """A value that is neither a dict nor a list is silently ignored."""
        result = op._collect_embedding_for_column(
            vec_col="embeddings",
            embeddings_value="not_a_list",
            doc_id="doc1",
            num_chunks=5,
            vector_column_data={},
            vector_column_filepaths={},
            vector_column_generators={},
        )
        assert result == 5


# ---------------------------------------------------------------------------
# _prepare_documents — exception path
# ---------------------------------------------------------------------------


class TestPrepareDocumentsExceptionPath:
    """Row-level exception in _prepare_documents is caught and recorded as failure."""

    def test_row_exception_records_failed_document(self):
        mock_adapter = Mock()
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_exists.return_value = False
        mock_adapter.index_documents.return_value = (0, [])
        mock_adapter.refresh_index.return_value = None

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: [{"feature_name": "embeddings", "mapped_column_name": "vec"}],
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        # Patch _extract_chunks_for_row to blow up on first call only
        call_count = {"n": 0}

        def boom(**kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("simulated row error")
            return

        op._extract_chunks_for_row = boom

        table = pa.table(
            {
                "doc_id_hash": ["doc1", "doc2"],
                "embeddings": [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
            }
        )
        _, metadata = op.transform(table)
        assert metadata["failed_docs_count"] >= 1

    def test_memmap_chunks_without_embeddings_column_fail_with_actionable_reason(self):
        op, _ = _make_operator_with_mock_adapter()
        metadata = op.create_base_metadata(total_docs_count=1)
        table = pa.table(
            {
                "doc_id_hash": ["doc1"],
                OperatorConstants.Columns.CHUNKED_CONTENT: [{DocpipeConstants.CHUNKS_MEMMAP_FILE: "/tmp/chunks.bin"}],
            }
        )

        documents, _ = op._prepare_documents(
            table=table, vector_columns=["embeddings"], doc_hash_to_id={}, metadata=metadata
        )

        assert documents == []
        assert metadata["failed_docs_count"] == 1
        reasons = " ".join(str(v) for v in metadata.values())
        assert "memory-mapped chunks require an embeddings column" in reasons


# ---------------------------------------------------------------------------
# _index_and_record_results — failed chunk tracking
# ---------------------------------------------------------------------------


class TestIndexAndRecordResultsFailedChunks:
    """Chunk-level failures are mapped back to their parent documents."""

    def test_failed_chunk_increments_failed_docs(self):
        mock_adapter = Mock()
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_exists.return_value = False
        mock_adapter.refresh_index.return_value = None

        # Simulate one chunk failing
        failed_chunk = {"index": {"_id": "chunk_pk_1", "error": {"reason": "mapping error"}}}
        mock_adapter.index_documents.return_value = (1, [failed_chunk])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: [{"feature_name": "embeddings", "mapped_column_name": "vec"}],
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        # Two docs; chunk_pk_1 belongs to doc1, chunk_pk_2 belongs to doc2
        table = pa.table(
            {
                "doc_id_hash": ["doc1", "doc2"],
                "embeddings": [[0.1, 0.2, 0.3], [0.4, 0.5, 0.6]],
            }
        )
        _, metadata = op.transform(table)

        assert metadata["chunks_failed_to_index"] == 1
        assert metadata["chunks_indexed_successfully"] == 1
        assert metadata["total_chunks_to_index"] == 2
        assert metadata["failed_docs_count"] >= 1

    def test_chunk_failure_with_unknown_id_logged_not_crashed(self):
        """A failed chunk whose _id maps to nothing does not crash — no doc is marked failed."""
        mock_adapter = Mock()
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_exists.return_value = False
        mock_adapter.refresh_index.return_value = None

        # _id resolves to itself (not in chunk_id_to_doc_id) — original_doc_id is a non-empty string
        # so the behaviour is: it's added to failed_doc_ids but record_failed_document
        # is called with the same unknown id. Just verify no exception is raised.
        failed_chunk = {"index": {"_id": "completely_unknown_pk", "error": {"reason": "oops"}}}
        mock_adapter.index_documents.return_value = (1, [failed_chunk])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            OperatorConstants.Config.FEATURE_MAPPINGS: [{"feature_name": "embeddings", "mapped_column_name": "vec"}],
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        table = pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2, 0.3]]})
        _, metadata = op.transform(table)
        # No crash — metadata is well-formed
        assert "chunks_failed_to_index" in metadata

    def test_unchunked_doclang_content_converted_to_markdown(self):
        """Test that unchunked documents with doc_format=doclang are converted to clean markdown before indexing."""
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_documents.return_value = (1, [])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            "doc_format": "doclang",
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        xml_content = '<doclang version="0.7">\n  <text>Hello World from DocLang</text>\n</doclang>'
        table = pa.table(
            {
                "id": ["doc1"],
                "doc_id_hash": ["doc1_hash"],
                "content": [xml_content],
                "embeddings": [[0.1, 0.2, 0.3]],
            }
        )
        _, metadata = op.transform(table)

        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        assert mock_adapter.index_documents.called
        indexed_docs = mock_adapter.index_documents.call_args[0][0]
        assert len(indexed_docs) == 1
        # Check that indexed content has XML tags stripped / converted
        _doc_pk, doc_data = indexed_docs[0]
        indexed_content = doc_data.get("content")
        assert "<doc>" not in indexed_content
        assert "Hello World from DocLang" in indexed_content

    def test_chunked_metadata_preservation(self):
        """Test that spatial and chunk metadata from chunked_content are extracted into indexed document payload."""
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_documents.return_value = (1, [])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}
        mock_adapter.generate_chunk_pk.return_value = "pk_chunk_0"

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        chunk_payload = [
            {
                "chunk": "First chunk text",
                "chunk_sequence_number": 0,
                "page_no": 1,
                "bounding_box": [10.0, 20.0, 100.0, 200.0],
                "header_path": ["Introduction"],
            }
        ]
        table = pa.table(
            {
                "id": ["doc1"],
                "doc_id_hash": ["doc1_hash"],
                "content": ["Full document text"],
                "chunked_content": [chunk_payload],
                "embeddings": [[[0.1, 0.2, 0.3]]],
            }
        )
        _, metadata = op.transform(table)

        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        assert mock_adapter.index_documents.called
        indexed_docs = mock_adapter.index_documents.call_args[0][0]
        assert len(indexed_docs) == 1
        _doc_pk, doc_dict = indexed_docs[0]
        assert doc_dict["content"] == "First chunk text"
        assert doc_dict["page_no"] == 1
        assert doc_dict["bounding_box"] == [10.0, 20.0, 100.0, 200.0]
        assert doc_dict["header_path"] == ["Introduction"]
        assert doc_dict["chunk_sequence_number"] == 0

    def test_chunked_doclang_xml_stripped_from_chunk_field(self):
        """VectorDBOperator strips DocLang XML from the chunk field when doc_format=doclang.

        Covers the defensive stripping added to _prepare_memory_based_chunks: even if a custom
        chunker or external pipeline passes raw DocLang XML in the chunk field, VectorDBOperator
        must strip it before indexing so the vector store receives clean plain text.
        """
        mock_adapter = Mock()
        mock_adapter.index_exists.return_value = True
        mock_adapter.detect_all_vector_dimensions.return_value = {"embeddings": 3}
        mock_adapter.index_documents.return_value = (1, [])
        mock_adapter.get_chunk_ids_for_documents.return_value = {}
        mock_adapter.generate_chunk_pk.return_value = "pk_chunk_0"

        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: {
                "embeddings": {
                    OperatorConstants.Misc.TYPE: "vector",
                    OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
                }
            },
            "doc_format": "doclang",
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            op = VectorDBOperator(config)

        # Simulate a chunk that still contains raw DocLang XML (e.g., from a custom chunker)
        xml_chunk = '<doclang version="0.7"><text>Hello World from DocLang</text></doclang>'
        chunk_payload = [{"chunk": xml_chunk, "page_no": 1}]
        table = pa.table(
            {
                "id": ["doc1"],
                "doc_id_hash": ["doc1_hash"],
                "content": [xml_chunk],
                "chunked_content": [chunk_payload],
                "embeddings": [[[0.1, 0.2, 0.3]]],
            }
        )
        _, metadata = op.transform(table)

        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        indexed_docs = mock_adapter.index_documents.call_args[0][0]
        assert len(indexed_docs) == 1
        _doc_pk, doc_dict = indexed_docs[0]
        # XML must be stripped — indexed content must be plain text
        assert "<" not in doc_dict["content"]
        assert "Hello World from DocLang" in doc_dict["content"]
        assert doc_dict["page_no"] == 1


# ---------------------------------------------------------------------------
# Adapter release after flow validation
# ---------------------------------------------------------------------------


class TestAdapterReleaseAfterFlowValidation:
    """validate() releases the adapter only when the operator was built for flow validation."""

    @staticmethod
    def _validate(op: VectorDBOperator) -> None:
        op.validate(errors=[], warnings=[], available_features=[])

    def test_close_called_once_after_successful_validation(self):
        op, adapter = _make_operator_with_mock_adapter({"validating_flow": True})
        self._validate(op)
        adapter.close.assert_called_once()

    def test_close_called_and_original_error_propagates_when_validation_raises(self):
        op, adapter = _make_operator_with_mock_adapter({"validating_flow": True})
        adapter.get_config_schema.side_effect = RuntimeError("schema failure")

        with pytest.raises(RuntimeError, match="schema failure"):
            self._validate(op)

        adapter.close.assert_called_once()

    def test_close_failure_does_not_mask_validation_result(self):
        op, adapter = _make_operator_with_mock_adapter({"validating_flow": True})
        adapter.close.side_effect = RuntimeError("close failure")
        errors: list[str] = []

        op.validate(errors=errors, warnings=[], available_features=[])

        adapter.close.assert_called_once()

    def test_close_failure_does_not_mask_validation_exception(self):
        op, adapter = _make_operator_with_mock_adapter({"validating_flow": True})
        adapter.get_config_schema.side_effect = RuntimeError("schema failure")
        adapter.close.side_effect = RuntimeError("close failure")

        with pytest.raises(RuntimeError, match="schema failure"):
            self._validate(op)

    def test_normal_run_validate_does_not_close_and_transform_closes_once(self):
        op, adapter = _make_operator_with_mock_adapter()
        self._validate(op)
        adapter.close.assert_not_called()

        op.transform(pa.table({"doc_id_hash": ["doc1"], "embeddings": [[0.1, 0.2]]}))

        adapter.close.assert_called_once()


# ---------------------------------------------------------------------------
# Document identity
# ---------------------------------------------------------------------------


class TestDocumentIdentity:
    """A document is identified by its non-empty id, else by its document ID column value."""

    @staticmethod
    def _operator() -> tuple[VectorDBOperator, Mock]:
        op, adapter = _make_operator_with_mock_adapter()
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        return op, adapter

    @staticmethod
    def _chunked(*, ids: list | None, doc_ids: list[str]) -> pa.Table:
        columns: dict = {
            "doc_id_hash": doc_ids,
            "chunked_content": [[{"chunk": f"{d}-a"}, {"chunk": f"{d}-b"}] for d in doc_ids],
            "embeddings": [[[0.1, 0.2], [0.3, 0.4]] for _ in doc_ids],
        }
        if ids is not None:
            columns["id"] = pa.array(ids, type=pa.string())
        return pa.table(columns)

    def test_null_ids_on_two_documents_produce_distinct_keys_and_both_are_written(self):
        op, adapter = self._operator()

        op.transform(self._chunked(ids=[None, None], doc_ids=["docA", "docB"]))

        written = [pk for pk, _ in adapter.index_documents.call_args[0][0]]
        assert sorted(written) == ["docA#0", "docA#1", "docB#0", "docB#1"]

    def test_missing_id_column_requests_cleanup_with_each_document_id(self):
        op, adapter = self._operator()

        op.transform(self._chunked(ids=None, doc_ids=["docA", "docB"]))

        assert set(adapter.get_chunk_ids_for_documents.call_args[0][0]) == {"docA", "docB"}
        written = [pk for pk, _ in adapter.index_documents.call_args[0][0]]
        assert sorted(written) == ["docA#0", "docA#1", "docB#0", "docB#1"]

    def test_null_id_deletes_returned_chunks_the_run_no_longer_produces(self):
        op, adapter = self._operator()
        adapter.get_chunk_ids_for_documents.return_value = {"docA": {"docA#0", "docA#1", "docA#2"}}

        op.transform(self._chunked(ids=[None], doc_ids=["docA"]))

        assert adapter.get_chunk_ids_for_documents.call_args[0][0] == ["docA"]
        assert adapter.delete_documents_by_ids.call_args[0][0] == ["docA#2"]

    def test_rows_with_an_id_keep_id_based_keys(self):
        op, adapter = self._operator()
        adapter.get_chunk_ids_for_documents.return_value = {"/f/a.pdf": {"/f/a.pdf#0", "/f/a.pdf#1"}}

        op.transform(self._chunked(ids=["/f/a.pdf"], doc_ids=["docA"]))

        written = [pk for pk, _ in adapter.index_documents.call_args[0][0]]
        assert written == ["/f/a.pdf#0", "/f/a.pdf#1"]
        assert adapter.get_chunk_ids_for_documents.call_args[0][0] == ["/f/a.pdf"]
        adapter.delete_documents_by_ids.assert_not_called()

    def test_empty_string_id_falls_back_to_document_id(self):
        op, adapter = self._operator()

        op.transform(self._chunked(ids=[""], doc_ids=["docA"]))

        written = [pk for pk, _ in adapter.index_documents.call_args[0][0]]
        assert written == ["docA#0", "docA#1"]

    def test_failure_attribution_uses_the_same_identity(self):
        op, adapter = self._operator()
        adapter.index_documents.side_effect = None
        adapter.index_documents.return_value = (3, [{"index": {"_id": "docA#1", "error": {"reason": "bad"}}}])

        _, metadata = op.transform(self._chunked(ids=[None], doc_ids=["docA"]))

        assert [entry["id"] for entry in metadata[Metrics.External.FAILED_DOCS]] == ["docA"]


# ---------------------------------------------------------------------------
# Execution status and document counters after chunk indexing
# ---------------------------------------------------------------------------


class TestIndexingOutcomeStatusAndCounters:
    """NODE_STATUS and document counters reflect the chunk indexing outcome."""

    @staticmethod
    def _operator() -> tuple[VectorDBOperator, Mock]:
        op, adapter = _make_operator_with_mock_adapter()
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        return op, adapter

    @staticmethod
    def _table(*, docs: dict[str, int], ids: list[str] | None = None) -> pa.Table:
        """Build a chunked table: {doc_id_hash: number_of_chunks}; ids adds an id column."""
        columns: dict = {
            "doc_id_hash": list(docs),
            "chunked_content": [[{"chunk": f"{d}-{i}"} for i in range(n)] for d, n in docs.items()],
            "embeddings": [[[0.1, 0.2] for _ in range(n)] for n in docs.values()],
        }
        if ids is not None:
            columns["id"] = pa.array(ids, type=pa.string())
        return pa.table(columns)

    @staticmethod
    def _failed(*chunk_pks: str) -> list[dict]:
        return [{"index": {"_id": pk, "error": {"reason": "rejected"}}} for pk in chunk_pks]

    def test_all_chunks_indexed_is_completed(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (4, [])

        _, metadata = op.transform(self._table(docs={"docA": 2, "docB": 2}))

        assert metadata[Metrics.External.NODE_STATUS] == "Completed"
        assert metadata[Metrics.External.PROCESSED_DOCS] == 2
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 0
        assert metadata[Metrics.External.FAILED_DOCS] == []

    def test_all_chunks_failed_is_failed(self):
        """Reported scenario: 1 document, 3 chunks, all rejected."""
        op, adapter = self._operator()
        adapter.index_documents.return_value = (0, self._failed("docA#0", "docA#1", "docA#2"))

        _, metadata = op.transform(self._table(docs={"docA": 3}))

        assert metadata[Metrics.External.NODE_STATUS] == "Failed"
        assert metadata[Metrics.External.TOTAL_DOCS] == 1
        assert metadata[Metrics.External.TOTAL_CHUNKS_TO_INDEX] == 3
        assert metadata[Metrics.External.CHUNKS_INDEXED_SUCCESSFULLY] == 0
        assert metadata[Metrics.External.CHUNKS_FAILED_TO_INDEX] == 3
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert metadata[Metrics.External.PROCESSED_DOCS] == 0

    def test_partial_document_failure_is_completed_with_errors(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (3, self._failed("docB#0"))

        _, metadata = op.transform(self._table(docs={"docA": 2, "docB": 1}))

        assert metadata[Metrics.External.NODE_STATUS] == "CompletedWithErrors"
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        assert [d["id"] for d in metadata[Metrics.External.FAILED_DOCS]] == ["docB"]

    def test_partial_chunk_failure_of_a_single_document_fails_the_node(self):
        """One document, one of two chunks rejected: the document is failed and nothing else succeeded."""
        op, adapter = self._operator()
        adapter.index_documents.return_value = (1, self._failed("docA#1"))

        _, metadata = op.transform(self._table(docs={"docA": 2}))

        assert metadata[Metrics.External.NODE_STATUS] == "Failed"
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert metadata[Metrics.External.PROCESSED_DOCS] == 0

    def test_multiple_failed_chunks_of_one_document_count_the_document_once(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (2, self._failed("docA#0", "docA#1", "docA#2"))

        _, metadata = op.transform(self._table(docs={"docA": 3, "docB": 2}))

        assert metadata[Metrics.External.CHUNKS_FAILED_TO_INDEX] == 3
        assert metadata[Metrics.External.FAILED_DOCS_COUNT] == 1
        assert len(metadata[Metrics.External.FAILED_DOCS]) == 1
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        assert metadata[Metrics.External.NODE_STATUS] == "CompletedWithErrors"

    def test_failed_document_is_recorded_by_id_when_id_differs_from_doc_id_hash(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (0, self._failed("/f/a.pdf#0", "/f/a.pdf#1"))

        _, metadata = op.transform(self._table(docs={"hashA": 2}, ids=["/f/a.pdf"]))

        failed = metadata[Metrics.External.FAILED_DOCS]
        assert [d["id"] for d in failed] == ["/f/a.pdf"]
        assert metadata[Metrics.External.NODE_STATUS] == "Failed"

    def test_unchunked_failed_document_is_recorded_by_id_when_id_differs_from_doc_id_hash(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (0, self._failed("hashA"))
        table = pa.table(
            {
                "doc_id_hash": ["hashA"],
                "id": pa.array(["/f/a.pdf"], type=pa.string()),
                "name": ["a.pdf"],
                "embeddings": [[0.1, 0.2]],
            }
        )

        _, metadata = op.transform(table)

        failed = metadata[Metrics.External.FAILED_DOCS]
        assert [(d["id"], d["name"]) for d in failed] == [("/f/a.pdf", "a.pdf")]

    def test_counters_stay_consistent_with_documents_in_scope(self):
        """completed + failed + skipped equals the documents in scope; a failed doc is never also completed."""
        op, adapter = self._operator()
        adapter.index_documents.return_value = (4, self._failed("c#0"))
        table = self._table(docs={"docA": 1, "docB": 2, "docC": 1, "docD": 1}, ids=["a", "b", "c", "d"])
        # Chunk PKs are keyed by the row id, so docC's chunk is "c#0".

        _, metadata = op.transform(table)

        failed_ids = {d["id"] for d in metadata[Metrics.External.FAILED_DOCS]}
        assert failed_ids == {"c"}
        in_scope = metadata[Metrics.External.TOTAL_DOCS]
        assert in_scope == 4
        assert (
            metadata[Metrics.External.PROCESSED_DOCS]
            + metadata[Metrics.External.FAILED_DOCS_COUNT]
            + metadata[Metrics.External.SKIPPED_DOCS_COUNT]
            == in_scope
        )
        # Completed documents as derived by the executor: ids in scope minus failed and skipped.
        completed = [i for i in OperatorUtils.get_unique_ids(tables=table) if i not in failed_ids]
        assert completed == ["a", "b", "d"]
        assert len(completed) == metadata[Metrics.External.PROCESSED_DOCS]

    def test_skipped_document_is_not_counted_as_processed(self):
        op, adapter = self._operator()
        adapter.index_documents.return_value = (2, [])
        table = pa.table(
            {
                "doc_id_hash": ["docA", ""],
                "chunked_content": [[{"chunk": "a0"}, {"chunk": "a1"}], [{"chunk": "x"}]],
                "embeddings": [[[0.1, 0.2], [0.3, 0.4]], [[0.5, 0.6]]],
            }
        )

        _, metadata = op.transform(table)

        assert metadata[Metrics.External.SKIPPED_DOCS_COUNT] == 1
        assert metadata[Metrics.External.PROCESSED_DOCS] == 1
        assert metadata[Metrics.External.NODE_STATUS] == "CompletedWithWarnings"

    def test_node_statuses_aggregate_into_job_status(self):
        """4 completed nodes plus a failed VectorDB node resolve to a Failed job; a partial failure does not."""
        op, adapter = self._operator()
        adapter.index_documents.return_value = (0, self._failed("docA#0", "docA#1", "docA#2"))
        _, failed_metadata = op.transform(self._table(docs={"docA": 3}))

        nodes = {f"n{i}": {"node_status": "Completed"} for i in range(4)}
        nodes["vectordb"] = {"node_status": failed_metadata[Metrics.External.NODE_STATUS]}
        assert OperatorUtils.determine_final_job_status(node_stats_list=nodes) == ExecutionStatus.FAILED

        op, adapter = self._operator()
        adapter.index_documents.return_value = (3, self._failed("docB#0"))
        _, partial_metadata = op.transform(self._table(docs={"docA": 2, "docB": 1}))
        nodes["vectordb"] = {"node_status": partial_metadata[Metrics.External.NODE_STATUS]}
        assert OperatorUtils.determine_final_job_status(node_stats_list=nodes) == ExecutionStatus.COMPLETED_WITH_ERRORS


# ---------------------------------------------------------------------------
# Provider-agnostic contract: provider selection, input table, output metadata
# ---------------------------------------------------------------------------


class TestProviderAgnosticContract:
    def test_unknown_provider_error_names_it_and_lists_available_providers(self):
        with pytest.raises(DocpipeException) as exc_info:
            VectorDBOperator(
                {
                    OperatorConstants.Config.PROVIDER: "nosuchdb",
                    OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx"},
                }
            )

        message = str(exc_info.value)
        assert "nosuchdb" in message
        for provider in ("opensearch", "milvus", "weaviate", "singlestore"):
            assert provider in message

    def test_missing_document_id_column_returns_input_unchanged_and_fails(self):
        op, adapter = _make_operator_with_mock_adapter()
        table = pa.table({"content": ["x"], "embeddings": [[0.1, 0.2]]})

        tables, metadata = op.transform(table)

        assert tables == [table]
        assert metadata[Metrics.External.NODE_STATUS] == "Failed"
        adapter.index_documents.assert_not_called()

    def test_empty_document_id_row_is_skipped_with_reason_and_others_written(self):
        op, adapter = _make_operator_with_mock_adapter()
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        table = pa.table({"doc_id_hash": ["", "docB"], "embeddings": [[0.1, 0.2], [0.3, 0.4]]})

        _, metadata = op.transform(table)

        skipped = metadata[Metrics.External.SKIPPED_DOCS]
        assert [entry["reason"] for entry in skipped] == ["Missing document ID"]
        assert [pk for pk, _ in adapter.index_documents.call_args[0][0]] == ["docB"]

    def test_n_chunks_become_n_objects_with_text_and_vector(self):
        op, adapter = _make_operator_with_mock_adapter()
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        table = pa.table(
            {
                "doc_id_hash": ["docA"],
                "chunked_content": [[{"chunk": "one"}, {"chunk": "two"}, {"chunk": "three"}]],
                "embeddings": [[[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]],
            }
        )

        op.transform(table)

        objects = adapter.index_documents.call_args[0][0]
        assert len(objects) == 3
        assert [row["content"] for _, row in objects] == ["one", "two", "three"]
        assert [row["embeddings"] for _, row in objects] == [[0.1, 0.2], [0.3, 0.4], [0.5, 0.6]]

    def test_successful_write_returns_input_table_and_full_metadata_contract(self):
        op, adapter = _make_operator_with_mock_adapter()
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        table = pa.table(
            {
                "doc_id_hash": ["docA"],
                "chunked_content": [[{"chunk": "one"}, {"chunk": "two"}]],
                "embeddings": [[[0.1, 0.2], [0.3, 0.4]]],
            }
        )

        tables, metadata = op.transform(table)

        assert tables == [table]
        assert {
            "documents_in_scope",
            "processed_docs",
            "failed_docs_count",
            "failed_docs",
            "skipped_docs_count",
            "skipped_docs",
            "total_chunks_to_index",
            "chunks_indexed_successfully",
            "chunks_failed_to_index",
            "number_of_batches",
            "node_status",
        } <= set(metadata)
        assert metadata["chunks_indexed_successfully"] == metadata["total_chunks_to_index"] == 2
        assert metadata["failed_docs_count"] == 0


# ---------------------------------------------------------------------------
# Sparse retrieval mode
# ---------------------------------------------------------------------------


class TestSparseRetrievalMode:
    SPARSE_FEATURES: ClassVar[dict[str, Any]] = {
        "doc_id_hash": {"type": "string", "available_for_vector_db": True, "is_primary": True},
        "content": {"type": "string", "available_for_vector_db": True},
    }

    def test_sparse_only_in_memory_run_passes_no_dense_vector(self):
        op, adapter = _make_operator_with_mock_adapter(
            {
                OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True,
                OperatorConstants.Config.AVAILABLE_FEATURES: self.SPARSE_FEATURES,
                OperatorConstants.Config.FEATURE_MAPPINGS: [
                    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
                    {"feature_name": "content", "mapped_column_name": "text"},
                ],
            }
        )
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        table = pa.table({"doc_id_hash": ["docA"], "chunked_content": [[{"chunk": "alpha"}, {"chunk": "beta"}]]})

        _, metadata = op.transform(table)

        adapter.detect_all_vector_dimensions.assert_not_called()
        assert adapter.create_index.call_args.kwargs["dimension_mapping"] == {}
        objects = adapter.index_documents.call_args[0][0]
        assert [row["content"] for _, row in objects] == ["alpha", "beta"]
        assert all("embeddings" not in row for _, row in objects)
        assert metadata[Metrics.External.NODE_STATUS] != "Failed"

    def test_sparse_and_dense_run_detects_dimensions_and_writes_vectors(self):
        op, adapter = _make_operator_with_mock_adapter({OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True})
        adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content="": (
            f"{file_id}#{chunk_index}"
        )
        adapter.get_chunk_ids_for_documents.return_value = {}
        adapter.index_documents.side_effect = lambda documents: (len(documents), [])
        table = pa.table(
            {
                "doc_id_hash": ["docA"],
                "chunked_content": [[{"chunk": "alpha"}]],
                "embeddings": [[[0.1, 0.2]]],
            }
        )

        op.transform(table)

        adapter.detect_all_vector_dimensions.assert_called_once()
        assert adapter.create_index.call_args.kwargs["dimension_mapping"] == {"embeddings": 384}
        objects = adapter.index_documents.call_args[0][0]
        assert objects[0][1]["embeddings"] == [0.1, 0.2]

    def test_sparse_embeddings_mapping_is_accepted_by_provider_that_ignores_it(self):
        op, adapter = _make_operator_with_mock_adapter(
            {
                OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: True,
                OperatorConstants.Config.FEATURE_MAPPINGS: [
                    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
                    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
                    {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_embeddings"},
                ],
            }
        )
        errors: list[str] = []

        op.validate(errors=errors, warnings=[], available_features=[])

        assert not any("sparse_embeddings" in e for e in errors)
        adapter.get_config_schema.assert_called_once()


class TestVectorDBOperatorValidateFeatureTypes:
    """validate() forwards the propagated feature types to the adapter and reports its rejection."""

    @staticmethod
    def _validate(
        *,
        feature_types: dict | None,
        adapter_error: Exception | None = None,
        initial_errors: list | None = None,
    ) -> tuple[list, MagicMock]:
        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "test_index", "host": "localhost"},
        }
        if feature_types is not None:
            config[DocpipeConstants.VALIDATION_FEATURE_TYPES] = feature_types
        with patch("docpipe.core.operators.vectordb.adapters.outbound.opensearch.client.OpenSearch"):
            operator = VectorDBOperator(config)
        operator.adapter = MagicMock()
        operator.adapter.get_config_schema.return_value = OpenSearchConfig
        operator.adapter.validate_vector_feature_types.side_effect = adapter_error
        errors: list = list(initial_errors or [])
        operator.validate(errors=errors, warnings=[], available_features=[])
        return errors, operator.adapter

    def test_feature_types_are_forwarded_to_adapter(self):
        types = {"embeddings": "vector_binary"}
        errors, adapter = self._validate(feature_types=types)
        adapter.validate_vector_feature_types.assert_called_once_with(feature_types=types)
        assert not errors

    def test_adapter_rejection_is_reported_as_error(self):
        errors, adapter = self._validate(
            feature_types={"embeddings": "vector"}, adapter_error=DocpipeException("bad index")
        )
        assert "bad index" in errors
        adapter.validate_vector_feature_types.assert_called_once()

    def test_adapter_not_called_without_feature_types(self):
        _, adapter = self._validate(feature_types=None)
        adapter.validate_vector_feature_types.assert_not_called()

    def test_adapter_not_called_when_earlier_errors_exist(self):
        """Feature-type validation is skipped when the config is already invalid."""
        errors, adapter = self._validate(
            feature_types={"embeddings": "vector"},
            initial_errors=["earlier validation error"],
        )
        adapter.validate_vector_feature_types.assert_not_called()
        assert "earlier validation error" in errors


class TestBinaryVectorColumnHandling:
    """Binary (vector_binary) columns are treated as vector columns and streamed as raw bytes."""

    @staticmethod
    def _make_operator(*, available_features: dict, sparse: bool = False, detected: dict | None = None):
        mock_adapter = Mock()
        mock_adapter.generate_chunk_pk.side_effect = lambda *, file_id, chunk_index, chunk_content: (
            f"{file_id}_{chunk_index}"
        )
        mock_adapter.detect_all_vector_dimensions.return_value = detected or {}
        config = {
            OperatorConstants.Config.PROVIDER: "opensearch",
            OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
            OperatorConstants.Config.AVAILABLE_FEATURES: available_features,
            OperatorConstants.VectorDB.ADD_SPARSE_VECTOR: sparse,
        }
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create",
            return_value=mock_adapter,
        ):
            return VectorDBOperator(config), mock_adapter

    def test_prepare_file_based_chunks_keeps_packed_bytes(self):
        import json

        op, _ = self._make_operator(available_features={})
        packed = [b"\x01\x02", b"\x03\x04"]
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.yield_chunks_from_file",
            return_value=iter([json.dumps({"chunk": "a"}), json.dumps({"chunk": "b"})]),
        ):
            result = op._prepare_file_based_chunks(
                row_data={"id": "file.pdf", "content": "full text"},
                doc_id="hash1",
                chunks_filepath="/tmp/chunks.bin",
                vector_column_generators={"embeddings": iter(packed)},
                id_column="id",
            )

        assert [row["embeddings"] for _, row in result] == packed
        assert all(isinstance(row["embeddings"], bytes) for _, row in result)

    def test_prepare_file_based_chunks_mixed_dense_and_binary_columns(self):
        import json

        op, _ = self._make_operator(available_features={})
        with patch(
            "docpipe.core.operators.vectordb.vectordb_operator.yield_chunks_from_file",
            return_value=iter([json.dumps({"chunk": "a"})]),
        ):
            result = op._prepare_file_based_chunks(
                row_data={"id": "file.pdf", "content": "full text"},
                doc_id="hash1",
                chunks_filepath="/tmp/chunks.bin",
                vector_column_generators={
                    "dense_emb": iter([np.array([0.1, 0.2])]),
                    "binary_emb": iter([b"\xff"]),
                },
                id_column="id",
            )

        _, row = result[0]
        assert row["dense_emb"] == pytest.approx([0.1, 0.2])
        assert row["binary_emb"] == b"\xff"

    def test_resolve_vector_dimensions_includes_binary_columns(self):
        features = {
            "binary_emb": {
                OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_VECTOR_BINARY,
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
            },
            "dense_emb": {
                OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_VECTOR,
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
            },
            "content": {
                OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_STRING,
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: True,
            },
        }
        op, adapter = self._make_operator(available_features=features, detected={"binary_emb": 256, "dense_emb": 384})

        table = pa.table({"binary_emb": [b"\x00" * 32], "dense_emb": [[0.1, 0.2]], "content": ["x"]})
        vec_cols, dim_map = op._resolve_vector_dimensions(table=table, metadata={})

        assert vec_cols == ["binary_emb", "dense_emb"]
        assert dim_map == {"binary_emb": 256, "dense_emb": 384}
        adapter.detect_all_vector_dimensions.assert_called_once()

    def test_resolve_vector_dimensions_ignores_binary_not_available_for_vector_db(self):
        features = {
            "binary_emb": {
                OperatorConstants.Misc.TYPE: OperatorConstants.Types.TYPE_VECTOR_BINARY,
                OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB: False,
            },
        }
        op, _ = self._make_operator(available_features=features)
        metadata: dict = {}

        vec_cols, dim_map = op._resolve_vector_dimensions(table=pa.table({"binary_emb": [b"\x00"]}), metadata=metadata)

        assert vec_cols == []
        assert dim_map is None
        assert metadata[Metrics.External.NODE_STATUS] == "Failed"


class TestProviderValidationHookAndPassThrough:
    """Operator calls the adapter validation hook and does not re-wrap docpipe exceptions."""

    CONFIG: ClassVar[dict] = {
        OperatorConstants.Config.PROVIDER: "opensearch",
        OperatorConstants.Config.PROVIDER_CONFIG: {"index_name": "idx", "host": "localhost"},
    }

    def test_validate_calls_adapter_hook_and_collects_messages(self):
        adapter = MagicMock()
        adapter.get_config_schema.return_value = OpenSearchConfig

        def _hook(*, errors, warnings):
            errors.append("hook error")
            warnings.append("hook warning")

        adapter.validate_configuration.side_effect = _hook
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", return_value=adapter):
            op = VectorDBOperator(dict(self.CONFIG))
        errors: list = []
        warnings: list = []
        op.validate(errors=errors, warnings=warnings, available_features=[])
        adapter.validate_configuration.assert_called_once()
        assert "hook error" in errors
        assert "hook warning" in warnings

    def test_provider_without_hook_is_unaffected(self):
        from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort

        # The base port implements a no-op hook: it must not add errors or warnings.
        errors: list = []
        warnings: list = []
        VectorStorePort.validate_configuration(MagicMock(), errors=errors, warnings=warnings)
        assert errors == []
        assert warnings == []

    def test_docpipe_exception_from_factory_is_reraised_unchanged(self):
        original = DocpipeException(message="boom", status_code=400)
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", side_effect=original):
            with pytest.raises(DocpipeException) as exc_info:
                VectorDBOperator(dict(self.CONFIG))
        assert exc_info.value is original

    def test_docpipe_exception_wrapping_a_client_error_is_sanitized_and_keeps_its_codes(self):
        cause = ConnectionError("cannot reach https://user:secret-token@host:19530")  # pragma: allowlist secret
        original = DocpipeException(message=f"Failed to connect: {cause}", status_code=503)
        original.__cause__ = cause
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", side_effect=original):
            with pytest.raises(DocpipeException) as exc_info:
                VectorDBOperator(dict(self.CONFIG))
        assert "secret-token" not in str(exc_info.value)
        assert exc_info.value.status_code == 503
        assert exc_info.value.__cause__ is original

    def test_unexpected_error_is_wrapped_with_cause(self):
        cause = ValueError("bad value")
        with patch("docpipe.core.operators.vectordb.vectordb_operator.VectorStoreFactory.create", side_effect=cause):
            with pytest.raises(DocpipeException, match="bad value") as exc_info:
                VectorDBOperator(dict(self.CONFIG))
        assert exc_info.value.__cause__ is cause


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
