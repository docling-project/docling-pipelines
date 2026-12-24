# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeIndexManager lifecycle, polling, schema validation, and direct-host mode."""

import sys
import types
from unittest.mock import MagicMock

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.index_manager import PineconeIndexManager
from docpipe.exceptions.docpipe_exceptions import DocpipeException


def _make_fake_pinecone_module(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    serverless_spec = MagicMock(side_effect=lambda **kw: ("ServerlessSpec", kw))
    pod_spec = MagicMock(side_effect=lambda **kw: ("PodSpec", kw))
    fake_mod = types.SimpleNamespace(ServerlessSpec=serverless_spec, PodSpec=pod_spec)
    monkeypatch.setitem(sys.modules, "pinecone", fake_mod)
    return serverless_spec, pod_spec


class TestPineconeIndexManager:
    """Tests for PineconeIndexManager."""

    def test_create_serverless_index_and_poll_until_ready(self, monkeypatch: pytest.MonkeyPatch) -> None:
        serverless_spec, _ = _make_fake_pinecone_module(monkeypatch)
        monkeypatch.setattr(
            "docpipe.core.operators.vectordb.adapters.outbound.pinecone.index_manager.time.sleep",
            lambda _s: None,
        )

        mock_client = MagicMock()
        mock_client.has_index.return_value = False
        mock_client.describe_index.side_effect = [
            {"status": {"ready": False}},
            {"status": {"ready": True}},
        ]
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client

        mgr = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="my-idx",
            spec_type="serverless",
            cloud="aws",
            region="us-east-1",
            metric="cosine",
        )
        mgr.create_index(dimension_mapping={"vector_embeddings": 384})

        serverless_spec.assert_called_once_with(cloud="aws", region="us-east-1")
        mock_client.create_index.assert_called_once()
        assert mock_client.describe_index.call_count == 2

    def test_create_pod_index_passes_pod_spec(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _, pod_spec = _make_fake_pinecone_module(monkeypatch)
        mock_client = MagicMock()
        mock_client.has_index.return_value = False
        mock_client.describe_index.return_value = {"status": {"ready": True}}
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client

        mgr = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="pod-idx",
            spec_type="pod",
            environment="us-east1-gcp",
            pod_type="p1.x1",
            pods=2,
            replicas=3,
            metric="dotproduct",
        )
        mgr.create_index(dimension_mapping={"vector_embeddings": 768})

        pod_spec.assert_called_once_with(
            environment="us-east1-gcp",
            pod_type="p1.x1",
            pods=2,
            replicas=3,
        )
        mock_client.create_index.assert_called_once()

    def test_readiness_polling_timeout_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _make_fake_pinecone_module(monkeypatch)
        clock = iter([0.0, 10.0, 10.0])
        monkeypatch.setattr(
            "docpipe.core.operators.vectordb.adapters.outbound.pinecone.index_manager.time.monotonic",
            lambda: next(clock),
        )
        monkeypatch.setattr(
            "docpipe.core.operators.vectordb.adapters.outbound.pinecone.index_manager.time.sleep",
            lambda _s: None,
        )

        mock_client = MagicMock()
        mock_client.has_index.return_value = False
        mock_client.describe_index.return_value = {"status": {"ready": False}}
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client

        mgr = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="slow-idx",
            index_ready_timeout=5,
        )
        with pytest.raises(DocpipeException, match="Timed out"):
            mgr.create_index(dimension_mapping={"vector_embeddings": 384})

    def test_existing_index_dimension_mismatch_raises(self) -> None:
        mock_client = MagicMock()
        mock_client.has_index.return_value = True
        mock_client.describe_index.return_value = {"dimension": 768, "metric": "cosine"}
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client

        mgr = PineconeIndexManager(client_manager=client_mgr, index_name="my-idx")
        with pytest.raises(DocpipeException, match="dimension 768"):
            mgr.create_index(dimension_mapping={"vector_embeddings": 384})

    def test_existing_index_metric_mismatch_raises(self) -> None:
        mock_client = MagicMock()
        mock_client.has_index.return_value = True
        mock_client.describe_index.return_value = {"dimension": 384, "metric": "euclidean"}
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client

        mgr = PineconeIndexManager(client_manager=client_mgr, index_name="my-idx", metric="cosine")
        with pytest.raises(DocpipeException, match="euclidean"):
            mgr.validate_existing_schema(dimension_mapping={"vector_embeddings": 384})

    def test_direct_host_bypasses_control_plane_and_validates_stats_dimension(self) -> None:
        mock_client = MagicMock()
        mock_index = MagicMock()
        mock_index.describe_index_stats.return_value = {"dimension": 384}
        client_mgr = MagicMock()
        client_mgr.get_client.return_value = mock_client
        client_mgr.get_index.return_value = mock_index

        mgr = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="my-idx",
            host="https://my-idx.svc.pinecone.io",
        )
        assert mgr.index_exists() is True
        mgr.create_index(dimension_mapping={"vector_embeddings": 384})

        mock_client.has_index.assert_not_called()
        mock_client.create_index.assert_not_called()
        mock_client.describe_index.assert_not_called()
        mock_index.describe_index_stats.assert_called_once()

    def test_direct_host_dimension_mismatch_raises(self) -> None:
        mock_index = MagicMock()
        mock_index.describe_index_stats.return_value = {"dimension": 512}
        client_mgr = MagicMock()
        client_mgr.get_index.return_value = mock_index

        mgr = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="my-idx",
            host="https://my-idx.svc.pinecone.io",
        )
        with pytest.raises(DocpipeException, match="512"):
            mgr.validate_existing_schema(dimension_mapping={"vector_embeddings": 384})

    def test_safety_net_rejects_sparse_and_multi_dense_vectors(self) -> None:
        client_mgr = MagicMock()
        mgr_sparse = PineconeIndexManager(
            client_manager=client_mgr,
            index_name="my-idx",
            add_sparse_vector=True,
        )
        with pytest.raises(DocpipeException, match="Sparse"):
            mgr_sparse.create_index(dimension_mapping={"vector_embeddings": 384})

        mgr_multi = PineconeIndexManager(client_manager=client_mgr, index_name="my-idx")
        with pytest.raises(DocpipeException, match="exactly one dense vector"):
            mgr_multi.create_index(dimension_mapping={"vec_a": 384, "vec_b": 768})
