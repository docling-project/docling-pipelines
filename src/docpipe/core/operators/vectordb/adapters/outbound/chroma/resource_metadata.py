# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Chroma-specific resource metadata fetcher for flow enrichment.

Called by VectorDBMetadataFetcher when adapter_name == "chroma". Importing this module does not need the
Chroma client package; only :meth:`ChromaResourceMetadata.fetch` does.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.chroma.config import ACL_FEATURE, ChromaConfig
from docpipe.core.operators.vectordb.adapters.outbound.chroma.constants import (
    CLOUD_MAX_RECORDS_PER_REQUEST,
    FILE_KEY_FIELD,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.integrations.secrets.secret_value import SecretValue, reveal_value
from docpipe.utils.infrastructure.exception_sanitizer import format_pydantic_errors
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import is_binary_vector_feature

if TYPE_CHECKING:
    from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import ChromaLease

logger = get_logger()

_VECTOR_TYPE = "VECTOR"
# Without any of these there is nothing to connect to.
_CONNECTION_FIELDS = (
    "collection_name",
    "connection_type",
    "host",
    "port",
    "secure",
    "tenant",
    "database",
    "auth_type",
    "auth_header",
    "api_key",
)
# Stands in for a name the user has not chosen yet, so that the connection can still be checked.
_UNNAMED_COLLECTION = "docpipe-unnamed"


class ChromaResourceMetadata:
    """Fetches read-only resource metadata for flow enrichment. Not involved in the write path."""

    @staticmethod
    def project_mappable_features(*, available_features: dict[str, Any]) -> dict[str, Any]:
        """Return the features that Chroma can store, without any I/O. The input is not modified."""
        return {
            name: meta
            for name, meta in available_features.items()
            if name != ACL_FEATURE
            and meta.get(OperatorConstants.Misc.TYPE) != OperatorConstants.Types.TYPE_VECTOR_SPARSE
            and not is_binary_vector_feature(feature_config=meta)
        }

    @staticmethod
    def _failure(*, empty_result: Any, reason: str) -> dict[str, Any]:
        """Return the empty result with a reason."""
        result: dict[str, Any] = empty_result()
        result[OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE] = {"supported": False, "error": reason}
        return result

    @staticmethod
    def _list_collections(lease: ChromaLease) -> list[str]:
        """Return all collection names, sorted."""
        names: list[str] = []
        while True:
            page = lease.run(
                partial(lease.client.list_collections, limit=CLOUD_MAX_RECORDS_PER_REQUEST, offset=len(names))
            )
            names.extend(collection.name for collection in page)
            if len(page) < CLOUD_MAX_RECORDS_PER_REQUEST:
                return sorted(names)

    @staticmethod
    def _build_schema(*, sample: dict[str, Any], metric: str | None, dimension: int | None) -> dict[str, Any]:
        """Describe the collection. Chroma has no declared schema, so metadata keys come from one stored record."""
        schema: dict[str, Any] = {
            "embedding": {
                "type": _VECTOR_TYPE,
                "dimension": dimension,
                "index_info": {"index_type": None, "metric_type": metric},
                "index_created": True,
            },
            "document": {"type": "STR", "is_primary": False, "description": "Chunk text"},
        }
        for key, value in sample.items():
            if key != FILE_KEY_FIELD:
                schema[key] = {"type": type(value).__name__.upper(), "is_primary": False, "description": ""}
        return schema

    def fetch(
        self,
        *,
        provider_config: dict[str, Any],
        operator_config: dict[str, Any],
        available_features: dict[str, Any],
        normalise_feature_mappings: Any,
        default_feature_mappings_from_features: Any,
        empty_result: Any,
    ) -> dict[str, Any]:
        """Fetch all five metadata keys for one Chroma vectordb node.

        Never raises. A blank configuration returns the plain empty result without connecting; any failure
        returns it with ``is_docpipe_supported_resource`` set to ``{"supported": False, "error": <redacted>}``.
        """
        provider_config = provider_config or {}
        mask_host = isinstance(provider_config.get(OperatorConstants.VectorDB.HOST), SecretValue)
        settings = {k: v for k, v in reveal_value(provider_config).items() if v not in (None, "")}
        if not any(name in settings for name in _CONNECTION_FIELDS):
            return empty_result()

        collection_name = str(settings.get(OperatorConstants.VectorDB.COLLECTION_NAME) or "")
        try:
            config = ChromaConfig.model_validate(
                {
                    **settings,
                    OperatorConstants.VectorDB.COLLECTION_NAME: collection_name or _UNNAMED_COLLECTION,
                    "mask_host": mask_host,
                }
            )
        except ValidationError as exc:
            return self._failure(empty_result=empty_result, reason="; ".join(format_pydantic_errors(exc=exc)))

        try:
            from docpipe.core.operators.vectordb.adapters.outbound.chroma.client import to_docpipe_exception
            from docpipe.core.operators.vectordb.adapters.outbound.chroma.client_pool import acquire_client
        except ImportError:
            return self._failure(
                empty_result=empty_result, reason="The Chroma client is not installed. Install the 'chroma' extra"
            )

        try:
            lease = acquire_client(config=config)
        except DocpipeException as exc:
            logger.warning("Failed to fetch Chroma metadata: %s", exc)
            return self._failure(empty_result=empty_result, reason=str(exc))
        try:
            resources = self._list_collections(lease)
            selected = self._describe_collection(lease=lease, config=config) if collection_name in resources else {}
        except Exception as exc:
            reason = to_docpipe_exception(exc=exc, operation="Failed to read from Chroma", secrets=lease.secrets)
            logger.warning("Failed to fetch Chroma metadata: %s", reason)
            return self._failure(empty_result=empty_result, reason=str(reason))
        finally:
            lease.close()

        support = {"collection_name": collection_name, "supported": "reason" not in selected}
        if "reason" in selected:
            support["reason"] = selected["reason"]
        return {
            OperatorConstants.VectorDB.AVAILABLE_RESOURCES: resources,
            OperatorConstants.VectorDB.SELECTED_RESOURCE_SCHEMA: selected.get("schema", {}),
            OperatorConstants.VectorDB.FEATURE_MAPPINGS_RESPONSE: self._feature_mappings(
                operator_config=operator_config,
                available_features=available_features,
                normalise_feature_mappings=normalise_feature_mappings,
                default_feature_mappings_from_features=default_feature_mappings_from_features,
            ),
            OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE: support,
            OperatorConstants.VectorDB.STORED_RESOURCE_METADATA: {
                "vector_similarity": selected.get("metric"),
                "dimension_size": selected.get("dimension"),
                "index_type": None,
            },
        }

    def _describe_collection(self, *, lease: ChromaLease, config: ChromaConfig) -> dict[str, Any]:
        """Return the schema, metric and dimension of the selected collection, and a reason when it is unusable."""
        from docpipe.core.operators.vectordb.adapters.outbound.chroma.index_manager import (
            ChromaIndexManager,
            collection_dimension,
            collection_metric,
        )

        try:
            collection = ChromaIndexManager(lease=lease, config=config).get_collection()
        except DocpipeException as exc:
            if exc.status_code != 400:
                raise
            return {"reason": str(exc)}  # the collection stores an embedding function
        if collection is None:
            return {}  # deleted since the collections were listed
        metric, dimension = collection_metric(collection), collection_dimension(collection)
        metadatas = lease.run(partial(collection.get, limit=1, include=["metadatas"]))["metadatas"]
        sample = (metadatas[0] if metadatas else None) or {}
        described: dict[str, Any] = {
            "metric": metric,
            "dimension": dimension,
            "schema": self._build_schema(sample=sample, metric=metric, dimension=dimension),
        }
        if metric is None:
            described["reason"] = "Chroma did not report the distance metric of the collection"
        elif metric != config.distance_metric:
            described["reason"] = (
                f"the collection uses distance metric '{metric}', but the flow sets '{config.distance_metric}'"
            )
        return described

    def _feature_mappings(
        self,
        *,
        operator_config: dict[str, Any],
        available_features: dict[str, Any],
        normalise_feature_mappings: Any,
        default_feature_mappings_from_features: Any,
    ) -> list[dict[str, str]]:
        """Return the saved mappings that Chroma can store, or the defaults when there are none."""
        mappable = self.project_mappable_features(available_features=available_features)
        excluded = (set(available_features) - set(mappable)) | {ACL_FEATURE}
        saved = [
            entry
            for entry in normalise_feature_mappings(operator_config.get(OperatorConstants.Config.FEATURE_MAPPINGS))
            if entry[OperatorConstants.Misc.FEATURE_NAME] not in excluded
        ]
        return saved or default_feature_mappings_from_features(mappable, operator_config)
