# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches Milvus collections."""

import math
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any, ClassVar

from pymilvus import AnnSearchRequest, MilvusException, RRFRanker
from pymilvus import MilvusClient as PyMilvusClient

from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import MilvusClient
from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig
from docpipe.core.operators.vectordb.adapters.outbound.milvus.constants import MilvusMetricTypes
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_CONNECTION_FIELDS = {"host", "port", "uri", "token", "username", "password", "database", "auth_type", "secure"}


class MilvusVectorQueryAdapter(VectorStoreQueryPort):
    """Dense search, combined with BM25 by reciprocal rank when the store has a sparse field.

    The connection uses the same keys as the ``provider_config`` of the ``vectordb`` operator.
    """

    provider: ClassVar[str] = "milvus"

    def search(
        self,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
    ) -> list[Hit]:
        """Return the best hits; a failed hybrid search is repeated as a dense one."""
        if target.sparse_field is not None:
            try:
                return self._hybrid_search(
                    target=target,
                    sparse_field=target.sparse_field,
                    query_vector=query_vector,
                    query_text=query_text,
                    limit=limit,
                    timeout_seconds=timeout_seconds,
                )
            except MilvusException as error:
                # The error text can hold the server address.
                logger.warning("Milvus hybrid search failed with %s, using dense search", type(error).__name__)
        return self._dense_search(
            target=target, query_vector=query_vector, limit=limit, timeout_seconds=timeout_seconds
        )

    @classmethod
    def _hybrid_search(
        cls,
        *,
        target: VectorStoreTarget,
        sparse_field: str,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
    ) -> list[Hit]:
        """Search by vector and by words, and merge the two rankings."""
        dense = AnnSearchRequest(data=[list(query_vector)], anns_field=target.vector_field, param={}, limit=limit)
        keywords = AnnSearchRequest(data=[query_text], anns_field=sparse_field, param={}, limit=limit)
        with cls._loaded_collection(target=target, timeout_seconds=timeout_seconds) as client:
            [rows] = client.hybrid_search(
                target.path,
                reqs=[dense, keywords],
                ranker=RRFRanker(),
                limit=limit,
                output_fields=cls._output_fields(client=client, target=target),
                timeout=timeout_seconds,
            )
        return [cls._to_hit(row=row, target=target, score=row["distance"]) for row in rows]

    @classmethod
    def _dense_search(
        cls, *, target: VectorStoreTarget, query_vector: Sequence[float], limit: int, timeout_seconds: float
    ) -> list[Hit]:
        """Search by vector only."""
        with cls._loaded_collection(target=target, timeout_seconds=timeout_seconds) as client:
            [rows] = client.search(
                target.path,
                data=[list(query_vector)],
                anns_field=target.vector_field,
                limit=limit,
                output_fields=cls._output_fields(client=client, target=target),
                timeout=timeout_seconds,
            )
            [index_name] = client.list_indexes(target.path, field_name=target.vector_field)
            metric = client.describe_index(target.path, index_name)["metric_type"]

        hits = []
        for row in rows:
            # L2 is a distance, so smaller is closer. Every other dense metric is a similarity.
            score = 1 / (1 + row["distance"]) if metric == MilvusMetricTypes.L2 else row["distance"]
            hits.append(cls._to_hit(row=row, target=target, score=score))
        return hits

    @staticmethod
    @contextmanager
    def _loaded_collection(*, target: VectorStoreTarget, timeout_seconds: float) -> Iterator[PyMilvusClient]:
        """Connect and load the collection, which a restarted server or a new process has not done yet."""
        config = MilvusConfig(**target.connection, collection_name=target.path)
        connection = MilvusClient(**config.model_dump(include=_CONNECTION_FIELDS), timeout=math.ceil(timeout_seconds))
        with muted_client_logs():
            try:
                client = connection.connect()
                client.load_collection(target.path, timeout=timeout_seconds)
                yield client
            finally:
                connection.close()

    @staticmethod
    def _output_fields(*, client: PyMilvusClient, target: VectorStoreTarget) -> list[str]:
        """Return the wanted fields the collection has; Milvus rejects a search that asks for any other."""
        description: dict[str, Any] = client.describe_collection(target.path)  # type: ignore[assignment]
        existing = {field["name"] for field in description["fields"]}
        return [name for name in (target.document_id_field, target.text_field) if name in existing]

    @staticmethod
    def _to_hit(*, row: dict[str, Any], target: VectorStoreTarget, score: float) -> Hit:
        """Read a result row; a field the collection does not have is None."""
        fields = row["entity"]
        return Hit(document_id=fields.get(target.document_id_field), text=fields.get(target.text_field), score=score)
