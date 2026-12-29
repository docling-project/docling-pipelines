# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for PineconeResourceMetadata and VectorDBMetadataFetcher routing."""

import sys
import types
from unittest.mock import MagicMock

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.pinecone.resource_metadata import PineconeResourceMetadata
from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher


def _empty_result() -> dict:
    return {
        "available_resources": [],
        "selected_resource_schema": {},
        "feature_mappings": [],
        "is_docpipe_supported_resource": {},
        "stored_resource_metadata": {},
    }


class TestPineconeResourceMetadata:
    """Tests for PineconeResourceMetadata."""

    def test_project_mappable_features_drops_sparse_without_mutating(self) -> None:
        available = {
            "id": {"type": "text"},
            "embeddings": {"type": "vector"},
            "sparse_embeddings": {"type": "vector_sparse"},
        }
        projected = PineconeResourceMetadata.project_mappable_features(available_features=available)
        assert "sparse_embeddings" not in projected
        assert set(projected.keys()) == {"id", "embeddings"}
        assert "sparse_embeddings" in available

    def test_fetcher_routes_pinecone_project_mappable_features(self) -> None:
        available = {
            "embeddings": {"type": "vector"},
            "sparse_embeddings": {"type": "vector_sparse"},
        }
        projected = VectorDBMetadataFetcher.project_mappable_features(
            adapter_name="pinecone",
            available_features=available,
        )
        assert "sparse_embeddings" not in projected

    def test_fetch_live_index_metadata_and_normalized_stored_metadata(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        mock_indexes = MagicMock()
        mock_indexes.names.return_value = ["idx-a", "idx-b"]
        mock_pc.list_indexes.return_value = mock_indexes
        mock_pc.describe_index.return_value = {"dimension": 384, "metric": "cosine"}
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        res = PineconeResourceMetadata().fetch(
            provider_config={"index_name": "idx-a", "api_key": "pcsk_valid"},  # pragma: allowlist secret
            operator_config={},
            available_features={"id": {"type": "text"}, "embeddings": {"type": "vector"}},
            normalise_feature_mappings=VectorDBMetadataFetcher._normalise_feature_mappings,
            default_feature_mappings_from_features=VectorDBMetadataFetcher._default_feature_mappings_from_features,
            empty_result=_empty_result,
        )

        assert res["available_resources"] == ["idx-a", "idx-b"]
        assert res["stored_resource_metadata"] == {
            "vector_similarity": "cosine",
            "dimension_size": 384,
            "index_type": None,
        }
        assert res["selected_resource_schema"]["vector"]["dimension"] == 384
        assert res["is_docpipe_supported_resource"] == {
            "supported": True,
            "collection_name": "idx-a",
            "reason": None,
        }

    def test_fetch_unreachable_returns_empty_fallback_without_raising(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mock_pc = MagicMock()
        mock_pc.list_indexes.side_effect = ConnectionError("unreachable with pcsk_secret")
        monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=MagicMock(return_value=mock_pc)))

        res = PineconeResourceMetadata().fetch(
            provider_config={"index_name": "idx-a", "api_key": "pcsk_secret"},  # pragma: allowlist secret
            operator_config={},
            available_features={"id": {"type": "text"}},
            normalise_feature_mappings=VectorDBMetadataFetcher._normalise_feature_mappings,
            default_feature_mappings_from_features=VectorDBMetadataFetcher._default_feature_mappings_from_features,
            empty_result=_empty_result,
        )
        assert res == _empty_result()

    @pytest.mark.parametrize("bad_cfg", [None, "", {}, {"index_name": "idx-a"}])
    def test_blank_or_unconfigured_provider_config_skips_connection(self, bad_cfg) -> None:
        res = PineconeResourceMetadata().fetch(
            provider_config=bad_cfg,
            operator_config={},
            available_features={"id": {"type": "text"}},
            normalise_feature_mappings=VectorDBMetadataFetcher._normalise_feature_mappings,
            default_feature_mappings_from_features=VectorDBMetadataFetcher._default_feature_mappings_from_features,
            empty_result=_empty_result,
        )
        assert res == _empty_result()

    def test_fetcher_fetch_metadata_routes_pinecone_and_handles_missing_secret(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("UNSET_PINECONE_ENRICH_KEY", raising=False)
        res = VectorDBMetadataFetcher().fetch_metadata(
            adapter_name="pinecone",
            operator_config={
                "provider": "pinecone",
                "provider_config": {
                    "index_name": "idx-a",
                    "api_key": "${UNSET_PINECONE_ENRICH_KEY}",
                },
            },
            available_features={"id": {"type": "text"}, "embeddings": {"type": "vector"}},
        )
        assert res["available_resources"] == []
        assert res["selected_resource_schema"] == {}
