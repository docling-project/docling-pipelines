# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chroma collection lifecycle: lookup, creation and validation."""

from typing import Any

from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import is_not_found, to_docpipe_exception
from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaLease
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import CONNECTION_CLOUD, ChromaConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

# What Chroma stores for a collection that was created without an embedding function
_NO_FUNCTION_TYPES = ("legacy", "unknown")


def _model_field(*, collection: Any, name: str) -> Any:
    """Return a field that the SDK only offers on the private ``_model`` of a collection.

    Raises:
        DocpipeException: The SDK has no such field. Reading it as unset would silently turn off the checks on it.
    """
    try:
        return getattr(collection._model, name)
    except AttributeError:
        raise DocpipeException(
            message=f"The installed Chroma client is not supported: a collection has no '_model.{name}'",
            status_code=400,
            error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
        ) from None


def collection_metric(collection: Any) -> str | None:
    """Return the distance metric of a collection, or None when the server does not report one.

    A Chroma server reports it under ``hnsw`` and Chroma Cloud under ``spann``. Read from the raw settings:
    ``collection.configuration`` and ``collection.schema`` would build a stored embedding function.
    """
    configuration = collection.configuration_json or {}
    for index_type in ("hnsw", "spann"):
        space = (configuration.get(index_type) or {}).get("space")
        if space:
            return str(space)
    return None


def collection_dimension(collection: Any) -> int | None:
    """Return the vector dimension of a collection, or None while it has never held a record."""
    dimension = _model_field(collection=collection, name="dimension")
    return int(dimension) if dimension else None


def stored_embedding_function(collection: Any) -> str | None:
    """Return the name of the embedding function stored with a collection, or None when there is none.

    Searches the raw settings and the raw schema, so that nothing is built.
    """
    pending = [collection.configuration_json, _model_field(collection=collection, name="serialized_schema")]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key != "embedding_function":
                    pending.append(value)
                    continue
                if not value:
                    continue
                settings = value if isinstance(value, dict) else {}
                kind = settings.get("type")
                if kind not in _NO_FUNCTION_TYPES:
                    return str(settings.get("name") or kind or "unrecognized")
    return None


class ChromaIndexManager:
    """Finds, creates and validates the configured collection."""

    def __init__(self, *, lease: ChromaLease, config: ChromaConfig) -> None:
        self._lease = lease
        self._config = config
        self._collection: Any = None

    @staticmethod
    def _unusable(message: str) -> DocpipeException:
        """Build a configuration error."""
        return DocpipeException(message=message, status_code=400, error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID)

    def get_collection(self) -> Any | None:
        """Return the collection, or None when it does not exist. The handle is reused once found.

        Raises:
            DocpipeException: The request failed, or the collection stores an embedding function.
        """
        if self._collection is None:
            try:
                # Without embedding_function=None the SDK attaches its own default embedding function.
                collection = self._lease.run(
                    lambda: self._lease.client.get_collection(
                        name=self._config.collection_name, embedding_function=None
                    )
                )
            except Exception as exc:
                if is_not_found(exc):
                    return None
                raise to_docpipe_exception(
                    exc=exc,
                    operation=f"Failed to open Chroma collection '{self._config.collection_name}'",
                    secrets=self._lease.secrets,
                ) from None
            self._collection = self._checked(collection)
        return self._collection

    def create_collection(self, *, dimension: int | None) -> None:
        """Create the collection, or adopt the one that a concurrent micro-batch just created."""
        index_settings: dict[str, Any] = {"space": self._config.distance_metric}
        if self._config.connection_type == CONNECTION_CLOUD:
            configuration = {"spann": index_settings}
        else:
            configuration = {"hnsw": {**index_settings, **self._config.index_parameters}}
        try:
            collection = self._lease.run(
                lambda: self._lease.client.get_or_create_collection(
                    name=self._config.collection_name, configuration=configuration, embedding_function=None
                )
            )
        except Exception as exc:
            raise to_docpipe_exception(
                exc=exc,
                operation=f"Failed to create Chroma collection '{self._config.collection_name}'",
                secrets=self._lease.secrets,
            ) from None
        self._collection = self._checked(collection)
        # The server ignores the configuration when the collection already exists, so check what came back.
        self.validate_collection(dimension=dimension)
        logger.info("Chroma collection '%s' is ready", self._config.collection_name)

    def validate_collection(self, *, dimension: int | None) -> None:
        """Raise when the collection's metric or dimension does not fit this run."""
        collection = self.get_collection()
        name = self._config.collection_name
        if collection is None:
            raise self._unusable(f"Chroma collection '{name}' does not exist")

        metric = collection_metric(collection)
        if metric is None:
            raise self._unusable(
                f"Chroma did not report the distance metric of collection '{name}', so it cannot be compared with "
                f"'{self._config.distance_metric}'"
            )
        if metric != self._config.distance_metric:
            raise self._unusable(
                f"Chroma collection '{name}' uses distance metric '{metric}', but the flow sets "
                f"'{self._config.distance_metric}'. The metric cannot be changed after creation"
            )

        existing = collection_dimension(collection)
        if existing is not None and dimension is not None and existing != dimension:
            raise self._unusable(
                f"Chroma collection '{name}' holds vectors of dimension {existing}, but this run produces {dimension}"
            )

    def _checked(self, collection: Any) -> Any:
        """Return collection, or raise when it stores an embedding function.

        docpipe supplies every vector, so stored function settings are never needed and never trusted.
        """
        function = stored_embedding_function(collection)
        if function is not None:
            raise self._unusable(
                f"Chroma collection '{self._config.collection_name}' stores the embedding function "
                f"'{function[:100]}'. docpipe writes its own vectors: use a collection without an embedding function"
            )
        return collection
