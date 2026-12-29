# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Pinecone-specific resource metadata fetcher for flow enrichment."""

from __future__ import annotations

from typing import Any

from docpipe.core.constants.constants import DocpipeConstants
from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.client import (
    PineconeClient,
    redact_secrets,
)
from docpipe.core.operators.vectordb.adapters.outbound.pinecone.constants import DEFAULT_TIMEOUT
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


class PineconeResourceMetadata:
    """Fetches read-only resource metadata from a live Pinecone deployment for flow enrichment."""

    @staticmethod
    def project_mappable_features(
        *,
        available_features: dict[str, Any],
        operator_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Project Pinecone mappable features without I/O or credential resolution.

        Drops ``vector_sparse`` features because Pinecone stores a single dense vector per record.
        Never mutates ``available_features``.
        """
        _ = operator_config
        return {
            name: meta
            for name, meta in available_features.items()
            if meta.get(OperatorConstants.Misc.TYPE) != OperatorConstants.Types.TYPE_VECTOR_SPARSE
        }

    def fetch(
        self,
        *,
        provider_config: dict[str, Any] | str | None,
        operator_config: dict[str, Any],
        available_features: dict[str, Any],
        normalise_feature_mappings: Any,
        default_feature_mappings_from_features: Any,
        empty_result: Any,
    ) -> dict[str, Any]:
        """Fetch live Pinecone index metadata for flow enrichment. Never raises."""
        if not provider_config or not isinstance(provider_config, dict):
            return empty_result()

        revealed = reveal_value(provider_config)
        api_key = str(revealed.get(OperatorConstants.Config.API_KEY) or "").strip()
        if not api_key or api_key in (
            DocpipeConstants.VAULT_PLACEHOLDER,
            DocpipeConstants.VALIDATION_SECRET_SENTINEL,
        ):
            logger.debug("Pinecone provider_config missing usable api_key - skipping metadata fetch")
            return empty_result()

        index_name = str(revealed.get(OperatorConstants.VectorDB.INDEX_NAME) or "").strip()
        host_raw = revealed.get(OperatorConstants.VectorDB.HOST)
        host = str(host_raw).strip() if isinstance(host_raw, str) and host_raw.strip() else None
        timeout = int(revealed.get("timeout", DEFAULT_TIMEOUT))

        mappable_features = self.project_mappable_features(
            available_features=available_features,
            operator_config=operator_config,
        )

        client_manager = PineconeClient(api_key=api_key, host=host, timeout=timeout)
        try:
            client = client_manager.connect()
            indexes = client.list_indexes()
            available_resources = sorted(
                indexes.names() if hasattr(indexes, "names") else [idx["name"] for idx in indexes]
            )

            schema: dict[str, Any] = {}
            stored: dict[str, Any] = {
                OperatorConstants.VectorDB.VECTOR_SIMILARITY_KEY: None,
                "dimension_size": None,
                OperatorConstants.VectorDB.INDEX_TYPE: None,
            }
            is_supported: dict[str, Any] = {}

            if index_name and index_name in available_resources:
                desc = client.describe_index(index_name)
                dimension = desc.get("dimension") if isinstance(desc, dict) else getattr(desc, "dimension", None)
                metric = desc.get("metric") if isinstance(desc, dict) else getattr(desc, "metric", None)
                schema = self._build_schema(
                    dimension=dimension,
                    metric=metric,
                    mappable_features=mappable_features,
                )
                stored = {
                    OperatorConstants.VectorDB.VECTOR_SIMILARITY_KEY: metric,
                    "dimension_size": dimension,
                    OperatorConstants.VectorDB.INDEX_TYPE: None,
                }
                is_supported = {
                    "supported": True,
                    "collection_name": index_name,
                    "reason": None,
                }
            elif index_name:
                is_supported = {
                    "supported": False,
                    "collection_name": index_name,
                    "reason": f"Index '{index_name}' does not exist in Pinecone",
                }

            raw_mappings = operator_config.get(OperatorConstants.Config.FEATURE_MAPPINGS)
            feature_mappings = normalise_feature_mappings(raw_mappings)
            if not feature_mappings:
                feature_mappings = default_feature_mappings_from_features(mappable_features)

            return {
                OperatorConstants.VectorDB.AVAILABLE_RESOURCES: available_resources,
                OperatorConstants.VectorDB.SELECTED_RESOURCE_SCHEMA: schema,
                OperatorConstants.VectorDB.FEATURE_MAPPINGS_RESPONSE: feature_mappings,
                OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE: is_supported,
                OperatorConstants.VectorDB.STORED_RESOURCE_METADATA: stored,
            }
        except Exception as exc:
            reason = redact_secrets(text=str(exc), secrets=client_manager.resolved_secrets)
            logger.warning("Failed to fetch Pinecone metadata: %s", reason)
            return empty_result()
        finally:
            client_manager.close()

    @staticmethod
    def _build_schema(
        *,
        dimension: int | None,
        metric: str | None,
        mappable_features: dict[str, Any],
    ) -> dict[str, Any]:
        """Build selected_resource_schema from index description and mappable features."""
        schema: dict[str, Any] = {
            "vector": {
                "type": "VECTOR",
                "dimension": dimension,
                "metric": metric,
            }
        }
        for name, meta in mappable_features.items():
            ftype = meta.get(OperatorConstants.Misc.TYPE) if isinstance(meta, dict) else None
            if ftype and ftype != OperatorConstants.Types.TYPE_VECTOR:
                schema[name] = {"type": ftype}
        return schema
