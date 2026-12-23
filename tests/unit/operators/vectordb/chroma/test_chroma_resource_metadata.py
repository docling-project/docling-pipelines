# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the Chroma metadata that flow enrichment shows."""

from typing import Any

import httpx
import pytest

from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher
from docpipe.integrations.secrets.secret_value import SecretValue

from .conftest import FEATURES
from .fakes import FakeServer

_COSINE = {"hnsw": {"space": "cosine"}}


def _enrich(*, mappings: list[dict[str, str]] | None = None, **provider_config: Any) -> dict[str, Any]:
    return VectorDBMetadataFetcher().fetch_metadata(
        adapter_name="chroma",
        operator_config={"provider": "chroma", "provider_config": provider_config, "feature_mappings": mappings},
        available_features={**FEATURES, "allowed_users": {"type": "string"}, "sparse": {"type": "vector_sparse"}},
    )


def _support(result: dict[str, Any]) -> dict[str, Any]:
    support: dict[str, Any] = result["is_docpipe_supported_resource"]
    return support


def test_existing_collection(server: FakeServer) -> None:
    collection = server.add_collection(name="docs", configuration=_COSINE)
    collection._model.dimension = 3
    collection.records["1"] = {"metadata": {"title": "a", "page": 1, "docpipe_file_key": "k"}, "document": "text"}
    result = _enrich(collection_name="docs")
    assert result["available_resources"] == ["docs"]
    assert result["stored_resource_metadata"] == {
        "vector_similarity": "cosine",
        "dimension_size": 3,
        "index_type": None,
    }
    assert _support(result) == {"collection_name": "docs", "supported": True}
    schema = result["selected_resource_schema"]
    assert set(schema) == {"embedding", "document", "title", "page"}
    assert schema["page"]["type"] == "INT"
    mapped = {entry["feature_name"] for entry in result["feature_mappings"]}
    assert "embeddings" in mapped
    assert not mapped & {"allowed_users", "sparse"}


def test_saved_mappings_are_kept(server: FakeServer) -> None:
    saved = [{"feature_name": name, "mapped_column_name": f"my_{name}"} for name in ("name", "allowed_users")]
    assert [entry["mapped_column_name"] for entry in _enrich(mappings=saved, host="localhost")["feature_mappings"]] == [
        "my_name"
    ]


def test_metric_mismatch(server: FakeServer) -> None:
    server.add_collection(name="docs", configuration={"spann": {"space": "l2"}})
    support = _support(_enrich(collection_name="docs"))
    assert support["supported"] is False
    assert "'l2'" in support["reason"]


def test_unknown_metric(server: FakeServer) -> None:
    server.add_collection(name="docs", configuration={})
    support = _support(_enrich(collection_name="docs"))
    assert support["supported"] is False
    assert "did not report the distance metric" in support["reason"]


def test_stored_embedding_function(server: FakeServer) -> None:
    """The fake fails the test when something reads the properties that would build the function."""
    function = {"type": "known", "name": "openai", "config": {}}
    server.add_collection(name="docs", configuration={**_COSINE, "embedding_function": function})
    support = _support(_enrich(collection_name="docs"))
    assert support["supported"] is False
    assert "openai" in support["reason"]


def test_all_collections_are_listed_without_a_selection(server: FakeServer) -> None:
    for number in range(301):
        server.add_collection(name=f"c{number:03}", configuration={})
    result = _enrich(host="localhost")
    assert len(result["available_resources"]) == 301
    assert result["selected_resource_schema"] == {}


@pytest.mark.parametrize("config", [{}, {"collection_name": "", "host": None}, {"batch_size": 10}])
def test_blank_configuration_does_not_connect(server: FakeServer, config: dict[str, Any]) -> None:
    result = _enrich(**config)
    assert result["available_resources"] == []
    assert not _support(result).get("error")
    assert server.clients == []


def test_unreachable_server(server: FakeServer) -> None:
    def refuse() -> None:
        raise httpx.ConnectError("chroma.internal refused s3cret")

    server.on_connect = refuse
    support = _support(
        _enrich(
            collection_name="docs",
            host=SecretValue(value="chroma.internal"),
            secure=True,
            auth_type="token",
            api_key=SecretValue(value="s3cret"),
        )
    )
    assert support["supported"] is False
    assert "Failed to connect" in support["error"]
    assert "s3cret" not in support["error"]
    assert "chroma.internal" not in support["error"]


def test_failure_after_connecting_returns_the_client(server: FakeServer) -> None:
    def fail() -> None:
        raise httpx.ReadTimeout("slow")

    server.add_collection(name="docs", configuration=_COSINE)
    server.on_get = fail
    assert _support(_enrich(collection_name="docs"))["supported"] is False
    from docpipe.core.operators.vectordb.adapters.outbound.chroma import client_pool

    assert [entry.users for entry in client_pool._POOL._entries.values()] == [0]


def test_invalid_configuration(server: FakeServer) -> None:
    assert "host" in _support(_enrich(host="http://x"))["error"]
    assert server.clients == []


@pytest.mark.usefixtures("no_sdk")
def test_missing_client() -> None:
    assert "'chroma' extra" in _support(_enrich(host="localhost"))["error"]
    projected = VectorDBMetadataFetcher.project_mappable_features(
        adapter_name="chroma",
        available_features={
            **FEATURES,
            "bits": {"type": "vector_binary"},
            "more_bits": {"type": "vector", "vector_type": "binary"},
        },
    )
    assert projected == FEATURES
