# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Round trip: the ``vectordb`` operator writes chunks and the retrieval adapters find them.

Milvus Lite runs in this process. The other stores need a server without authentication:

- ``DOCPIPE_TEST_OPENSEARCH_HOST`` and ``DOCPIPE_TEST_OPENSEARCH_PORT``
- ``DOCPIPE_TEST_WEAVIATE_HOST``, ``DOCPIPE_TEST_WEAVIATE_PORT`` and ``DOCPIPE_TEST_WEAVIATE_GRPC_PORT``

A store without its variables is skipped.
"""

import os
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from docpipe.api.auth.dependencies import LOCAL_PRINCIPAL_USERNAME
from docpipe.core.operators.vectordb import VectorDBOperator
from docpipe.core.retrieval.adapters.vector.milvus_query_adapter import MilvusVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.opensearch_query_adapter import OpenSearchVectorQueryAdapter
from docpipe.core.retrieval.adapters.vector.weaviate_query_adapter import WeaviateVectorQueryAdapter
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort

_ADAPTERS: dict[str, VectorStoreQueryPort] = {
    adapter.provider: adapter
    for adapter in (OpenSearchVectorQueryAdapter(), MilvusVectorQueryAdapter(), WeaviateVectorQueryAdapter())
}

_CHUNKS = pa.table(
    {
        "doc_id_hash": ["hash-1", "hash-2", "hash-3"],
        "id": ["invoice", "holiday", "map"],
        "content": ["invoice number 4711", "holiday policy", "office map"],
        "embeddings": [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]],
        "allowed_users": [["bob@example.com"], ["Alice", "bob@example.com"], ["Alice"]],
    }
)
_NEAR_INVOICE = [0.9, 0.4, 0.1, 0.0]


def _connection(*, provider: str, tmp_path: Path) -> dict[str, Any]:
    if provider == "milvus":
        return {"auth_type": "lite", "uri": str(tmp_path / "milvus.db")}

    prefix = f"DOCPIPE_TEST_{provider.upper()}"
    if f"{prefix}_HOST" not in os.environ:
        pytest.skip(f"{prefix}_HOST is not set")
    connection: dict[str, Any] = {"host": os.environ[f"{prefix}_HOST"], "port": int(os.environ[f"{prefix}_PORT"])}
    if provider == "weaviate":
        return connection | {"grpc_port": int(os.environ[f"{prefix}_GRPC_PORT"])}
    return connection | {"use_ssl": False}


def _write_chunks(
    *,
    provider: str,
    connection: dict[str, Any],
    sparse: bool = False,
    mapped: bool = True,
    settings: dict[str, Any] | None = None,
) -> VectorStoreTarget:
    """Index the chunks with the operator and return the target that describes the store.

    A flow without feature mappings leaves the names to the operator, like most flows do.
    """
    path = f"Retrieval{uuid.uuid4().hex[:12]}"
    resource_key = "collection_name"
    if provider == "opensearch":
        path, resource_key = path.lower(), "index_name"

    mappings = {"doc_id_hash": "pk", "id": "document_id", "content": "text", "embeddings": "vector_embeddings"}
    features: dict[str, dict[str, Any]] = {
        "doc_id_hash": {"type": "string", "mandatory_for_vector_db": True, "is_primary": True},
        "id": {"type": "string"},
        "content": {"type": "string"},
        "embeddings": {"type": "vector", "mandatory_for_vector_db": True},
    }
    if provider == "opensearch":
        mappings["allowed_users"] = "readers"
        # The type the ACL operator declares.
        features["allowed_users"] = {"type": "string"}
    if not mapped:
        mappings = {}
        features["sparse_embeddings"] = {"type": "vector_sparse"}
    operator = VectorDBOperator(
        {
            "provider": provider,
            "doc_id_column": "doc_id_hash",
            "add_sparse_vector": sparse,
            "available_features": {name: {"available_for_vector_db": True, **f} for name, f in features.items()},
            "feature_mappings": [{"feature_name": k, "mapped_column_name": v} for k, v in mappings.items()],
            "provider_config": {resource_key: path, **connection, **(settings or {})},
        }
    )
    _, metadata = operator.transform(_CHUNKS)
    assert metadata["processed_docs"] == 3, metadata

    return VectorStoreTarget(
        document_set_id="set",
        provider=provider,
        path=path,
        connection=connection,
        embedding=EmbeddingModel(provider="litellm", model_id="m"),
        document_id_field="document_id",
        document_name_field="document_name",
        text_field="text",
        vector_field="vector_embeddings",
        sparse_field="sparse_embeddings" if sparse else None,
    )


def _search(
    *, target: VectorStoreTarget, query_text: str = "bill", limit: int = 3, document_ids: Sequence[str] = ()
) -> list[Hit]:
    return _ADAPTERS[target.provider].search(
        target=target,
        query_vector=_NEAR_INVOICE,
        query_text=query_text,
        limit=limit,
        timeout_seconds=20,
        document_ids=document_ids,
    )


@pytest.fixture
def write_chunks(tmp_path: Path) -> Callable[..., VectorStoreTarget]:
    def _write(*, provider: str, **options: Any) -> VectorStoreTarget:
        return _write_chunks(provider=provider, connection=_connection(provider=provider, tmp_path=tmp_path), **options)

    return _write


@pytest.mark.parametrize(
    ("provider", "settings"),
    [
        ("opensearch", {"space_type": "l2"}),
        ("milvus", {"index_type": "FLAT", "metric_type": "L2"}),
        ("milvus", {"index_type": "FLAT", "metric_type": "COSINE"}),
        ("milvus", {"index_type": "FLAT", "metric_type": "IP"}),
        ("weaviate", {"distance_metric": "cosine"}),
        ("weaviate", {"distance_metric": "l2-squared"}),
        ("weaviate", {"distance_metric": "dot"}),
        ("weaviate", {"distance_metric": "manhattan"}),
    ],
)
def test_dense_search_returns_the_closest_first(
    write_chunks: Callable[..., VectorStoreTarget], provider: str, settings: dict[str, Any]
) -> None:
    hits = _search(target=write_chunks(provider=provider, settings=settings))

    assert [(hit.document_id, hit.text) for hit in hits] == [
        ("invoice", "invoice number 4711"),
        ("holiday", "holiday policy"),
        ("map", "office map"),
    ]
    assert hits[0].score > hits[1].score > hits[2].score


@pytest.mark.parametrize("mapped", [True, False], ids=["mapped", "unmapped"])
@pytest.mark.parametrize("provider", ["opensearch", "milvus", "weaviate"])
def test_hybrid_search_also_finds_the_matching_words(
    write_chunks: Callable[..., VectorStoreTarget], provider: str, mapped: bool
) -> None:
    """By vector alone ``map`` comes last, so the text match has to lift it over ``holiday``."""
    hits = _search(target=write_chunks(provider=provider, sparse=True, mapped=mapped), query_text="office map", limit=3)

    ranking = [hit.document_id for hit in hits]
    assert ranking.index("map") < ranking.index("holiday")
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)


@pytest.mark.parametrize("sparse", [False, True], ids=["dense", "hybrid"])
@pytest.mark.parametrize("provider", ["opensearch", "milvus", "weaviate"])
def test_search_inside_given_documents(
    write_chunks: Callable[..., VectorStoreTarget], provider: str, sparse: bool
) -> None:
    target = write_chunks(provider=provider, sparse=sparse)

    hits = _search(target=target, query_text="invoice", limit=1, document_ids=["map", 'no "such" id'])

    assert [hit.document_id for hit in hits] == ["map"]


@pytest.mark.parametrize("sparse", [False, True], ids=["dense", "hybrid"])
def test_opensearch_returns_only_what_the_user_may_read(
    write_chunks: Callable[..., VectorStoreTarget], sparse: bool
) -> None:
    target = write_chunks(provider="opensearch", sparse=sparse)

    def readable_by(user: str, *, limit: int = 3) -> set[str | None]:
        protected = replace(target, acl_user=user, allowed_users_field="readers")
        return {hit.document_id for hit in _search(target=protected, query_text="invoice office", limit=limit)}

    assert readable_by("Alice") == {"holiday", "map"}
    assert readable_by("Alice", limit=1) <= {"holiday", "map"}
    assert readable_by("bob@example.com") == {"invoice", "holiday"}
    # Only a whole name counts: not a part of one, and not another case.
    assert readable_by("bob") == set()
    assert readable_by("alice") == set()
    assert readable_by(LOCAL_PRINCIPAL_USERNAME) == set()


def test_milvus_uses_dense_search_when_the_hybrid_one_fails(write_chunks: Callable[..., VectorStoreTarget]) -> None:
    dense_only = write_chunks(provider="milvus", settings={"index_type": "FLAT"})

    hits = _search(target=replace(dense_only, sparse_field="sparse_vector"))

    assert [hit.document_id for hit in hits] == ["invoice", "holiday", "map"]
