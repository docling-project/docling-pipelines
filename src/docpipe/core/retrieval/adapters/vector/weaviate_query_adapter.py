# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches Weaviate collections."""

import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from weaviate.classes.query import MetadataQuery

from docpipe.core.operators.vectordb.adapters.outbound.weaviate.client import WeaviateClient
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.models.targets import VectorStoreTarget
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort

_CONNECTION_FIELDS = (
    "connection_type",
    "host",
    "port",
    "secure",
    "grpc_host",
    "grpc_port",
    "grpc_secure",
    "cluster_url",
    "auth_type",
    "api_key",
    "bearer_token",
    "username",
    "password",
    "skip_init_checks",
    "trust_env",
)


class WeaviateVectorQueryAdapter(VectorStoreQueryPort):
    """Search on the named vector, combined with BM25 on the text when the store has a sparse field.

    The connection uses the same keys as the ``provider_config`` of the ``vectordb`` operator.
    """

    provider: ClassVar[str] = "weaviate"

    def search(
        self,
        *,
        target: VectorStoreTarget,
        query_vector: Sequence[float],
        query_text: str,
        limit: int,
        timeout_seconds: float,
    ) -> list[Hit]:
        """Return the best hits. All properties are fetched, because Weaviate rejects one it does not have."""
        connection = self._connection(settings=target.connection, timeout_seconds=timeout_seconds)
        with muted_client_logs():
            try:
                query = connection.connect().collections.get(target.path).query
                if target.sparse_field is None:
                    found = query.near_vector(
                        near_vector=list(query_vector),
                        target_vector=target.vector_field,
                        limit=limit,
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
                        return_metadata=MetadataQuery(score=True),
                    )
            finally:
                connection.close()
        return [self._to_hit(row=row, target=target) for row in found.objects]

    @staticmethod
    def _connection(*, settings: Mapping[str, Any], timeout_seconds: float) -> WeaviateClient:
        """Build a client whose timeouts follow the search."""
        fields = {name: settings[name] for name in _CONNECTION_FIELDS if name in settings}
        for port in ("port", "grpc_port"):
            # A port read from an environment variable is a string.
            if port in fields:
                fields[port] = int(fields[port])
        # The startup checks include a request to pypi.org, which would run on every search.
        fields.setdefault("skip_init_checks", True)
        timeout = math.ceil(timeout_seconds)
        # The retrieval config has already read the environment, and only ${NAME} counts as a reference there.
        return WeaviateClient(**fields, timeout_init=timeout, timeout_query=timeout, resolve_env_vars=False)

    @staticmethod
    def _to_hit(*, row: Any, target: VectorStoreTarget) -> Hit:
        """Read a result row, with a score where higher is better."""
        # A dense search returns a distance, so smaller is closer; for cosine, 1 - distance is the similarity.
        score = row.metadata.score if target.sparse_field else 1 - row.metadata.distance
        return Hit(
            document_id=row.properties.get(target.document_id_field),
            text=row.properties.get(target.text_field),
            score=score,
        )
