# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SingleStoreResourceMetadata (flow enrichment for the SingleStore provider)."""

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from docpipe.core.constants.operator_constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.resource_metadata import (
    SingleStoreResourceMetadata,
    project_mappable_features,
)
from docpipe.core.operators.vectordb.metadata_fetcher import VectorDBMetadataFetcher

VB = OperatorConstants.VectorDB
CLIENT_PATH = "docpipe.core.operators.vectordb.adapters.outbound.singlestore.resource_metadata.SingleStoreClient"
MANDATORY = OperatorConstants.Config.MANDATORY_FOR_VECTOR_DB
SECRET = "super-secret-password"  # pragma: allowlist secret

FEATURES: dict[str, Any] = {
    "doc_id_hash": {"is_primary": True, "type": "string"},
    "id": {"type": "string"},
    "name": {"type": "string"},
    "content": {"type": "string", MANDATORY: False},
    "embeddings": {"type": "vector"},
    "sparse_embeddings": {"type": "vector_sparse"},
}
MAPPINGS = [
    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
    {"feature_name": "id", "mapped_column_name": "document_id"},
    {"feature_name": "name", "mapped_column_name": "document_name"},
    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
]
GOOD_COLUMNS: list[tuple[str, str]] = [
    ("pk", "varchar(255)"),
    ("document_id", "varchar(255)"),
    ("document_name", "varchar(255)"),
    ("text", "longtext"),
    ("vector_embeddings", "vector(384, F32)"),
]
CREATE_SQL = (
    "CREATE TABLE `chunks` (... VECTOR INDEX `idx_vector_embeddings` (`vector_embeddings`) "
    'INDEX_OPTIONS \'{"index_type":"HNSW_FLAT","metric_type":"EUCLIDEAN_DISTANCE"}\')'
)


def _manager(
    *,
    tables: list[str],
    columns: list[tuple[str, str]] | None = None,
    create_sql: str = CREATE_SQL,
) -> MagicMock:
    manager = MagicMock()
    manager.resolved_secrets = [SECRET]

    def fetch_all(*, sql: str, params: list | None = None) -> list[tuple]:
        if "information_schema.TABLES" in sql:
            return [(name,) for name in tables]
        if "information_schema.COLUMNS" in sql:
            return GOOD_COLUMNS if columns is None else columns
        if sql.startswith("SHOW CREATE TABLE"):
            return [("chunks", create_sql)]
        raise AssertionError(sql)

    manager.fetch_all.side_effect = fetch_all
    return manager


def _fetch(
    *,
    tables: list[str] | None = None,
    columns: list[tuple[str, str]] | None = None,
    create_sql: str = CREATE_SQL,
    table_name: str = "chunks",
    operator_config: dict[str, Any] | None = None,
    available_features: dict[str, Any] | None = None,
    provider_extra: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], MagicMock]:
    manager = _manager(
        tables=["alpha", "chunks", "zeta"] if tables is None else tables, columns=columns, create_sql=create_sql
    )
    config = {
        OperatorConstants.Config.PROVIDER_CONFIG: {
            "host": "localhost",
            "database": "docpipe",
            "table_name": table_name,
            **(provider_extra or {}),
        },
        OperatorConstants.Config.FEATURE_MAPPINGS: MAPPINGS,
        **(operator_config or {}),
    }
    with patch(CLIENT_PATH, return_value=manager) as client_cls:
        result = VectorDBMetadataFetcher().fetch_metadata(
            adapter_name="singlestore",
            operator_config=config,
            available_features=FEATURES if available_features is None else available_features,
        )
    manager.client_cls = client_cls
    return result, manager


class TestExistingTable:
    def test_five_keys_with_dimension_and_metric(self):
        result, manager = _fetch()

        assert set(result) == {
            VB.AVAILABLE_RESOURCES,
            VB.SELECTED_RESOURCE_SCHEMA,
            VB.FEATURE_MAPPINGS_RESPONSE,
            VB.IS_DOCPIPE_SUPPORTED_RESOURCE,
            VB.STORED_RESOURCE_METADATA,
        }
        assert result[VB.AVAILABLE_RESOURCES] == ["alpha", "chunks", "zeta"]
        schema = result[VB.SELECTED_RESOURCE_SCHEMA]
        assert schema["vector_embeddings"] == {
            "type": "VECTOR",
            "dimension": 384,
            "index_info": {"index_type": "hnsw_flat", "metric_type": "EUCLIDEAN_DISTANCE"},
            "index_created": True,
        }
        assert schema["pk"] == {"type": "VARCHAR", "is_primary": True, "description": ""}
        assert schema["text"]["is_primary"] is False
        assert result[VB.STORED_RESOURCE_METADATA] == {
            "vector_similarity": "EUCLIDEAN_DISTANCE",
            "dimension_size": 384,
            "index_type": "hnsw_flat",
        }
        assert result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE] == {"table_name": "chunks", "supported": True}
        manager.connect.assert_called_once()
        manager.close.assert_called_once()

    def test_vector_column_without_index_is_reported(self):
        result, _ = _fetch(create_sql="CREATE TABLE `chunks` (...)")
        entry = result[VB.SELECTED_RESOURCE_SCHEMA]["vector_embeddings"]
        assert entry["index_created"] is False
        assert entry["index_info"] == {"index_type": None, "metric_type": None}
        assert result[VB.STORED_RESOURCE_METADATA]["vector_similarity"] is None

    def test_table_without_vector_columns_skips_show_create(self):
        columns = [("pk", "varchar(255)"), ("document_id", "varchar(255)"), ("text", "longtext")]
        result, manager = _fetch(columns=columns)
        sqls = [call.kwargs["sql"] for call in manager.fetch_all.call_args_list]
        assert not any(sql.startswith("SHOW CREATE TABLE") for sql in sqls)
        assert result[VB.STORED_RESOURCE_METADATA] == {
            "vector_similarity": None,
            "dimension_size": None,
            "index_type": None,
        }

    def test_client_receives_provider_config_values(self):
        _, manager = _fetch(provider_extra={"port": 3307, "user": "admin", "password": SECRET, "ssl_mode": "require"})
        kwargs = manager.client_cls.call_args.kwargs
        assert kwargs["host"] == "localhost"
        assert kwargs["port"] == 3307
        assert kwargs["user"] == "admin"
        assert kwargs["password"] == SECRET
        assert kwargs["database"] == "docpipe"
        assert kwargs["ssl_mode"] == "require"
        assert "ssl_ca" not in kwargs

    def test_padded_database_is_stripped_for_the_client(self):
        _, manager = _fetch(provider_extra={"database": "  docpipe  "})
        assert manager.client_cls.call_args.kwargs["database"] == "docpipe"

    def test_cased_primary_and_identity_columns_are_recognised(self):
        columns = [
            ("PK", "varchar(255)"),
            ("DOCUMENT_ID", "varchar(255)"),
            ("DOCUMENT_NAME", "varchar(255)"),
            ("vector_embeddings", "vector(384, F32)"),
        ]
        features = {name: meta for name, meta in FEATURES.items() if name != "content"}
        result, _ = _fetch(
            columns=columns,
            available_features=features,
            operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: []},
        )
        schema = result[VB.SELECTED_RESOURCE_SCHEMA]
        assert schema["PK"]["is_primary"] is True
        mapped = {m["feature_name"]: m["mapped_column_name"] for m in result[VB.FEATURE_MAPPINGS_RESPONSE]}
        assert mapped["id"] == "DOCUMENT_ID"
        assert mapped["name"] == "DOCUMENT_NAME"


class TestSupportedResource:
    @pytest.mark.parametrize("table_name", ["", "fresh"])
    def test_empty_or_new_name_is_supported_with_empty_schema(self, table_name):
        result, _ = _fetch(table_name=table_name)
        assert result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE] == {"table_name": table_name, "supported": True}
        assert result[VB.SELECTED_RESOURCE_SCHEMA] == {}
        assert result[VB.STORED_RESOURCE_METADATA]["dimension_size"] is None

    @pytest.mark.parametrize("missing", ["pk", "document_id"])
    def test_table_missing_identity_column_is_unsupported(self, missing):
        columns = [column for column in GOOD_COLUMNS if column[0] != missing]
        result, _ = _fetch(columns=columns)
        supported = result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]
        assert supported["supported"] is False
        assert missing in supported["reason"]

    def test_table_without_vector_column_is_unsupported(self):
        columns = [column for column in GOOD_COLUMNS if not column[1].startswith("vector")]
        result, _ = _fetch(columns=columns)
        supported = result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]
        assert supported["supported"] is False
        assert "VECTOR" in supported["reason"]

    def test_table_without_vector_column_is_supported_for_full_text_only(self):
        columns = [column for column in GOOD_COLUMNS if not column[1].startswith("vector")]
        result, _ = _fetch(columns=columns, operator_config={VB.ADD_SPARSE_VECTOR: True})
        assert result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]["supported"] is True


class TestFeatureMappingResolution:
    def test_saved_mappings_win(self):
        saved = [{"feature_name": "content", "mapped_column_name": "body"}]
        result, _ = _fetch(operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: saved})
        assert result[VB.FEATURE_MAPPINGS_RESPONSE] == saved

    def test_saved_sparse_mapping_is_dropped(self):
        saved = [
            {"feature_name": "content", "mapped_column_name": "text"},
            {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_embeddings"},
        ]
        result, _ = _fetch(operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: saved})
        assert result[VB.FEATURE_MAPPINGS_RESPONSE] == saved[:1]

    def test_saved_sparse_mapping_absent_from_metadata_is_dropped(self):
        saved = [
            {"feature_name": "content", "mapped_column_name": "text"},
            {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_embeddings"},
        ]
        features = {name: meta for name, meta in FEATURES.items() if name != "sparse_embeddings"}
        result, _ = _fetch(
            operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: saved}, available_features=features
        )
        assert result[VB.FEATURE_MAPPINGS_RESPONSE] == saved[:1]

    def test_saved_mappings_containing_only_sparse_fall_back_to_defaults(self):
        saved = [{"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_embeddings"}]
        result, _ = _fetch(table_name="fresh", operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: saved})
        mappings = result[VB.FEATURE_MAPPINGS_RESPONSE]
        assert {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_embeddings"} not in mappings
        assert {"feature_name": "doc_id_hash", "mapped_column_name": "pk"} in mappings

    def test_live_schema_is_used_for_existing_table_without_saved_mappings(self):
        result, _ = _fetch(operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: None})
        mappings = result[VB.FEATURE_MAPPINGS_RESPONSE]
        assert {"feature_name": "doc_id_hash", "mapped_column_name": "pk"} in mappings
        assert {"feature_name": "id", "mapped_column_name": "document_id"} in mappings
        assert {"feature_name": "name", "mapped_column_name": "document_name"} in mappings
        assert {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"} in mappings
        assert not any(mapping["feature_name"] == "sparse_embeddings" for mapping in mappings)
        assert not any(mapping["feature_name"] == "content" for mapping in mappings)

    def test_live_schema_maps_content_column_in_full_text_mode(self):
        result, _ = _fetch(
            operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: None, VB.ADD_SPARSE_VECTOR: True}
        )
        assert {"feature_name": "content", "mapped_column_name": "text"} in result[VB.FEATURE_MAPPINGS_RESPONSE]

    def test_live_schema_maps_content_column_case_insensitively(self):
        columns = [(name.upper() if name == "text" else name, kind) for name, kind in GOOD_COLUMNS]
        result, _ = _fetch(
            columns=columns,
            operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: None, VB.ADD_SPARSE_VECTOR: True},
        )
        assert {"feature_name": "content", "mapped_column_name": "TEXT"} in result[VB.FEATURE_MAPPINGS_RESPONSE]

    def test_defaults_for_new_table(self):
        result, _ = _fetch(table_name="fresh", operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: None})
        assert {"feature_name": "doc_id_hash", "mapped_column_name": "pk"} in result[VB.FEATURE_MAPPINGS_RESPONSE]

    def test_empty_without_features(self):
        result, _ = _fetch(operator_config={OperatorConstants.Config.FEATURE_MAPPINGS: None}, available_features={})
        assert result[VB.FEATURE_MAPPINGS_RESPONSE] == []


class TestFailureReporting:
    @pytest.mark.parametrize("database", [None, "", "   "])
    def test_missing_database_returns_plain_empty_result_without_connecting(self, database):
        with patch(CLIENT_PATH) as client_cls:
            result = VectorDBMetadataFetcher().fetch_metadata(
                adapter_name="singlestore",
                operator_config={OperatorConstants.Config.PROVIDER_CONFIG: {"host": "localhost", "database": database}},
                available_features=FEATURES,
            )
        client_cls.assert_not_called()
        assert result == VectorDBMetadataFetcher._empty_result()
        assert "error" not in result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]

    @pytest.mark.parametrize("database", ["bad;name", "db`inject", "a" * 65])
    def test_invalid_database_identifier_reports_error_without_connecting(self, database):
        with patch(CLIENT_PATH) as client_cls:
            result = VectorDBMetadataFetcher().fetch_metadata(
                adapter_name="singlestore",
                operator_config={OperatorConstants.Config.PROVIDER_CONFIG: {"host": "localhost", "database": database}},
                available_features=FEATURES,
            )
        client_cls.assert_not_called()
        supported = result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]
        assert supported["supported"] is False
        assert "Invalid database name" in supported["error"]

    def test_connection_error_reports_redacted_error_and_warning(self):
        manager = _manager(tables=[])
        manager.connect.side_effect = RuntimeError(f"Access denied for password {SECRET}")
        with (
            patch(CLIENT_PATH, return_value=manager),
            patch("docpipe.core.operators.vectordb.adapters.outbound.singlestore.resource_metadata.logger") as log,
        ):
            result = VectorDBMetadataFetcher().fetch_metadata(
                adapter_name="singlestore",
                operator_config={
                    OperatorConstants.Config.PROVIDER_CONFIG: {
                        "host": "localhost",
                        "database": "docpipe",
                        "password": SECRET,
                    }
                },
                available_features=FEATURES,
            )
        supported = result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]
        assert supported["supported"] is False
        assert supported["error"]
        assert SECRET not in supported["error"]
        warning_args = " ".join(str(arg) for arg in log.warning.call_args[0])
        assert SECRET not in warning_args
        assert result[VB.AVAILABLE_RESOURCES] == []
        manager.close.assert_called_once()

    def test_listing_failure_reports_error_and_closes_client(self):
        manager = _manager(tables=[])
        manager.fetch_all.side_effect = RuntimeError("boom")
        with patch(CLIENT_PATH, return_value=manager):
            result = SingleStoreResourceMetadata().fetch(
                provider_config={"host": "localhost", "database": "docpipe", "table_name": "chunks"},
                operator_config={},
                available_features=FEATURES,
                normalise_feature_mappings=VectorDBMetadataFetcher._normalise_feature_mappings,
                default_feature_mappings_from_features=VectorDBMetadataFetcher._default_feature_mappings_from_features,
                empty_result=VectorDBMetadataFetcher._empty_result,
            )
        assert result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE] == {"supported": False, "error": "boom"}
        manager.close.assert_called_once()

    def test_reachable_database_without_tables_has_no_error(self):
        result, manager = _fetch(tables=[], table_name="fresh")
        assert result[VB.AVAILABLE_RESOURCES] == []
        assert "error" not in result[VB.IS_DOCPIPE_SUPPORTED_RESOURCE]
        manager.close.assert_called_once()


class TestProjectMappableFeatures:
    def test_excludes_sparse_vector_features_and_preserves_others(self):
        projected = SingleStoreResourceMetadata.project_mappable_features(available_features=FEATURES)
        assert "sparse_embeddings" not in projected
        assert {"embeddings", "content", "doc_id_hash"} <= set(projected)
        assert project_mappable_features(available_features=FEATURES) == projected

    def test_content_marked_mandatory_with_full_text_on(self):
        projected = SingleStoreResourceMetadata.project_mappable_features(
            available_features=FEATURES, operator_config={VB.ADD_SPARSE_VECTOR: True}
        )
        assert projected["content"][MANDATORY] is True
        assert FEATURES["content"][MANDATORY] is False

    @pytest.mark.parametrize("config", [None, {}, {VB.ADD_SPARSE_VECTOR: False}])
    def test_full_text_off_returns_metadata_unchanged(self, config):
        projected = SingleStoreResourceMetadata.project_mappable_features(
            available_features=FEATURES, operator_config=config
        )
        assert projected["content"] is FEATURES["content"]

    def test_saved_alternative_text_mapping_locks_its_source(self):
        features = {**FEATURES, "title": {"type": "string"}}
        mappings = [{"feature_name": "title", "mapped_column_name": "text"}]
        projected = SingleStoreResourceMetadata.project_mappable_features(
            available_features=features,
            operator_config={VB.ADD_SPARSE_VECTOR: True, "feature_mappings": mappings},
        )
        assert projected["title"][MANDATORY] is True
        assert projected["content"] is features["content"]

    def test_configured_doc_column_is_marked(self):
        features = {**FEATURES, "body": {"type": "string"}}
        projected = SingleStoreResourceMetadata.project_mappable_features(
            available_features=features, operator_config={VB.ADD_SPARSE_VECTOR: True, "doc_column": "body"}
        )
        assert projected["body"][MANDATORY] is True

    def test_router_forwards_operator_config_to_singlestore(self):
        projected = VectorDBMetadataFetcher.project_mappable_features(
            adapter_name="singlestore",
            available_features=FEATURES,
            operator_config={VB.ADD_SPARSE_VECTOR: True},
        )
        assert projected["content"][MANDATORY] is True
        assert "sparse_embeddings" not in projected
