# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeAdapter and VectorDBOperator integration."""

import sys
import types
from unittest.mock import MagicMock

import pytest

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.operators.vectordb.adapters.outbound.factories.vector_store_factory import VectorStoreFactory
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.adapter import PineconeAdapter
from docpipe.core.operators.vectordb.ports.outbound.vector_store import VectorStorePort
from docpipe.core.operators.vectordb.vectordb_operator import VectorDBOperator
from docpipe.exceptions.docpipe_exceptions import DocpipeException


class TestPineconeAdapter:
    """Tests for PineconeAdapter."""

    def test_implements_vector_store_port_and_registered_lazily(self) -> None:
        assert issubclass(PineconeAdapter, VectorStorePort)
        assert "pinecone" in VectorStoreFactory.list_adapters()

    def test_operator_metadata_exposes_pinecone_without_sdk(self) -> None:
        meta = VectorDBOperator.get_metadata()
        attrs = meta["attributes"]
        assert "pinecone" in attrs["provider"]["valid_values"]
        pinecone_schema = attrs["provider_config"]["providers"]["pinecone"]
        props = pinecone_schema.get("properties", pinecone_schema)
        for field in (
            "index_name",
            "api_key",
            "namespace",
            "host",
            "cloud",
            "region",
            "spec_type",
            "environment",
            "pod_type",
            "replicas",
            "pods",
            "metric",
            "batch_size",
            "timeout",
            "index_ready_timeout",
        ):
            assert field in props
        assert props["api_key"].get("sensitive") is True
        assert meta["secret_fields_by_provider"]["provider"]["pinecone"] == ["provider_config.api_key"]

    def test_vault_placeholder_defers_connection_during_flow_validation(self) -> None:
        adapter = PineconeAdapter(
            index_name="my-idx",
            api_key=DocpipeConstants.VAULT_PLACEHOLDER,
            validating_flow=True,
        )
        assert adapter.client_manager is None

    def test_rejects_binary_vector_feature_type(self) -> None:
        with pytest.raises(DocpipeException, match="Binary vector"):
            PineconeAdapter.validate_vector_feature_types(feature_types={"embeddings": "vector_binary"})

    def test_rejects_add_sparse_vector_in_validation_and_safety_net(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        adapter = PineconeAdapter(
            index_name="my-idx",
            api_key="pcsk_test",  # pragma: allowlist secret
            add_sparse_vector=True,
        )
        errors: list[str] = []
        warnings: list[str] = []
        adapter.validate_configuration(errors=errors, warnings=warnings)
        assert any("Sparse" in err for err in errors)

        with pytest.raises(DocpipeException, match="Sparse"):
            adapter.create_index(dimension_mapping={"embeddings": 384})

    def test_rejects_multiple_dense_vector_columns(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        adapter = PineconeAdapter(
            index_name="my-idx",
            api_key="pcsk_test",  # pragma: allowlist secret
            available_features={
                "emb_a": {"type": "vector", "available_for_vector_db": True},
                "emb_b": {"type": "vector", "available_for_vector_db": True},
            },
        )
        errors: list[str] = []
        warnings: list[str] = []
        adapter.validate_configuration(errors=errors, warnings=warnings)
        assert any("emb_a" in err and "emb_b" in err for err in errors)

        with pytest.raises(DocpipeException, match="emb_a"):
            adapter.create_index(dimension_mapping={"emb_a": 384, "emb_b": 768})

    def test_pod_without_id_mapping_reports_validation_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        adapter = PineconeAdapter(
            index_name="pod-idx",
            api_key="pcsk_test",  # pragma: allowlist secret
            spec_type="pod",
            environment="us-east1-gcp",
            pod_type="p1.x1",
            feature_mappings=[{"feature_name": "name", "mapped_column_name": "document_name"}],
        )
        errors: list[str] = []
        warnings: list[str] = []
        adapter.validate_configuration(errors=errors, warnings=warnings)
        assert any("id" in err and "pod" in err for err in errors)

    def test_non_applicable_feature_warnings_acl_and_schema_template(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        adapter = PineconeAdapter(
            index_name="my-idx",
            api_key="pcsk_test",  # pragma: allowlist secret
            schema_template_path="/some/template.json",
            feature_mappings=[
                {"feature_name": "id", "mapped_column_name": "document_id"},
                {"feature_name": "allowed_users", "mapped_column_name": "allowed_users"},
            ],
        )
        assert all(m["feature_name"] != "allowed_users" for m in adapter.feature_mappings)
        errors: list[str] = []
        warnings: list[str] = []
        adapter.validate_configuration(errors=errors, warnings=warnings)
        assert len(warnings) == 2
        assert any("schema_template_path" in w for w in warnings)
        assert any("allowed_users" in w for w in warnings)

    def test_ignores_dense_vector_column_not_available_for_vectordb(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        adapter = PineconeAdapter(
            index_name="my-idx",
            api_key="pcsk_test",  # pragma: allowlist secret
            available_features={
                "emb_a": {"type": "vector", "available_for_vector_db": True},
                "emb_b": {"type": "vector", "available_for_vector_db": False},
            },
        )
        errors: list[str] = []
        warnings: list[str] = []
        adapter.validate_configuration(errors=errors, warnings=warnings)
        assert errors == []

    def test_operator_validate_rejects_binary_vector_and_defers_vault(self) -> None:
        op = VectorDBOperator(
            config={
                "provider": "pinecone",
                "validating_flow": True,
                "validation_feature_types": {"embeddings": "vector_binary"},
                "provider_config": {
                    "index_name": "my-idx",
                    "api_key": DocpipeConstants.VAULT_PLACEHOLDER,
                },
                "available_features": {
                    "doc_id_hash": {"type": "string", "mandatory_for_vector_db": True},
                    "embeddings": {"type": "vector_binary", "available_for_vector_db": True},
                },
                "feature_mappings": [
                    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
                    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
                ],
            }
        )
        errors: list[str] = []
        warnings: list[str] = []
        op.validate(errors=errors, warnings=warnings, available_features=["doc_id_hash", "embeddings"])
        assert any("Binary vector" in e for e in errors)

    def test_operator_transform_end_to_end_with_stale_chunk_cleanup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import pyarrow as pa

        mock_index = MagicMock()
        mock_index.list.return_value = [["stale_pk_old"]]
        mock_pc = MagicMock()
        mock_pc.has_index.return_value = True
        mock_pc.describe_index.return_value = {"dimension": 3, "metric": "cosine"}
        mock_pc.Index.return_value = mock_index
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        op = VectorDBOperator(
            config={
                "provider": "pinecone",
                "provider_config": {
                    "index_name": "my-idx",
                    "api_key": "pcsk_test",  # pragma: allowlist secret
                    "namespace": "ns1",
                },
                "available_features": {
                    "doc_id_hash": {"type": "string", "available_for_vector_db": True, "mandatory_for_vector_db": True},
                    "id": {"type": "string", "available_for_vector_db": True},
                    "name": {"type": "string", "available_for_vector_db": True},
                    "content": {"type": "string", "available_for_vector_db": True},
                    "embeddings": {"type": "vector", "available_for_vector_db": True, "mandatory_for_vector_db": True},
                },
                "feature_mappings": [
                    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
                    {"feature_name": "id", "mapped_column_name": "document_id"},
                    {"feature_name": "name", "mapped_column_name": "document_name"},
                    {"feature_name": "content", "mapped_column_name": "text"},
                    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
                ],
            }
        )
        table = pa.table(
            {
                "doc_id_hash": ["hash1"],
                "id": ["file-1"],
                "name": ["doc1.pdf"],
                "content": ["hello world"],
                "embeddings": [[0.1, 0.2, 0.3]],
            }
        )
        tables, meta = op.transform(table)
        assert len(tables) == 1
        assert meta["processed_docs"] == 1
        assert meta["failed_docs_count"] == 0
        mock_index.upsert.assert_called_once()
        mock_index.delete.assert_called_once_with(ids=["stale_pk_old"], namespace="ns1")
