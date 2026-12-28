# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore-specific resource metadata fetcher for flow enrichment.

Fetches live table metadata from a SingleStore database: available tables, column and vector schema, feature
mappings, support check, and stored vector metadata.

Called by VectorDBMetadataFetcher when adapter_name == "singlestore".
"""

from __future__ import annotations

from typing import Any

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import SingleStoreClient, redact_secrets
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import (
    IDENTIFIER_REGEX,
    MAX_IDENTIFIER_LENGTH,
)
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.index_manager import (
    CONTENT_NAMES,
    DOCUMENT_ID_COLUMN,
    DOCUMENT_NAME_COLUMN,
    SingleStoreIndexManager,
    quote_identifier,
)
from docpipe.integrations.secrets.secret_value import reveal_value
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()

_VECTOR_TYPE = "VECTOR"
_PK = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD
_CLIENT_KWARG_KEYS: dict[str, str] = {
    "host": OperatorConstants.VectorDB.HOST,
    "port": OperatorConstants.VectorDB.PORT,
    "user": OperatorConstants.VectorDB.USER,
    "password": OperatorConstants.VectorDB.PASSWORD,
    "database": OperatorConstants.VectorDB.DATABASE,
    "ssl_mode": OperatorConstants.VectorDB.SSL_MODE,
    "ssl_ca": OperatorConstants.VectorDB.SSL_CA,
    "timeout_connect": "timeout_connect",
    "timeout_query": OperatorConstants.VectorDB.TIMEOUT_QUERY,
}


def project_mappable_features(
    *,
    available_features: dict[str, Any],
    operator_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project SingleStore mapping features without resolving credentials or performing I/O."""
    return SingleStoreResourceMetadata.project_mappable_features(
        available_features=available_features, operator_config=operator_config
    )


class SingleStoreResourceMetadata:
    """Fetches read-only resource metadata from a live SingleStore database.

    Used exclusively for flow enrichment. Not involved in the write path.
    """

    @staticmethod
    def project_mappable_features(
        *,
        available_features: dict[str, Any],
        operator_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Project SingleStore mapping features without resolving credentials or performing I/O.

        The sparse-vector feature is always dropped, because SingleStore has no column for it (full-text search runs
        over the content column). With ``add_sparse_vector`` on, the features that supply the full-text content are
        returned as copies with ``mandatory_for_vector_db`` true; ``available_features`` is never modified.
        """
        projected = {
            name: meta
            for name, meta in available_features.items()
            if meta.get(OperatorConstants.Misc.TYPE) != OperatorConstants.Types.TYPE_VECTOR_SPARSE
        }
        config = operator_config or {}
        if not config.get(OperatorConstants.VectorDB.ADD_SPARSE_VECTOR, False):
            return projected
        for name in SingleStoreResourceMetadata._content_features(operator_config=config, features=projected):
            projected[name] = {**projected[name], OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB: True}
        return projected

    @staticmethod
    def _content_feature_name(*, operator_config: dict[str, Any]) -> str:
        """Return the configured content feature name (``doc_column``, default ``content``)."""
        return operator_config.get(OperatorConstants.Columns.DOC_COLUMN, OperatorConstants.Columns.DOC_COLUMN_DEFAULT)

    @staticmethod
    def _content_features(*, operator_config: dict[str, Any], features: dict[str, Any]) -> list[str]:
        """Return the features that supply the full-text content.

        These are the sources of saved content-carrying mappings, or the ``doc_column`` feature when there are none.
        Only features present in ``features`` are returned.
        """
        saved = operator_config.get(OperatorConstants.Config.FEATURE_MAPPINGS)
        sources: list[str] = []
        for entry in saved if isinstance(saved, list) else []:
            if not isinstance(entry, dict):
                continue
            feature = entry.get(OperatorConstants.Misc.FEATURE_NAME)
            column = entry.get(OperatorConstants.Misc.MAPPED_COLUMN_NAME)
            if (
                feature in features
                and feature not in sources
                and SingleStoreIndexManager.is_content_mapping(
                    feature_name=feature,
                    column_name=column or "",
                    doc_column=SingleStoreResourceMetadata._content_feature_name(operator_config=operator_config),
                )
            ):
                sources.append(feature)
        if sources:
            return sources
        content_feature = SingleStoreResourceMetadata._content_feature_name(operator_config=operator_config)
        return [content_feature] if content_feature in features else []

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
        """Fetch all five metadata keys for one SingleStore vectordb node.

        Args:
            provider_config: Connection parameters; database and table_name are read from here.
            operator_config: Full operator config dict from the DAG snapshot.
            available_features: Propagated feature map from the DAG snapshot.
            normalise_feature_mappings: Injected by VectorDBMetadataFetcher.
            default_feature_mappings_from_features: Injected by VectorDBMetadataFetcher.
            empty_result: Injected by VectorDBMetadataFetcher; returns the five-key empty dict.

        Returns:
            Dict with five normalised keys. Never raises. A missing database returns the plain empty result; any
            other failure returns it with is_docpipe_supported_resource set to
            ``{"supported": False, "error": <redacted>}``.
        """
        provider_config = reveal_value(provider_config)
        database = provider_config.get(OperatorConstants.VectorDB.DATABASE)
        if not isinstance(database, str) or not database.strip():
            logger.debug("SingleStore provider_config missing database - skipping metadata fetch")
            return empty_result()

        database = database.strip()
        if len(database) > MAX_IDENTIFIER_LENGTH or not IDENTIFIER_REGEX.match(database):
            logger.warning("SingleStore database identifier '%s' is invalid", database)
            result = empty_result()
            result[OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE] = {
                "supported": False,
                "error": f"Invalid database name '{database}'",
            }
            return result

        mappable_features = self.project_mappable_features(
            available_features=available_features, operator_config=operator_config
        )
        excluded_feature_names = set(available_features) - set(mappable_features)
        # Legacy sparse mappings remain excluded even when absent from propagated metadata.
        excluded_feature_names.add(OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT)

        client_manager: SingleStoreClient | None = None
        try:
            client_kwargs = {
                kwarg: provider_config[key] for kwarg, key in _CLIENT_KWARG_KEYS.items() if provider_config.get(key)
            }
            client_kwargs["database"] = database
            client_manager = SingleStoreClient(**client_kwargs)
            client_manager.connect()
            return self._fetch_resources(
                client=client_manager,
                database=str(database),
                provider_config=provider_config,
                operator_config=operator_config,
                mappable_features=mappable_features,
                excluded_feature_names=excluded_feature_names,
                normalise_feature_mappings=normalise_feature_mappings,
                default_feature_mappings_from_features=default_feature_mappings_from_features,
            )
        except Exception as exc:
            secrets = client_manager.resolved_secrets if client_manager is not None else []
            reason = redact_secrets(text=str(exc), secrets=secrets)
            logger.warning("Failed to fetch SingleStore metadata: %s", reason)
            result = empty_result()
            result[OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE] = {"supported": False, "error": reason}
            return result
        finally:
            if client_manager is not None:
                client_manager.close()

    def _fetch_resources(
        self,
        *,
        client: SingleStoreClient,
        database: str,
        provider_config: dict[str, Any],
        operator_config: dict[str, Any],
        mappable_features: dict[str, Any],
        excluded_feature_names: set[str],
        normalise_feature_mappings: Any,
        default_feature_mappings_from_features: Any,
    ) -> dict[str, Any]:
        """Inspect the connected database and assemble the five metadata keys."""
        rows = client.fetch_all(
            sql="SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
            params=[database],
        )
        available_resources = [str(row[0]) for row in rows]

        table_name: str = provider_config.get(OperatorConstants.VectorDB.TABLE_NAME, "") or ""
        add_sparse = bool(operator_config.get(OperatorConstants.VectorDB.ADD_SPARSE_VECTOR, False))
        schema: dict[str, Any] = {}
        stored: dict[str, Any] = {"vector_similarity": None, "dimension_size": None, "index_type": None}
        if table_name and table_name in available_resources:
            schema = self._build_schema(client=client, database=database, table_name=table_name)
            stored = self._stored_metadata(schema)

        feature_mappings = self._resolve_feature_mappings(
            operator_config=operator_config,
            available_features=mappable_features,
            excluded_feature_names=excluded_feature_names,
            selected_resource_schema=schema,
            normalise_feature_mappings=normalise_feature_mappings,
            default_feature_mappings_from_features=default_feature_mappings_from_features,
        )
        return {
            OperatorConstants.VectorDB.AVAILABLE_RESOURCES: available_resources,
            OperatorConstants.VectorDB.SELECTED_RESOURCE_SCHEMA: schema,
            OperatorConstants.VectorDB.FEATURE_MAPPINGS_RESPONSE: feature_mappings,
            OperatorConstants.VectorDB.IS_DOCPIPE_SUPPORTED_RESOURCE: self._is_supported(
                table_name=table_name,
                available_resources=available_resources,
                schema=schema,
                add_sparse=add_sparse,
            ),
            OperatorConstants.VectorDB.STORED_RESOURCE_METADATA: stored,
        }

    @staticmethod
    def _build_schema(*, client: SingleStoreClient, database: str, table_name: str) -> dict[str, Any]:
        """Build a column name -> schema-entry dict from information_schema and the table's vector indexes."""
        rows = client.fetch_all(
            sql=(
                "SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION"
            ),
            params=[database, table_name],
        )
        create_table_sql = ""
        if any(SingleStoreIndexManager.parse_vector_dimension(column_type=str(row[1])) is not None for row in rows):
            create_rows = client.fetch_all(
                sql=f"SHOW CREATE TABLE {quote_identifier(database)}.{quote_identifier(table_name)}"
            )
            create_table_sql = str(create_rows[0][1]) if create_rows and len(create_rows[0]) > 1 else ""

        schema: dict[str, Any] = {}
        for name, column_type in rows:
            name, column_type = str(name), str(column_type)
            dimension = SingleStoreIndexManager.parse_vector_dimension(column_type=column_type)
            if dimension is None:
                schema[name] = {
                    "type": column_type.split("(")[0].upper(),
                    "is_primary": name.casefold() == _PK,
                    "description": "",
                }
                continue
            options = SingleStoreIndexManager.parse_vector_index_options(
                create_table_sql=create_table_sql, column_name=name
            )
            schema[name] = {
                "type": _VECTOR_TYPE,
                "dimension": dimension,
                "index_info": {
                    "index_type": options["index_type"].lower() if options else None,
                    "metric_type": options["metric_type"] if options else None,
                },
                "index_created": options is not None,
            }
        return schema

    @staticmethod
    def _stored_metadata(schema: dict[str, Any]) -> dict[str, Any]:
        """Derive vector_similarity, dimension_size, and index_type from the first vector column."""
        for entry in schema.values():
            if entry.get("type") == _VECTOR_TYPE:
                index_info = entry["index_info"]
                return {
                    "vector_similarity": index_info["metric_type"],
                    "dimension_size": entry["dimension"],
                    "index_type": index_info["index_type"] or None,
                }
        return {"vector_similarity": None, "dimension_size": None, "index_type": None}

    @staticmethod
    def _is_supported(
        *,
        table_name: str,
        available_resources: list[str],
        schema: dict[str, Any],
        add_sparse: bool,
    ) -> dict[str, Any]:
        """Check whether the configured table is usable by docpipe.

        An empty or new name is supported. An existing table needs the ``pk`` and ``document_id`` columns, and a
        VECTOR column unless ``add_sparse_vector`` makes it a full-text-only table.
        """
        if not table_name or table_name not in available_resources:
            return {"table_name": table_name, "supported": True}

        result: dict[str, Any] = {"table_name": table_name}
        columns = {name.casefold() for name in schema}
        for required in (_PK, DOCUMENT_ID_COLUMN):
            if required not in columns:
                return {**result, "supported": False, "reason": f"table has no '{required}' column"}
        if not add_sparse and not any(entry.get("type") == _VECTOR_TYPE for entry in schema.values()):
            return {**result, "supported": False, "reason": "table has no VECTOR column"}
        return {**result, "supported": True}

    @staticmethod
    def _resolve_feature_mappings(
        *,
        operator_config: dict[str, Any],
        available_features: dict[str, Any],
        excluded_feature_names: set[str],
        selected_resource_schema: dict[str, Any],
        normalise_feature_mappings: Any,
        default_feature_mappings_from_features: Any,
    ) -> list[dict[str, str]]:
        """Resolve feature mappings: saved mappings, then the live schema, then defaults.

        The live-schema step applies only to an existing table (non-empty schema): pk -> primary feature, first
        VECTOR column -> first vector feature, document_id/document_name -> id/name, columns named like a feature ->
        identity, and in full-text mode the content column. Saved source names absent from metadata are preserved
        unless explicitly excluded.
        """
        saved = operator_config.get(OperatorConstants.Config.FEATURE_MAPPINGS)
        if saved:
            normalised = normalise_feature_mappings(saved)
            filtered = [
                mapping
                for mapping in normalised
                if mapping.get(OperatorConstants.Misc.FEATURE_NAME) not in excluded_feature_names
            ]
            if filtered:
                return filtered

        if selected_resource_schema and available_features:
            type_key = OperatorConstants.Misc.TYPE
            primary_feature = next(
                (
                    n
                    for n, m in available_features.items()
                    if m.get(OperatorConstants.Misc.IS_PRIMARY)
                    or OperatorConstants.Misc.PRIMARY in m.get(OperatorConstants.Misc.TAGS, [])
                ),
                None,
            )
            vector_feature = next(
                (n for n, m in available_features.items() if m.get(type_key) == OperatorConstants.Types.TYPE_VECTOR),
                None,
            )
            result: list[dict[str, str]] = []
            covered: set[str] = set()

            def _map(*, feature: str | None, column: str) -> None:
                """Record a feature-to-column mapping if not already mapped."""
                if feature and feature in available_features and feature not in covered:
                    result.append(
                        {
                            OperatorConstants.Misc.FEATURE_NAME: feature,
                            OperatorConstants.Misc.MAPPED_COLUMN_NAME: column,
                        }
                    )
                    covered.add(feature)

            for name, entry in selected_resource_schema.items():
                if entry.get("is_primary"):
                    _map(feature=primary_feature, column=name)
                elif entry.get("type") == _VECTOR_TYPE:
                    _map(feature=vector_feature, column=name)
                elif name.casefold() == DOCUMENT_ID_COLUMN:
                    _map(feature=OperatorConstants.Columns.ID, column=name)
                elif name.casefold() == DOCUMENT_NAME_COLUMN:
                    _map(feature=OperatorConstants.Columns.NAME, column=name)
                elif name in available_features:
                    _map(feature=name, column=name)

            if operator_config.get(OperatorConstants.VectorDB.ADD_SPARSE_VECTOR, False):
                doc_col = SingleStoreResourceMetadata._content_feature_name(operator_config=operator_config)
                content_names = (*CONTENT_NAMES, doc_col)
                schema_by_folded = {name.casefold(): name for name in selected_resource_schema}
                content_column = next(
                    (schema_by_folded[n.casefold()] for n in content_names if n.casefold() in schema_by_folded),
                    None,
                )
                if content_column is not None:
                    _map(
                        feature=doc_col,
                        column=content_column,
                    )

            if result:
                return result

        if available_features:
            return default_feature_mappings_from_features(available_features, operator_config)

        return []
