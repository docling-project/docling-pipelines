# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches Milvus collections."""

import json
import math
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, ClassVar

from pymilvus import AnnSearchRequest, FunctionType, MilvusException, RRFRanker
from pymilvus import MilvusClient as PyMilvusClient

from docpipe.core.operators.vectordb.adapters.outbound.milvus.client import MilvusClient
from docpipe.core.operators.vectordb.adapters.outbound.milvus.config import MilvusConfig
from docpipe.core.operators.vectordb.adapters.outbound.milvus.constants import MilvusMetricTypes
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.adapters.vector.connection_settings import ANY_PATH, pick_settings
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

    def check_connection(self, *, connection: Mapping[str, Any]) -> None:
        """Check the settings without connecting."""
        self._config(connection=connection, path=ANY_PATH)

    def search(
        self,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
        document_ids: Sequence[str] = (),
    ) -> list[Hit]:
        """Return the best hits; a failed hybrid search is repeated as a dense one in the time that is left."""
        if target.acl_user is not None:
            raise ValueError("Milvus search cannot filter by user")

        deadline = time.monotonic() + timeout_seconds
        document_filter = self._document_filter(target=target, document_ids=document_ids)
        if target.sparse_field is not None:
            try:
                return self._hybrid_search(
                    target=target,
                    query_vector=query_vector,
                    query_text=query_text,
                    limit=limit,
                    document_filter=document_filter,
                    deadline=deadline,
                )
            except MilvusException as error:
                # The error text can hold the server address.
                logger.warning("Milvus hybrid search failed with %s, using dense search", type(error).__name__)
        return self._dense_search(
            target=target,
            query_vector=query_vector,
            limit=limit,
            document_filter=document_filter,
            deadline=deadline,
        )

    @classmethod
    def _hybrid_search(
        cls,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        document_filter: str,
        deadline: float,
    ) -> list[Hit]:
        """Search by vector and by words, and merge the two rankings."""
        dense = AnnSearchRequest(
            data=[list(query_vector)],
            anns_field=target.vector_field,
            param={},
            limit=limit,
            filter=document_filter,
        )
        with cls._loaded_collection(target=target, deadline=deadline) as client:
            description = cls._describe(client=client, target=target, deadline=deadline)
            keywords = AnnSearchRequest(
                data=[query_text],
                anns_field=cls._keyword_field(description=description, target=target),
                param={},
                limit=limit,
                filter=document_filter,
            )
            [rows] = client.hybrid_search(
                target.path,
                reqs=[dense, keywords],
                ranker=RRFRanker(),
                limit=limit,
                output_fields=cls._output_fields(description=description, target=target),
                timeout=cls._remaining(deadline=deadline),
            )
        return [cls._to_hit(row=row, target=target, score=row["distance"]) for row in rows]

    @staticmethod
    def _config(*, connection: Mapping[str, Any], path: str) -> MilvusConfig:
        """Read the connection settings with the schema of the ``vectordb`` operator."""
        return MilvusConfig(**pick_settings(connection=connection, names=_CONNECTION_FIELDS), collection_name=path)

    @classmethod
    def _dense_search(
        cls,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        limit: int,
        document_filter: str,
        deadline: float,
    ) -> list[Hit]:
        """Search by vector only."""
        with cls._loaded_collection(target=target, deadline=deadline) as client:
            description = cls._describe(client=client, target=target, deadline=deadline)
            [rows] = client.search(
                target.path,
                data=[list(query_vector)],
                anns_field=target.vector_field,
                limit=limit,
                filter=document_filter,
                output_fields=cls._output_fields(description=description, target=target),
                timeout=cls._remaining(deadline=deadline),
            )
            if not rows:
                return []
            indexes = client.list_indexes(
                target.path, field_name=target.vector_field, timeout=cls._remaining(deadline=deadline)
            )
            # Without an index, Milvus Lite compares by cosine.
            metric = MilvusMetricTypes.COSINE
            if indexes:
                index = client.describe_index(target.path, indexes[0], timeout=cls._remaining(deadline=deadline))
                metric = index["metric_type"]

        hits = []
        for row in rows:
            # L2 is a distance, so smaller is closer. Every other dense metric is a similarity.
            score = 1 / (1 + row["distance"]) if metric == MilvusMetricTypes.L2 else row["distance"]
            hits.append(cls._to_hit(row=row, target=target, score=score))
        return hits

    @staticmethod
    def _document_filter(*, target: VectorStoreTarget, document_ids: Sequence[str]) -> str:
        """Build the expression that keeps only these documents, or an empty one for all of them."""
        if not document_ids:
            return ""
        # A JSON list is a valid Milvus list, and its quoting keeps an ID from ending the expression. Milvus Lite does
        # not support filter parameters.
        return f"{target.document_id_field} in {json.dumps(list(document_ids), ensure_ascii=False)}"

    @classmethod
    @contextmanager
    def _loaded_collection(cls, *, target: VectorStoreTarget, deadline: float) -> Iterator[PyMilvusClient]:
        """Connect and load the collection, which a restarted server or a new process has not done yet."""
        config = cls._config(connection=target.connection, path=target.path)
        # Connecting uses this timeout twice: to open the connection and to test it.
        timeout = math.ceil(cls._remaining(deadline=deadline) / 2)
        connection = MilvusClient(**config.model_dump(include=_CONNECTION_FIELDS), timeout=timeout)
        with muted_client_logs():
            try:
                client = connection.connect()
                client.load_collection(target.path, timeout=cls._remaining(deadline=deadline))
                yield client
            finally:
                connection.close()

    @classmethod
    def _describe(cls, *, client: PyMilvusClient, target: VectorStoreTarget, deadline: float) -> dict[str, Any]:
        """Return the fields and functions of the collection."""
        return client.describe_collection(  # type: ignore[return-value]
            target.path, timeout=cls._remaining(deadline=deadline)
        )

    @staticmethod
    def _keyword_field(*, description: Mapping[str, Any], target: VectorStoreTarget) -> str:
        """Return the field that BM25 fills from the text.

        The planned name can be wrong: the vectordb operator names an unmapped field ``sparse_embeddings`` or
        ``sparse_vector``, depending on whether the flow maps any other field, and the data card does not say which.
        """
        for function in description.get("functions", []):
            if function["type"] == FunctionType.BM25 and target.text_field in function["input_field_names"]:
                return str(function["output_field_names"][0])
        raise MilvusException(message="The collection has no keyword field for its text")

    @staticmethod
    def _output_fields(*, description: Mapping[str, Any], target: VectorStoreTarget) -> list[str]:
        """Return the wanted fields the collection has; Milvus rejects a search that asks for any other."""
        existing = {field["name"] for field in description["fields"]}
        wanted = (target.document_id_field, target.document_name_field, target.text_field)
        return [name for name in wanted if name in existing]

    @staticmethod
    def _remaining(*, deadline: float) -> float:
        """Return the seconds left for the next call, so that all calls together stay within the search timeout."""
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Milvus search ran out of time")
        return remaining

    @staticmethod
    def _to_hit(*, row: dict[str, Any], target: VectorStoreTarget, score: float) -> Hit:
        """Read a result row; a field the collection does not have is None."""
        fields = row["entity"]
        return Hit(
            document_id=fields.get(target.document_id_field),
            document_name=fields.get(target.document_name_field),
            text=fields.get(target.text_field),
            score=score,
        )
