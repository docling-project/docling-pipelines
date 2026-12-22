# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches OpenSearch indexes."""

import math
from collections.abc import Sequence
from typing import Any, ClassVar

from docpipe.api.services.acl_query_builder import ACLQueryBuilder
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.client import OpenSearchClient
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort

_CONNECTION_FIELDS = {
    "host",
    "port",
    "username",
    "password",
    "use_ssl",
    "verify_certs",
    "aws_auth",
    "aws_region",
    "jwt_token",
}

# BM25 scores are unbounded and k-NN scores are not, so both are scaled to 0-1 before they are averaged.
_HYBRID_PIPELINE = {
    "phase_results_processors": [
        {
            "normalization-processor": {
                "normalization": {"technique": "min_max"},
                "combination": {"technique": "arithmetic_mean"},
            }
        }
    ]
}


class OpenSearchVectorQueryAdapter(VectorStoreQueryPort):
    """k-NN search, combined with BM25 on the text field when the store has a sparse field.

    The connection uses the same keys as the ``provider_config`` of the ``vectordb`` operator.
    """

    provider: ClassVar[str] = "opensearch"
    supports_acl_filter: ClassVar[bool] = True

    def search(
        self,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
    ) -> list[Hit]:
        """Return the best hits that ``target.acl_user`` may read, or that anyone may when it is not set."""
        body = self._search_body(target=target, query_vector=query_vector, query_text=query_text, limit=limit)
        config = OpenSearchConfig(**target.connection, index_name=target.path)
        client = OpenSearchClient(**config.model_dump(include=_CONNECTION_FIELDS), timeout=math.ceil(timeout_seconds))
        with muted_client_logs():
            try:
                response = client.connect().search(index=target.path, body=body)
            finally:
                client.close()
        return [self._to_hit(row=row, target=target) for row in response["hits"]["hits"]]

    @staticmethod
    def _search_body(
        *, target: VectorStoreTarget, query_vector: Sequence[float], query_text: str, limit: int
    ) -> dict[str, Any]:
        """Build a k-NN query, or a hybrid one when the store has a sparse field."""
        knn: dict[str, Any] = {"vector": list(query_vector), "k": limit}
        text_match: dict[str, Any] = {"must": {"match": {target.text_field: query_text}}}
        if target.acl_user is not None and target.allowed_users_field is not None:
            acl_filter = ACLQueryBuilder.build_acl_filter(
                username=target.acl_user, field_name=target.allowed_users_field
            )
            # Inside the k-NN clause, so that k counts only the chunks this user may read.
            knn["filter"] = acl_filter
            text_match["filter"] = acl_filter

        body: dict[str, Any] = {"size": limit, "_source": [target.document_id_field, target.text_field]}
        dense_query = {"knn": {target.vector_field: knn}}
        if target.sparse_field is None:
            return body | {"query": dense_query}
        return body | {
            "query": {"hybrid": {"queries": [dense_query, {"bool": text_match}]}},
            "search_pipeline": _HYBRID_PIPELINE,
        }

    @staticmethod
    def _to_hit(*, row: dict[str, Any], target: VectorStoreTarget) -> Hit:
        """Read a result row; an index without a text field gives a hit without text."""
        source = row["_source"]
        return Hit(
            document_id=source.get(target.document_id_field), text=source.get(target.text_field), score=row["_score"]
        )
