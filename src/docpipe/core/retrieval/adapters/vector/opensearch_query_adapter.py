# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches OpenSearch indexes."""

import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from opensearchpy import OpenSearch

from docpipe.api.services.acl_query_builder import ACLQueryBuilder
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.client import OpenSearchClient
from docpipe.core.operators.vectordb.adapters.outbound.opensearch.config import OpenSearchConfig
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.adapters.vector.connection_settings import ANY_PATH, pick_settings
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
        """Return the best hits that ``target.acl_user`` may read, or that anyone may when it is not set."""
        config = self._config(connection=target.connection, path=target.path)
        connection = OpenSearchClient(
            **config.model_dump(include=_CONNECTION_FIELDS),
            timeout=math.ceil(timeout_seconds),
            # The warning names the host, and as a Python warning it does not pass the muted log handlers.
            ssl_show_warn=False,
        )
        with muted_client_logs():
            try:
                client = connection.connect()
                body = self._search_body(
                    target=target,
                    query_vector=query_vector,
                    query_text=query_text,
                    limit=limit,
                    filters=self._filters(client=client, target=target, document_ids=document_ids),
                )
                # By default OpenSearch leaves out the hits of a failed shard and still reports success.
                response = client.search(index=target.path, body=body, allow_partial_search_results=False)
            finally:
                connection.close()
        return [self._to_hit(row=row, target=target) for row in response["hits"]["hits"]]

    @staticmethod
    def _config(*, connection: Mapping[str, Any], path: str) -> OpenSearchConfig:
        """Read the connection settings with the schema of the ``vectordb`` operator."""
        return OpenSearchConfig(**pick_settings(connection=connection, names=_CONNECTION_FIELDS), index_name=path)

    @classmethod
    def _filters(
        cls, *, client: OpenSearch, target: VectorStoreTarget, document_ids: Sequence[str]
    ) -> list[dict[str, Any]]:
        """Build the filters that every hit must pass: what ``target.acl_user`` may read, and the wanted documents."""
        filters: list[dict[str, Any]] = []
        if target.acl_user is not None and target.allowed_users_field is not None:
            field_name = cls._exact_field(client=client, index=target.path, field_name=target.allowed_users_field)
            filters.append(ACLQueryBuilder.build_acl_filter(username=target.acl_user, field_name=field_name))
        if document_ids:
            field_name = cls._exact_field(client=client, index=target.path, field_name=target.document_id_field)
            filters.append({"terms": {field_name: list(document_ids)}})
        return filters

    @staticmethod
    def _exact_field(*, client: OpenSearch, index: str, field_name: str) -> str:
        """Return the field that holds whole values: the field itself or its ``keyword`` part.

        The ``vectordb`` operator indexes a string as text, which is split into words, with a ``keyword`` part that
        keeps the whole value.
        """
        candidates = [field_name, f"{field_name}.keyword"]
        mappings = client.indices.get_field_mapping(fields=candidates, index=index).values()
        for candidate in candidates:
            # The path can be an alias of several indexes, and the field must be exact in all of them.
            definitions = [found["mappings"].get(candidate, {}).get("mapping", {}) for found in mappings]
            types = {settings["type"] for definition in definitions for settings in definition.values()}
            if all(definitions) and types == {"keyword"}:
                return candidate
        raise ValueError("The field has no keyword mapping, so it cannot be filtered exactly")

    @staticmethod
    def _search_body(
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        filters: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Build a k-NN query, or a hybrid one when the store has a sparse field."""
        knn: dict[str, Any] = {"vector": list(query_vector), "k": limit}
        text_match: dict[str, Any] = {"must": {"match": {target.text_field: query_text}}}
        if filters:
            # Inside the k-NN clause, so that k counts only the chunks that pass.
            knn["filter"] = {"bool": {"filter": filters}}
            text_match["filter"] = filters

        source_fields = [target.document_id_field, target.document_name_field, target.text_field]
        body: dict[str, Any] = {"size": limit, "_source": source_fields}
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
            document_id=source.get(target.document_id_field),
            document_name=source.get(target.document_name_field),
            text=source.get(target.text_field),
            score=row["_score"],
        )
