# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the vector query adapters with the store clients replaced.

``tests/integration/retrieval`` runs the same adapters against real stores.
"""

import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from opensearchpy.exceptions import ConnectionError as OpenSearchConnectionError
from pymilvus import MilvusException

from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.core.retrieval.adapters.vector import (
    milvus_query_adapter,
    opensearch_query_adapter,
    weaviate_query_adapter,
)
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.adapters.vector.milvus_query_adapter import MilvusVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.opensearch_query_adapter import OpenSearchVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.weaviate_query_adapter import WeaviateVectorQueryAdapter
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.exceptions.docpipe_exceptions import DocpipeException

_TARGET = VectorStoreTarget(
    document_set_id="set",
    provider="any",
    path="Docs",
    connection={"host": "localhost"},
    embedding=EmbeddingModel(provider="litellm", model_id="m", dimension_size=2),
    document_id_field="my_id",
    text_field="my_text",
    vector_field="my_vector",
)
_HYBRID_TARGET = replace(_TARGET, sparse_field="my_sparse")


def _search(adapter: VectorStoreQueryPort, target: VectorStoreTarget) -> list[Hit]:
    return adapter.search(target=target, query_vector=[0.1, 0.2], query_text="question", limit=5, timeout_seconds=1.5)


@pytest.fixture
def connection_class(monkeypatch: pytest.MonkeyPatch) -> dict[str, MagicMock]:
    """Replace the connection class of each provider."""
    classes = {"opensearch": MagicMock(), "milvus": MagicMock(), "weaviate": MagicMock()}
    monkeypatch.setattr(opensearch_query_adapter, "OpenSearchClient", classes["opensearch"])
    monkeypatch.setattr(milvus_query_adapter, "MilvusClient", classes["milvus"])
    monkeypatch.setattr(weaviate_query_adapter, "WeaviateClient", classes["weaviate"])
    return classes


@pytest.mark.parametrize(
    ("adapter", "supports_acl_filter"),
    [
        (OpenSearchVectorQueryAdapter, True),
        (MilvusVectorQueryAdapter, False),
        (WeaviateVectorQueryAdapter, False),
    ],
)
def test_only_opensearch_can_filter_by_user(adapter: type[VectorStoreQueryPort], supports_acl_filter: bool) -> None:
    assert adapter.supports_acl_filter is supports_acl_filter


@pytest.mark.parametrize(
    "adapter", [OpenSearchVectorQueryAdapter(), MilvusVectorQueryAdapter(), WeaviateVectorQueryAdapter()]
)
def test_connection_is_closed_when_the_search_fails(
    adapter: VectorStoreQueryPort, connection_class: dict[str, MagicMock]
) -> None:
    connection = connection_class[adapter.provider].return_value
    connection.connect.side_effect = RuntimeError

    with pytest.raises(RuntimeError):
        _search(adapter, _TARGET)

    connection.close.assert_called_once()


class TestOpenSearch:
    @pytest.fixture
    def client(self, connection_class: dict[str, MagicMock]) -> MagicMock:
        client = connection_class["opensearch"].return_value.connect.return_value
        client.search.return_value = {"hits": {"hits": [{"_score": 0.9, "_source": {"my_id": "doc"}}]}}
        return client

    def _sent_body(self, *, client: MagicMock, target: VectorStoreTarget) -> dict[str, Any]:
        _search(OpenSearchVectorQueryAdapter(), target)
        return client.search.call_args.kwargs["body"]

    def test_missing_text_gives_a_hit_without_text(self, client: MagicMock) -> None:
        assert _search(OpenSearchVectorQueryAdapter(), _TARGET) == [Hit(document_id="doc", text=None, score=0.9)]

    def test_unprotected_store_has_no_filter(self, client: MagicMock) -> None:
        assert self._sent_body(client=client, target=_TARGET) == {
            "size": 5,
            "_source": ["my_id", "my_text"],
            "query": {"knn": {"my_vector": {"vector": [0.1, 0.2], "k": 5}}},
        }

    def test_both_hybrid_queries_carry_the_filter(self, client: MagicMock) -> None:
        target = replace(_HYBRID_TARGET, acl_user="alice", allowed_users_field="readers")

        knn, keywords = self._sent_body(client=client, target=target)["query"]["hybrid"]["queries"]

        assert knn["knn"]["my_vector"]["filter"] == {"term": {"readers": "alice"}}
        assert keywords["bool"] == {
            "must": {"match": {"my_text": "question"}},
            "filter": {"term": {"readers": "alice"}},
        }

    def test_local_principal_matches_nothing(self, client: MagicMock) -> None:
        target = replace(_TARGET, acl_user=LOCAL_PRINCIPAL_USERNAME, allowed_users_field="readers")

        body = self._sent_body(client=client, target=target)

        assert body["query"]["knn"]["my_vector"]["filter"] == {"bool": {"must_not": [{"match_all": {}}]}}

    def test_settings_from_the_environment_are_converted(
        self, client: MagicMock, connection_class: dict[str, MagicMock]
    ) -> None:
        settings = {
            "host": "h",
            "port": "9201",
            "verify_certs": "false",
            "password": "$ecret",
        }  # pragma: allowlist secret

        _search(OpenSearchVectorQueryAdapter(), replace(_TARGET, connection=settings))

        sent = connection_class["opensearch"].call_args.kwargs
        assert (sent["port"], sent["verify_certs"], sent["password"], sent["timeout"]) == (9201, False, "$ecret", 2)


class TestMilvus:
    @pytest.fixture
    def client(self, connection_class: dict[str, MagicMock]) -> MagicMock:
        client = connection_class["milvus"].return_value.connect.return_value
        client.describe_collection.return_value = {"fields": [{"name": "my_text"}, {"name": "my_vector"}]}
        client.list_indexes.return_value = ["index"]
        client.describe_index.return_value = {"metric_type": "COSINE"}
        client.search.return_value = [[{"distance": 0.25, "entity": {"my_text": "text"}}]]
        client.hybrid_search.return_value = [[{"distance": 0.03, "entity": {"my_text": "text"}}]]
        return client

    def test_only_existing_fields_are_requested(self, client: MagicMock) -> None:
        assert _search(MilvusVectorQueryAdapter(), _TARGET) == [Hit(document_id=None, text="text", score=0.25)]
        assert client.search.call_args.kwargs["output_fields"] == ["my_text"]

    def test_l2_distance_becomes_a_score(self, client: MagicMock) -> None:
        client.describe_index.return_value = {"metric_type": "L2"}

        [hit] = _search(MilvusVectorQueryAdapter(), _TARGET)

        assert hit.score == 0.8

    def test_hybrid_search_uses_both_fields(self, client: MagicMock) -> None:
        [hit] = _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET)

        requests = client.hybrid_search.call_args.kwargs["reqs"]
        assert [(request.anns_field, request.data) for request in requests] == [
            ("my_vector", [[0.1, 0.2]]),
            ("my_sparse", ["question"]),
        ]
        assert hit.score == 0.03
        client.search.assert_not_called()

    def test_failed_hybrid_search_falls_back_to_dense(
        self, client: MagicMock, caplog: pytest.LogCaptureFixture
    ) -> None:
        client.hybrid_search.side_effect = MilvusException(message="no route to secret-host")

        [hit] = _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET)

        assert hit.score == 0.25
        assert "using dense search" in caplog.text
        assert "secret-host" not in caplog.text


class TestWeaviate:
    @pytest.fixture
    def query(self, connection_class: dict[str, MagicMock]) -> MagicMock:
        query = connection_class["weaviate"].return_value.connect.return_value.collections.get.return_value.query
        row = SimpleNamespace(properties={"my_text": "text"}, metadata=SimpleNamespace(distance=0.25, score=0.7))
        query.near_vector.return_value.objects = [row]
        query.hybrid.return_value.objects = [row]
        return query

    def test_dense_search_uses_the_named_vector(self, query: MagicMock) -> None:
        assert _search(WeaviateVectorQueryAdapter(), _TARGET) == [Hit(document_id=None, text="text", score=0.75)]
        assert query.near_vector.call_args.kwargs["target_vector"] == "my_vector"
        query.hybrid.assert_not_called()

    def test_hybrid_search_matches_words_in_the_text_field(self, query: MagicMock) -> None:
        [hit] = _search(WeaviateVectorQueryAdapter(), _HYBRID_TARGET)

        sent = query.hybrid.call_args.kwargs
        assert (sent["query"], sent["query_properties"], sent["target_vector"]) == (
            "question",
            ["my_text"],
            "my_vector",
        )
        assert hit.score == 0.7

    def test_settings_are_passed_on_and_not_expanded_again(
        self, query: MagicMock, connection_class: dict[str, MagicMock]
    ) -> None:
        settings = {"host": "h", "port": "8081", "api_key": "$ecret", "index_type": "hnsw"}  # pragma: allowlist secret

        _search(WeaviateVectorQueryAdapter(), replace(_TARGET, connection=settings))

        connection_class["weaviate"].assert_called_once_with(
            host="h",
            port=8081,
            api_key="$ecret",  # pragma: allowlist secret
            skip_init_checks=True,
            timeout_init=2,
            timeout_query=2,
            resolve_env_vars=False,
        )


@pytest.mark.parametrize(
    ("adapter", "settings"),
    [
        (OpenSearchVectorQueryAdapter(), {"use_ssl": False}),
        (MilvusVectorQueryAdapter(), {"auth_type": "standalone"}),
        (WeaviateVectorQueryAdapter(), {}),
    ],
)
def test_unreachable_host_is_not_logged(
    adapter: VectorStoreQueryPort, settings: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    """Uses the real clients, because it is their own log lines that hold the address."""
    caplog.set_level(logging.DEBUG)
    settings = {"host": "secret-host.invalid", "port": 1, "username": "u", **settings}
    settings["password"] = "hunter2"  # pragma: allowlist secret

    with pytest.raises((DocpipeException, OpenSearchConnectionError)):
        _search(adapter, replace(_TARGET, connection=settings))

    assert "secret-host" not in caplog.text
    assert "hunter2" not in caplog.text


def test_client_logs_come_back_after_a_search(caplog: pytest.LogCaptureFixture) -> None:
    client_logger = logging.getLogger("opensearch")
    with muted_client_logs():
        client_logger.warning("during")
    client_logger.warning("after")

    assert caplog.messages == ["after"]
