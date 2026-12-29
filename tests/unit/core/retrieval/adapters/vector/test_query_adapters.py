# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the vector query adapters with the store clients replaced.

``tests/integration/retrieval`` runs the same adapters against real stores.
"""

import io
import itertools
import logging
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from opensearchpy import OpenSearch
from opensearchpy.exceptions import ConnectionError as OpenSearchConnectionError
from pymilvus import FunctionType, MilvusException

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
    embedding=EmbeddingModel(provider="litellm", model_id="m"),
    document_id_field="my_id",
    document_name_field="my_name",
    text_field="my_text",
    vector_field="my_vector",
)
_HYBRID_TARGET = replace(_TARGET, sparse_field="my_sparse")


def _search(adapter: VectorStoreQueryPort, target: VectorStoreTarget, *, document_ids: Sequence[str] = ()) -> list[Hit]:
    return adapter.search(
        target=target,
        query_vector=[0.1, 0.2],
        query_text="question",
        limit=5,
        timeout_seconds=1.5,
        document_ids=document_ids,
    )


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


@pytest.mark.parametrize("adapter", [MilvusVectorQueryAdapter(), WeaviateVectorQueryAdapter()])
def test_store_without_a_user_filter_refuses_a_protected_target(
    adapter: VectorStoreQueryPort, connection_class: dict[str, MagicMock]
) -> None:
    with pytest.raises(ValueError, match="cannot filter by user"):
        _search(adapter, replace(_TARGET, acl_user="alice", allowed_users_field="readers"))

    connection_class[adapter.provider].assert_not_called()


@pytest.mark.parametrize(
    ("adapter", "write_settings"),
    [
        (OpenSearchVectorQueryAdapter(), {"index_name": "other", "engine": "not-an-engine"}),
        (MilvusVectorQueryAdapter(), {"collection_name": "other", "vector_mode": "not-a-mode"}),
        (WeaviateVectorQueryAdapter(), {"collection_name": "Other", "index_type": "not-a-type"}),
    ],
)
def test_connection_copied_from_a_flow_is_accepted(
    adapter: VectorStoreQueryPort, write_settings: dict[str, Any], connection_class: dict[str, MagicMock]
) -> None:
    """Write settings are ignored, and a setting without a value uses its default."""
    connection = connection_class[adapter.provider]
    connection.return_value.connect.side_effect = RuntimeError

    with pytest.raises(RuntimeError):
        _search(adapter, replace(_TARGET, connection={"host": "h", "port": None, **write_settings}))

    sent = connection.call_args.kwargs
    assert sent["host"] == "h"
    assert isinstance(sent["port"], int)
    assert not write_settings.keys() & sent.keys()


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


def _field_mapping(**types: str) -> dict[str, Any]:
    """Shape a field mapping answer for one index, with ``_`` for the dot in a field name."""
    fields = {
        name.replace("_", "."): {"mapping": {name.split("_")[-1]: {"type": kind}}} for name, kind in types.items()
    }
    return {"mappings": fields}


class TestOpenSearch:
    @pytest.fixture
    def client(self, connection_class: dict[str, MagicMock]) -> MagicMock:
        client = connection_class["opensearch"].return_value.connect.return_value
        client.indices.get_field_mapping.return_value = {"docs": _field_mapping(readers="keyword")}
        client.search.return_value = {
            "hits": {"hits": [{"_score": 0.9, "_source": {"my_id": "doc", "my_name": "a.pdf"}}]}
        }
        return client

    def _sent_body(self, *, client: MagicMock, target: VectorStoreTarget) -> dict[str, Any]:
        _search(OpenSearchVectorQueryAdapter(), target)
        return client.search.call_args.kwargs["body"]

    def test_missing_text_gives_a_hit_without_text(self, client: MagicMock) -> None:
        assert _search(OpenSearchVectorQueryAdapter(), _TARGET) == [
            Hit(document_id="doc", document_name="a.pdf", text=None, score=0.9)
        ]

    def test_incomplete_result_is_an_error(self, client: MagicMock) -> None:
        _search(OpenSearchVectorQueryAdapter(), _TARGET)

        assert client.search.call_args.kwargs["allow_partial_search_results"] is False

    def test_unprotected_store_has_no_filter(self, client: MagicMock) -> None:
        assert self._sent_body(client=client, target=_TARGET) == {
            "size": 5,
            "_source": ["my_id", "my_name", "my_text"],
            "query": {"knn": {"my_vector": {"vector": [0.1, 0.2], "k": 5}}},
        }

    def test_both_hybrid_queries_carry_the_filter(self, client: MagicMock) -> None:
        target = replace(_HYBRID_TARGET, acl_user="alice", allowed_users_field="readers")

        knn, keywords = self._sent_body(client=client, target=target)["query"]["hybrid"]["queries"]

        readable = [{"term": {"readers": "alice"}}]
        assert knn["knn"]["my_vector"]["filter"] == {"bool": {"filter": readable}}
        assert keywords["bool"] == {"must": {"match": {"my_text": "question"}}, "filter": readable}

    def test_search_inside_documents_keeps_the_user_filter(self, client: MagicMock) -> None:
        client.indices.get_field_mapping.side_effect = [
            {"docs": _field_mapping(readers="keyword")},
            {"docs": {"mappings": {"my_id.keyword": {"mapping": {"keyword": {"type": "keyword"}}}}}},
        ]
        target = replace(_TARGET, acl_user="alice", allowed_users_field="readers")

        _search(OpenSearchVectorQueryAdapter(), target, document_ids=["a", "b"])

        body = client.search.call_args.kwargs["body"]
        assert body["query"]["knn"]["my_vector"]["filter"] == {
            "bool": {"filter": [{"term": {"readers": "alice"}}, {"terms": {"my_id.keyword": ["a", "b"]}}]}
        }

    def test_analyzed_text_is_filtered_on_its_keyword_part(self, client: MagicMock) -> None:
        client.indices.get_field_mapping.return_value = {
            "docs": _field_mapping(readers="text", readers_keyword="keyword")
        }

        body = self._sent_body(client=client, target=replace(_TARGET, acl_user="bob", allowed_users_field="readers"))

        assert body["query"]["knn"]["my_vector"]["filter"] == {
            "bool": {"filter": [{"term": {"readers.keyword": "bob"}}]}
        }

    @pytest.mark.parametrize(
        "mapping",
        [
            {},
            {"docs": {"mappings": {}}},
            {"docs": _field_mapping(readers="text")},
            {"docs-1": _field_mapping(readers="keyword"), "docs-2": _field_mapping(readers="text")},
            {"docs-1": _field_mapping(readers="keyword"), "docs-2": {"mappings": {}}},
        ],
        ids=["no index", "no field", "text only", "text in one index", "missing in one index"],
    )
    def test_protected_store_is_not_searched_without_an_exact_field(
        self, client: MagicMock, mapping: dict[str, Any]
    ) -> None:
        client.indices.get_field_mapping.return_value = mapping

        with pytest.raises(ValueError, match="cannot be filtered exactly"):
            _search(OpenSearchVectorQueryAdapter(), replace(_TARGET, acl_user="bob", allowed_users_field="readers"))

        client.search.assert_not_called()

    def test_local_principal_matches_nothing(self, client: MagicMock) -> None:
        target = replace(_TARGET, acl_user=LOCAL_PRINCIPAL_USERNAME, allowed_users_field="readers")

        body = self._sent_body(client=client, target=target)

        assert body["query"]["knn"]["my_vector"]["filter"] == {
            "bool": {"filter": [{"bool": {"must_not": [{"match_all": {}}]}}]}
        }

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
        client.describe_collection.return_value = {
            "fields": [{"name": "my_name"}, {"name": "my_text"}, {"name": "my_vector"}],
            "functions": [
                self._bm25(text_field="my_title", output_field="title_words"),
                self._bm25(text_field="my_text", output_field="my_sparse"),
            ],
        }
        client.list_indexes.return_value = ["index"]
        client.describe_index.return_value = {"metric_type": "COSINE"}
        client.search.return_value = [[{"distance": 0.25, "entity": {"my_name": "a.pdf", "my_text": "text"}}]]
        client.hybrid_search.return_value = [[{"distance": 0.03, "entity": {"my_text": "text"}}]]
        return client

    @staticmethod
    def _bm25(*, text_field: str, output_field: str) -> dict[str, Any]:
        return {"type": FunctionType.BM25, "input_field_names": [text_field], "output_field_names": [output_field]}

    def test_only_existing_fields_are_requested(self, client: MagicMock) -> None:
        assert _search(MilvusVectorQueryAdapter(), _TARGET) == [
            Hit(document_id=None, document_name="a.pdf", text="text", score=0.25)
        ]
        assert client.search.call_args.kwargs["output_fields"] == ["my_name", "my_text"]

    def test_document_id_cannot_leave_the_filter(self, client: MagicMock) -> None:
        _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET, document_ids=["a", 'b"] or my_id != "'])

        expected = r"""my_id in ["a", "b\"] or my_id != \""]"""
        assert [request.expr for request in client.hybrid_search.call_args.kwargs["reqs"]] == [expected, expected]

    def test_l2_distance_becomes_a_score(self, client: MagicMock) -> None:
        client.describe_index.return_value = {"metric_type": "L2"}

        [hit] = _search(MilvusVectorQueryAdapter(), _TARGET)

        assert hit.score == 0.8

    def test_no_hits_need_no_metric(self, client: MagicMock) -> None:
        client.search.return_value = [[]]

        assert _search(MilvusVectorQueryAdapter(), _TARGET) == []
        client.list_indexes.assert_not_called()

    def test_first_of_several_indexes_gives_the_metric(self, client: MagicMock) -> None:
        client.list_indexes.return_value = ["first", "second"]

        [hit] = _search(MilvusVectorQueryAdapter(), _TARGET)

        assert hit.score == 0.25
        assert client.describe_index.call_args.args == ("Docs", "first")

    def test_missing_index_means_cosine(self, client: MagicMock) -> None:
        client.list_indexes.return_value = []

        [hit] = _search(MilvusVectorQueryAdapter(), _TARGET)

        assert hit.score == 0.25
        client.describe_index.assert_not_called()

    def test_all_calls_share_one_timeout(self, client: MagicMock, monkeypatch: pytest.MonkeyPatch) -> None:
        """The clock moves 0.2 seconds each time it is read, and the search may take 1.5."""
        ticks = itertools.count()
        monkeypatch.setattr(milvus_query_adapter.time, "monotonic", lambda: next(ticks) * 0.2)

        _search(MilvusVectorQueryAdapter(), _TARGET)

        calls = [
            client.load_collection,
            client.describe_collection,
            client.search,
            client.list_indexes,
            client.describe_index,
        ]
        assert [round(call.call_args.kwargs["timeout"], 1) for call in calls] == [1.1, 0.9, 0.7, 0.5, 0.3]

    def test_connecting_uses_its_timeout_twice(self, client: MagicMock, connection_class: dict[str, MagicMock]) -> None:
        MilvusVectorQueryAdapter().search(
            target=_TARGET, query_vector=[0.1], query_text="q", limit=5, timeout_seconds=20
        )

        assert connection_class["milvus"].call_args.kwargs["timeout"] == 10

    def test_fallback_does_not_start_when_the_time_is_up(
        self, client: MagicMock, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        now = [0.0]
        monkeypatch.setattr(milvus_query_adapter.time, "monotonic", lambda: now[0])

        def _time_out(*_: Any, **__: Any) -> None:
            now[0] = 2.0
            raise MilvusException(message="deadline exceeded")

        client.hybrid_search.side_effect = _time_out

        with pytest.raises(TimeoutError):
            _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET)

        client.search.assert_not_called()

    def test_hybrid_search_uses_both_fields(self, client: MagicMock) -> None:
        [hit] = _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET)

        requests = client.hybrid_search.call_args.kwargs["reqs"]
        assert [(request.anns_field, request.data) for request in requests] == [
            ("my_vector", [[0.1, 0.2]]),
            ("my_sparse", ["question"]),
        ]
        assert hit.score == 0.03
        client.search.assert_not_called()

    @pytest.mark.parametrize("planned", ["not_in_the_collection", "my_name", "title_words"])
    def test_hybrid_search_uses_the_keyword_field_of_the_text(self, client: MagicMock, planned: str) -> None:
        _search(MilvusVectorQueryAdapter(), replace(_TARGET, sparse_field=planned))

        requests = client.hybrid_search.call_args.kwargs["reqs"]
        assert [request.anns_field for request in requests] == ["my_vector", "my_sparse"]

    def test_collection_without_keyword_field_is_searched_by_vector(self, client: MagicMock) -> None:
        client.describe_collection.return_value["functions"] = []

        [hit] = _search(MilvusVectorQueryAdapter(), _HYBRID_TARGET)

        assert hit.score == 0.25
        client.hybrid_search.assert_not_called()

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
        properties = {"my_name": "a.pdf", "my_text": "text"}
        row = SimpleNamespace(properties=properties, metadata=SimpleNamespace(distance=0.25, score=0.7))
        query.near_vector.return_value.objects = [row]
        query.hybrid.return_value.objects = [row]
        return query

    def test_dense_search_uses_the_named_vector(self, query: MagicMock) -> None:
        assert _search(WeaviateVectorQueryAdapter(), _TARGET) == [
            Hit(document_id=None, document_name="a.pdf", text="text", score=0.75)
        ]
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

    def test_settings_from_the_environment_are_converted(
        self, query: MagicMock, connection_class: dict[str, MagicMock]
    ) -> None:
        settings = {"host": "h", "port": "8081", "secure": "false", "grpc_secure": "true", "skip_init_checks": "false"}

        _search(WeaviateVectorQueryAdapter(), replace(_TARGET, connection=settings))

        sent = connection_class["weaviate"].call_args.kwargs
        assert (sent["port"], sent["secure"], sent["grpc_secure"], sent["skip_init_checks"]) == (
            8081,
            False,
            True,
            False,
        )

    def test_secret_that_looks_like_a_variable_is_passed_on(
        self, query: MagicMock, connection_class: dict[str, MagicMock]
    ) -> None:
        settings = {"secure": True, "auth_type": "api_key", "api_key": "$ecret"}  # pragma: allowlist secret

        _search(WeaviateVectorQueryAdapter(), replace(_TARGET, connection=settings))

        sent = connection_class["weaviate"].call_args.kwargs
        assert sent["api_key"] == "$ecret"  # pragma: allowlist secret
        assert (sent["auth_type"], sent["resolve_env_vars"]) == ("api_key", False)
        assert (sent["skip_init_checks"], sent["timeout_init"], sent["timeout_query"]) == (True, 2, 2)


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


def test_unverified_opensearch_host_is_not_printed(
    monkeypatch: pytest.MonkeyPatch, recwarn: pytest.WarningsRecorder
) -> None:
    monkeypatch.setattr(OpenSearch, "search", lambda *_, **__: {"hits": {"hits": []}})
    connection = {"host": "search.internal", "use_ssl": True, "verify_certs": False}

    _search(OpenSearchVectorQueryAdapter(), replace(_TARGET, connection=connection))

    assert "search.internal" not in str([warning.message for warning in recwarn])


def test_client_logs_come_back_after_a_search(caplog: pytest.LogCaptureFixture) -> None:
    with muted_client_logs():
        # Clients create loggers while they connect, so this one must not exist before.
        client_logger = logging.getLogger(f"opensearch.{uuid.uuid4().hex}")
        client_logger.warning("during")
    client_logger.warning("after")

    assert caplog.messages == ["after"]


def test_other_threads_keep_their_logs(caplog: pytest.LogCaptureFixture) -> None:
    with muted_client_logs(), ThreadPoolExecutor() as pool:
        pool.submit(logging.getLogger("opensearch").warning, "ingestion").result()

    assert caplog.messages == ["ingestion"]


@pytest.mark.parametrize(("handler_owner", "client"), [("", "opensearch"), ("urllib3", "urllib3")])
def test_handler_on_any_logger_is_muted(handler_owner: str, client: str) -> None:
    """The server gives some client loggers, such as ``urllib3``, a handler of their own."""
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    logging.getLogger(handler_owner).addHandler(handler)
    try:
        with muted_client_logs():
            logging.getLogger(client).warning("during")
        logging.getLogger(client).warning("after")
    finally:
        logging.getLogger(handler_owner).removeHandler(handler)

    assert output.getvalue() == "after\n"

    @pytest.mark.parametrize("target", [_TARGET, _HYBRID_TARGET], ids=["dense", "hybrid"])
    def test_search_inside_documents_filters_by_their_ids(self, query: MagicMock, target: VectorStoreTarget) -> None:
        query.near_vector.return_value.objects = query.hybrid.return_value.objects = []

        _search(WeaviateVectorQueryAdapter(), target, document_ids=["a-1"])

        [sent] = [call.kwargs["filters"] for call in (*query.near_vector.mock_calls, *query.hybrid.mock_calls)]
        assert (sent.target, sent.value) == ("my_id", ["a-1"])
