# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for MilvusAdapter."""

from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pyarrow as pa
import pytest

from docpipe.exceptions.docpipe_exceptions import DocpipeException


def _make_adapter(extra_config=None):
    """Build a MilvusAdapter with all heavy dependencies mocked."""
    from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

    config = {
        "collection_name": "test_collection",
        "host": "localhost",
        "port": 19530,
    }
    if extra_config:
        config.update(extra_config)

    with (
        patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.MilvusClient.__init__",
            return_value=None,
        ) as _mock_client_init,
        patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.client.MilvusClient.get_client",
        ) as mock_get_client,
        patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.index_manager.MilvusIndexManager.__init__",
            return_value=None,
        ),
        patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.batch_processor.MilvusBatchProcessor.__init__",
            return_value=None,
        ),
    ):
        mock_get_client.return_value = MagicMock()
        adapter = MilvusAdapter(**config)
        # Attach mock sub-components so tests can configure them
        adapter.client_manager = MagicMock()
        adapter.index_manager = MagicMock()
        adapter.batch_processor = MagicMock()

    return adapter


def test_connection_settings_resolve_env_var_references(monkeypatch):
    from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

    monkeypatch.setenv("MILVUS_HOST", "milvus.example")
    monkeypatch.setenv("MILVUS_USER", "milvus")
    monkeypatch.setenv("MILVUS_PASSWORD", "secret")  # pragma: allowlist secret
    monkeypatch.setenv("MILVUS_DATABASE", "custom_db")
    module = "docpipe.core.operators.vectordb.adapters.outbound.milvus"
    with (
        patch(f"{module}.adapter.MilvusClient") as client_cls,
        patch(f"{module}.index_manager.MilvusIndexManager.__init__", return_value=None),
        patch(f"{module}.batch_processor.MilvusBatchProcessor.__init__", return_value=None),
    ):
        MilvusAdapter(
            collection_name="c",
            auth_type="standalone",
            host="${MILVUS_HOST}",
            username="${MILVUS_USER}",
            password="${MILVUS_PASSWORD}",  # pragma: allowlist secret
            database="${MILVUS_DATABASE}",
        )

    kwargs = client_cls.call_args.kwargs
    assert (kwargs["host"], kwargs["username"], kwargs["password"], kwargs["database"]) == (
        "milvus.example",
        "milvus",
        "secret",
        "custom_db",
    )


class TestMilvusAdapterGetConfigSchema:
    """Tests for MilvusAdapter.get_config_schema() and the MilvusConfig model."""

    def setup_method(self):
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig

        self.Config = MilvusConfig

    def test_returns_milvus_config_class(self):
        from pydantic import BaseModel

        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        schema_cls = MilvusAdapter.get_config_schema()
        assert schema_cls is self.Config
        assert issubclass(schema_cls, BaseModel)

    def test_config_schema_has_expected_fields(self):
        fields = self.Config.model_fields
        assert "collection_name" in fields
        assert "host" in fields
        assert "port" in fields
        assert "index_type" in fields
        assert "metric_type" in fields
        assert "add_sparse_vector" in fields

    def test_defaults(self):
        cfg = self.Config(collection_name="col")
        assert cfg.host == "localhost"
        assert cfg.port == 19530
        assert cfg.index_type == "HNSW"
        assert cfg.metric_type == "L2"
        assert cfg.add_sparse_vector is False
        assert cfg.batch_size == 100
        assert cfg.database == "default"
        assert cfg.secure is False
        assert cfg.index_parameters == {}

    def test_missing_collection_name_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config()

    def test_extra_fields_ignored(self):
        cfg = self.Config(collection_name="col", unknown_field="value")
        assert not hasattr(cfg, "unknown_field")

    # --- Literal: index_type ---

    @pytest.mark.parametrize(
        "value",
        [
            "FLAT",
            "IVF_FLAT",
            "IVF_SQ8",
            "IVF_PQ",
            "HNSW",
            "DISKANN",
            "AUTOINDEX",
            "GPU_CAGRA",
            "GPU_IVF_FLAT",
            "GPU_IVF_PQ",
            "GPU_BRUTE_FORCE",
            "BIN_FLAT",
            "BIN_IVF_FLAT",
        ],
    )
    def test_index_type_valid(self, value):
        cfg = self.Config(collection_name="col", index_type=value)
        assert cfg.index_type == value

    @pytest.mark.parametrize("value", ["SPARSE_INVERTED_INDEX", "SPARSE_WAND"])
    def test_sparse_index_type_rejected(self, value):
        """The sparse field uses a fixed index, so sparse types are not user-selectable."""
        from pydantic import ValidationError

        with pytest.raises(ValidationError) as exc_info:
            self.Config(collection_name="col", index_type=value)
        assert "index_type" in str(exc_info.value)

    def test_index_type_invalid_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(collection_name="col", index_type="UNKNOWN_INDEX")

    # --- Literal: metric_type ---

    @pytest.mark.parametrize(
        "value",
        [
            "L2",
            "IP",
            "COSINE",
            "BM25",
            "HAMMING",
            "JACCARD",
        ],
    )
    def test_metric_type_valid(self, value):
        cfg = self.Config(collection_name="col", metric_type=value)
        assert cfg.metric_type == value

    @pytest.mark.parametrize("value", ["TANIMOTO", "SUBSTRUCTURE", "SUPERSTRUCTURE"])
    def test_metric_type_removed_in_milvus_2_6_raises(self, value):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(collection_name="col", metric_type=value)

    def test_metric_type_invalid_raises(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            self.Config(collection_name="col", metric_type="EUCLIDEAN")

    # --- add_sparse_vector ---

    def test_add_sparse_vector_true(self):
        cfg = self.Config(collection_name="col", add_sparse_vector=True)
        assert cfg.add_sparse_vector is True

    # --- valid_values surfaces in JSON schema ---

    def test_index_type_enum_in_json_schema(self):
        schema = self.Config.model_json_schema()
        assert "enum" in schema["properties"]["index_type"]

    def test_metric_type_enum_in_json_schema(self):
        schema = self.Config.model_json_schema()
        assert "enum" in schema["properties"]["metric_type"]

    def test_enum_values_match_index_manager_constants(self):
        """Config Literal values must match the runtime allowlists in index_manager.py."""
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.index_manager import (
            MilvusIndexTypes,
            MilvusMetricTypes,
        )

        schema = self.Config.model_json_schema()
        selectable_index_types = (
            MilvusIndexTypes.ALL_DENSE_TYPES + MilvusIndexTypes.ALL_GPU_TYPES + MilvusIndexTypes.ALL_BINARY_TYPES
        )
        assert set(schema["properties"]["index_type"]["enum"]) == set(selectable_index_types)
        assert set(schema["properties"]["index_type"]["enum"]).isdisjoint(MilvusIndexTypes.ALL_SPARSE_TYPES)
        assert set(schema["properties"]["metric_type"]["enum"]) == set(MilvusMetricTypes.ALL_TYPES)

    def test_index_type_valid_values_in_operator_metadata(self):
        """Operator metadata lists the 13 selectable Milvus index types and no sparse type."""
        from docpipe.core.operators.vectordb.vectordb_operator import VectorDBOperator

        providers = VectorDBOperator.get_metadata()["attributes"]["provider_config"]["providers"]
        valid_values = providers["milvus"]["properties"]["index_type"]["valid_values"]
        assert len(valid_values) == 13
        assert set(valid_values).isdisjoint({"SPARSE_INVERTED_INDEX", "SPARSE_WAND"})


class TestMilvusAdapterRefreshIndex:
    def test_refresh_index_does_not_raise(self):
        adapter = _make_adapter()
        # Should complete without error (auto-persist path)
        adapter.refresh_index()


class TestMilvusAdapterDetectVectorDimension:
    def test_delegates_to_detect_vector_dimension_util(self):

        adapter = _make_adapter()

        table = pa.table({"embeddings": [np.random.rand(128).tolist()]})

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.detect_vector_dimension",
            return_value=128,
        ) as mock_detect:
            result = adapter.detect_vector_dimension(table=table, column_name="embeddings")

        mock_detect.assert_called_once_with(table=table, embeddings_column="embeddings")
        assert result == 128

    def test_uses_self_embeddings_column_when_column_name_is_none(self):
        adapter = _make_adapter()
        adapter.embeddings_column = "my_embeddings"

        table = pa.table({"my_embeddings": [np.random.rand(64).tolist()]})

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.detect_vector_dimension",
            return_value=64,
        ) as mock_detect:
            result = adapter.detect_vector_dimension(table=table, column_name=None)

        mock_detect.assert_called_once_with(table=table, embeddings_column="my_embeddings")
        assert result == 64


class TestMilvusAdapterDetectAllVectorDimensions:
    def test_delegates_to_detect_all_util(self):
        adapter = _make_adapter()

        table = pa.table(
            {
                "emb1": [np.random.rand(128).tolist()],
                "emb2": [np.random.rand(256).tolist()],
            }
        )

        with patch(
            "docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter.detect_all_vector_dimensions",
            return_value={"emb1": 128, "emb2": 256},
        ) as mock_detect:
            result = adapter.detect_all_vector_dimensions(table, vector_columns=["emb1", "emb2"])

        mock_detect.assert_called_once_with(table=table, vector_columns=["emb1", "emb2"])
        assert result == {"emb1": 128, "emb2": 256}


class TestMilvusAdapterMissingCollectionName:
    def test_missing_collection_name_raises_value_error(self):
        """Adapter raises ValueError when collection_name is absent — guards against invalid state."""
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        with pytest.raises(ValueError, match="collection_name is required for the Milvus adapter"):
            MilvusAdapter(host="localhost", port=19530)


class TestMilvusAdapterVectorMode:
    """The adapter must resolve vector_mode and forward it to MilvusIndexManager and MilvusBatchProcessor."""

    @staticmethod
    def _build(extra_config):
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        base = "docpipe.core.operators.vectordb.adapters.outbound.milvus"
        with (
            patch(f"{base}.client.MilvusClient.__init__", return_value=None),
            patch(f"{base}.client.MilvusClient.get_client", return_value=MagicMock()),
            patch(f"{base}.adapter.MilvusIndexManager") as mock_manager,
            patch(f"{base}.batch_processor.MilvusBatchProcessor.__init__", return_value=None) as mock_batch,
        ):
            adapter = MilvusAdapter(collection_name="c", **extra_config)
        return adapter, mock_manager, mock_batch

    def test_vector_mode_forwarded_to_index_manager(self):
        _, mock_manager, _ = self._build({"vector_mode": "gpu", "index_type": "GPU_CAGRA"})
        kwargs = mock_manager.call_args.kwargs
        assert kwargs["vector_mode"] == "gpu"
        assert kwargs["index_type"] == "GPU_CAGRA"

    def test_vector_mode_defaults_to_dense(self):
        adapter, mock_manager, _ = self._build({})
        assert adapter.vector_mode == "dense"
        assert adapter.add_sparse_vector is False
        assert mock_manager.call_args.kwargs["vector_mode"] == "dense"

    def test_add_sparse_vector_maps_to_sparse_mode(self):
        adapter, mock_manager, _ = self._build({"add_sparse_vector": True})
        assert adapter.vector_mode == "sparse"
        assert adapter.add_sparse_vector is True
        assert mock_manager.call_args.kwargs["vector_mode"] == "sparse"

    def test_add_sparse_vector_conflicting_with_vector_mode_is_rejected(self):
        with pytest.raises(DocpipeException, match="conflicts with vector_mode='gpu'"):
            self._build({"vector_mode": "gpu", "index_type": "GPU_CAGRA", "add_sparse_vector": True})

    def test_add_sparse_vector_with_sparse_vector_mode_is_accepted(self):
        adapter, _, _ = self._build({"vector_mode": "sparse", "add_sparse_vector": True})
        assert adapter.vector_mode == "sparse"
        assert adapter.add_sparse_vector is True


class TestMilvusAdapterValidatesBeforeConnecting:
    """Invalid index configuration must fail before any Milvus client is created."""

    @staticmethod
    def _build_expecting_error(extra_config):
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        base = "docpipe.core.operators.vectordb.adapters.outbound.milvus"
        with (
            patch(f"{base}.adapter.MilvusClient") as mock_client_cls,
            pytest.raises(DocpipeException) as exc_info,
        ):
            MilvusAdapter(collection_name="c", **extra_config)
        return exc_info.value, mock_client_cls

    @pytest.mark.parametrize(
        ("config", "message"),
        [
            ({"vector_mode": "gpu", "index_type": "GPU_CAGRA", "metric_type": "COSINE"}, "COSINE"),
            ({"vector_mode": "gpu", "index_type": "HNSW"}, "not supported in vector_mode='gpu'"),
            ({"vector_mode": "quantum"}, "Invalid vector_mode"),
            (
                {
                    "vector_mode": "gpu",
                    "index_type": "GPU_CAGRA",
                    "index_parameters": {"graph_degree": 64, "intermediate_graph_degree": 32},
                },
                "graph_degree",
            ),
            ({"vector_mode": "gpu", "index_type": "GPU_CAGRA", "auth_type": "lite"}, "Milvus Lite"),
        ],
    )
    def test_invalid_config_never_creates_client(self, config, message):
        error, mock_client_cls = self._build_expecting_error(config)
        assert message in str(error)
        mock_client_cls.assert_not_called()


class TestMilvusAdapterLiteDefaultIndexType:
    """An unset index_type resolves to FLAT on Milvus Lite and stays HNSW elsewhere."""

    @staticmethod
    def _build(extra_config: dict[str, Any]) -> tuple[str, str]:
        """Build the adapter with a real index manager constructor over a mocked client; return its index type."""
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        base = "docpipe.core.operators.vectordb.adapters.outbound.milvus"
        with (
            patch(f"{base}.adapter.MilvusClient") as mock_client_cls,
            patch(f"{base}.batch_processor.MilvusBatchProcessor.__init__", return_value=None),
        ):
            mock_client_cls.return_value.get_client.return_value = MagicMock()
            adapter = MilvusAdapter(collection_name="c", **extra_config)
        return adapter.index_manager.index_type, adapter.vector_mode

    def test_lite_without_index_type_uses_flat(self):
        index_type, vector_mode = self._build({"auth_type": "lite", "uri": "./demo.db"})
        assert index_type == "FLAT"
        assert vector_mode == "dense"

    def test_lite_with_explicit_flat_is_unchanged(self):
        index_type, _ = self._build({"auth_type": "lite", "uri": "./demo.db", "index_type": "FLAT"})
        assert index_type == "FLAT"

    def test_lite_with_explicit_hnsw_is_rejected_naming_flat(self):
        from docpipe.core.operators.vectordb.adapters.outbound.milvus.adapter import MilvusAdapter

        base = "docpipe.core.operators.vectordb.adapters.outbound.milvus"
        with (
            patch(f"{base}.adapter.MilvusClient") as mock_client_cls,
            pytest.raises(DocpipeException) as exc_info,
        ):
            MilvusAdapter(collection_name="c", auth_type="lite", uri="./demo.db", index_type="HNSW")
        message = str(exc_info.value)
        assert "HNSW" in message
        assert "FLAT" in message
        assert "Milvus Lite" in message
        mock_client_cls.assert_not_called()

    @pytest.mark.parametrize("auth_type", [None, "standalone", "grpc", "uri", "token"])
    def test_non_lite_without_index_type_uses_hnsw(self, auth_type):
        extra_config = {} if auth_type is None else {"auth_type": auth_type}
        index_type, _ = self._build(extra_config)
        assert index_type == "HNSW"

    def test_lite_with_sparse_mode_resolves_dense_field_to_flat(self):
        """In sparse mode the dense field of a hybrid collection also defaults to FLAT on Lite."""
        index_type, vector_mode = self._build({"auth_type": "lite", "uri": "./demo.db", "add_sparse_vector": True})
        assert index_type == "FLAT"
        assert vector_mode == "sparse"


class TestMilvusAdapterIndexDocuments:
    """index_documents reports rows rejected before insert together with insert failures."""

    def test_merges_rejected_rows_with_insert_failures(self):
        adapter = _make_adapter()
        rejected = [{"index": {"_id": "too_long", "error": {"reason": "over VARCHAR limit"}}}]
        insert_failed = [{"index": {"_id": "insert_err", "error": {"reason": "connection lost"}}}]
        batches = [[{"pk": "ok"}]]
        adapter.batch_processor.create_batches.return_value = (batches, rejected)
        adapter.batch_processor.process_batches.return_value = (1, insert_failed)

        success_count, failed_items = adapter.index_documents([("ok", {}), ("too_long", {}), ("insert_err", {})])

        adapter.batch_processor.process_batches.assert_called_once_with(batches=batches)
        assert success_count == 1
        assert failed_items == rejected + insert_failed


class TestMilvusAdapterChunkDeduplication:
    """Tests for Milvus adapter chunk-level deduplication and existence checking."""

    def test_insert_new_chunk_queries_existing_and_inserts(self):
        """A new chunk that does not exist in the collection should be inserted."""
        adapter = _make_adapter()
        # Mock batch processor behavior
        batches = [[{"pk": "new_chunk_pk"}]]
        adapter.batch_processor.create_batches.return_value = (batches, [])
        adapter.batch_processor.process_batches.return_value = (1, [])
        adapter.batch_processor.get_chunk_ids_for_documents.return_value = {}

        documents = [("new_chunk_pk", {"id": "doc_1"})]

        success_count, failed_items = adapter.index_documents(documents)

        # Verify get_chunk_ids_for_documents was called because doc_1 wasn't in cache
        adapter.batch_processor.get_chunk_ids_for_documents.assert_called_once_with(doc_ids=["doc_1"])
        adapter.batch_processor.create_batches.assert_called_once_with(documents=documents)
        adapter.batch_processor.process_batches.assert_called_once_with(batches=batches)
        assert success_count == 1
        assert len(failed_items) == 0

    def test_insert_existing_chunk_skips_insertion(self):
        """An identical chunk that already exists in the collection should be skipped."""
        adapter = _make_adapter()
        # Pre-populate the cache with the existing chunk PK
        adapter._cached_pks["doc_1"] = {"existing_chunk_pk"}

        documents = [("existing_chunk_pk", {"id": "doc_1"})]

        success_count, failed_items = adapter.index_documents(documents)

        # Verify no batch processing or inserts occurred
        adapter.batch_processor.get_chunk_ids_for_documents.assert_not_called()
        adapter.batch_processor.create_batches.assert_not_called()
        adapter.batch_processor.process_batches.assert_not_called()

        # Success count should still reflect that the chunk exists (successful state)
        assert success_count == 1
        assert len(failed_items) == 0

    def test_insert_multiple_chunks_filters_correctly(self):
        """In a mixed batch of existing and new chunks, only new chunks are inserted."""
        adapter = _make_adapter()
        # Pre-populate cache for doc_1 (which has an existing chunk)
        # doc_2 is not in cache yet and should be queried
        adapter._cached_pks["doc_1"] = {"existing_chunk_pk"}
        adapter.batch_processor.get_chunk_ids_for_documents.return_value = {"doc_2": set()}

        # Chunk 1 (exists), Chunk 2 (new)
        documents = [
            ("existing_chunk_pk", {"id": "doc_1"}),
            ("new_chunk_pk", {"id": "doc_2"}),
        ]

        batches = [[{"pk": "new_chunk_pk"}]]
        adapter.batch_processor.create_batches.return_value = (batches, [])
        adapter.batch_processor.process_batches.return_value = (1, [])

        success_count, failed_items = adapter.index_documents(documents)

        # Verify cache lookup was performed for the missing doc_2
        adapter.batch_processor.get_chunk_ids_for_documents.assert_called_once_with(doc_ids=["doc_2"])

        # Verify ONLY the new chunk was prepared and processed
        adapter.batch_processor.create_batches.assert_called_once_with(documents=[("new_chunk_pk", {"id": "doc_2"})])
        adapter.batch_processor.process_batches.assert_called_once_with(batches=batches)

        # Total success count is 2 (1 inserted + 1 skipped)
        assert success_count == 2
        assert len(failed_items) == 0
