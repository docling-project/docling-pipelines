# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches Weaviate collections."""

import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from weaviate.classes.query import Filter, MetadataQuery

from docpipe.core.operators.vectordb.adapters.outbound.weaviate.client import WeaviateClient
from docpipe.core.operators.vectordb.adapters.outbound.weaviate.config import WeaviateConfig
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.adapters.vector.connection_settings import ANY_PATH, pick_settings
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort

_NETWORK_FIELDS = {
    "connection_type",
    "host",
    "port",
    "secure",
    "grpc_host",
    "grpc_port",
    "grpc_secure",
    "cluster_url",
    "skip_init_checks",
    "trust_env",
}
_CREDENTIAL_FIELDS = {"auth_type", "api_key", "bearer_token", "username", "password"}


class WeaviateVectorQueryAdapter(VectorStoreQueryPort):
    """Search on the named vector, combined with BM25 on the text when the store has a sparse field.

    The connection uses the same keys as the ``provider_config`` of the ``vectordb`` operator.
    """

    provider: ClassVar[str] = "weaviate"

    def check_connection(self, *, connection: Mapping[str, Any]) -> None:
        """Check the network settings without connecting."""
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
        """Return the best hits. All properties are fetched, because Weaviate rejects one it does not have."""
        if target.acl_user is not None:
            raise ValueError("Weaviate search cannot filter by user")

        only_documents = (
            Filter.by_property(target.document_id_field).contains_any(list(document_ids)) if document_ids else None
        )
        connection = self._connection(target=target, timeout_seconds=timeout_seconds)
        with muted_client_logs():
            try:
                query = connection.connect().collections.get(target.path).query
                if target.sparse_field is None:
                    found = query.near_vector(
                        near_vector=list(query_vector),
                        target_vector=target.vector_field,
                        limit=limit,
                        filters=only_documents,
                        return_metadata=MetadataQuery(distance=True),
                    )
                else:
                    found = query.hybrid(
                        query=query_text,
                        query_properties=[target.text_field],
                        vector=list(query_vector),
                        target_vector=target.vector_field,
                        # Vector and words count the same, as in the other adapters. The default favours the vector.
                        alpha=0.5,
                        limit=limit,
                        filters=only_documents,
                        return_metadata=MetadataQuery(score=True),
                    )
            finally:
                connection.close()
        return [self._to_hit(row=row, target=target) for row in found.objects]

    @staticmethod
    def _config(*, connection: Mapping[str, Any], path: str) -> WeaviateConfig:
        """Read the network settings with the schema of the ``vectordb`` operator."""
        network = pick_settings(connection=connection, names=_NETWORK_FIELDS)
        # The startup checks include a request to pypi.org, which would run on every search.
        network.setdefault("skip_init_checks", True)
        return WeaviateConfig(**network, collection_name=path)

    @classmethod
    def _connection(cls, *, target: VectorStoreTarget, timeout_seconds: float) -> WeaviateClient:
        """Build a client whose timeouts follow the search."""
        config = cls._config(connection=target.connection, path=target.path)
        # The retrieval config has already read the environment. WeaviateConfig and the client would do it again and
        # take a password that starts with $ for a variable name.
        credentials = pick_settings(connection=target.connection, names=_CREDENTIAL_FIELDS)
        timeout = math.ceil(timeout_seconds)
        return WeaviateClient(
            **config.model_dump(include=_NETWORK_FIELDS),
            **credentials,
            timeout_init=timeout,
            timeout_query=timeout,
            resolve_env_vars=False,
        )

    @staticmethod
    def _to_hit(*, row: Any, target: VectorStoreTarget) -> Hit:
        """Read a result row, with a score where higher is better."""
        # A dense search returns a distance, so smaller is closer; for cosine, 1 - distance is the similarity.
        score = row.metadata.score if target.sparse_field else 1 - row.metadata.distance
        return Hit(
            document_id=row.properties.get(target.document_id_field),
            document_name=row.properties.get(target.document_name_field),
            text=row.properties.get(target.text_field),
            score=score,
        )
