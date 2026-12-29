# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore Index Manager for table creation, schema validation, and vector index lifecycle."""

import hashlib
import re
from typing import Any

from docpipe.core.constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import SingleStoreClient
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import (
    IDENTIFIER_REGEX,
    MAX_IDENTIFIER_LENGTH,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import build_mapping_dict, feature_mapping_items

logger = get_logger()

_PK = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD
_SPARSE_FEATURE = OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT

DOCUMENT_ID_COLUMN: str = "document_id"
DOCUMENT_NAME_COLUMN: str = "document_name"
IDENTITY_COLUMNS: tuple[str, ...] = (_PK, DOCUMENT_ID_COLUMN, DOCUMENT_NAME_COLUMN)
IDENTITY_FEATURES: tuple[str, ...] = ("id", "doc_id", "doc_id_hash", "name", "doc_name")
CONTENT_NAMES: tuple[str, ...] = ("content", "text")

# Metric reported by SingleStore when a vector index declares no explicit metric_type.
DEFAULT_INDEX_METRIC: str = "DOT_PRODUCT"

_VECTOR_TYPE_RE = re.compile(r"^\s*vector\s*\(\s*(\d+)", re.IGNORECASE)
_INDEX_OPTIONS_METRIC_RE = re.compile(r"metric_type\W+(\w+)", re.IGNORECASE)
_INDEX_OPTIONS_TYPE_RE = re.compile(r"index_type\W+(\w+)", re.IGNORECASE)

_INT_TYPES = frozenset({"int8", "int16", "int32", "int64", "integer", "int", "long", "short", "byte"})
_FLOAT_TYPES = frozenset({"float", "float32", "float64", "double", "number"})
_BOOL_TYPES = frozenset({"bool", "boolean"})
_JSON_TYPES = frozenset({"object", "nested", "json", "list", "array"})


def quote_identifier(name: str) -> str:
    """Return name as a backtick-quoted SQL identifier with embedded backticks escaped."""
    return f"`{name.replace('`', '``')}`"


def index_name(*, prefix: str, column: str) -> str:
    """Return ``prefix + column``, shortened with a hash suffix when it would exceed the identifier length limit."""
    name = prefix + column
    if len(name) <= MAX_IDENTIFIER_LENGTH:
        return name
    digest = hashlib.sha256(column.encode()).hexdigest()[:8]
    return f"{name[: MAX_IDENTIFIER_LENGTH - len(digest) - 1]}_{digest}"


def validate_column_names(*, column_names: list[str]) -> None:
    """Validate mapped column names are plain SQL identifiers, since they are quoted into DDL and DML.

    Raises DocpipeException on an invalid identifier or on names that collide when case-folded (including exact
    duplicates), because SingleStore column names are case-insensitive and each column holds one feature.
    """
    seen: dict[str, str] = {}
    for name in column_names:
        if len(name) > MAX_IDENTIFIER_LENGTH or not IDENTIFIER_REGEX.match(name):
            raise DocpipeException(
                message=(
                    f"Column name '{name}' is invalid; it must start with a letter or underscore, contain only "
                    f"alphanumeric characters and underscores, and be at most {MAX_IDENTIFIER_LENGTH} characters"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
        folded = name.casefold()
        if folded in seen:
            raise DocpipeException(
                message=f"Duplicate column names when case-folded: '{seen[folded]}' and '{name}'",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
        seen[folded] = name


def validate_primary_key_mapping(*, feature_mappings: list[dict[str, str]]) -> None:
    """Validate that only the document hash feature maps to the primary key column ``pk``."""
    for feature_name, column_name in feature_mapping_items(feature_mappings):
        if feature_name == "doc_id_hash" and column_name.casefold() != _PK:
            raise DocpipeException(
                message=f"Primary feature 'doc_id_hash' must be mapped to column 'pk', got '{column_name}'",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )
        if feature_name != "doc_id_hash" and column_name.casefold() == _PK:
            raise DocpipeException(
                message=(
                    "Only the primary feature 'doc_id_hash' can be mapped to column 'pk', "
                    f"but feature '{feature_name}' is mapped to 'pk'"
                ),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )


class SingleStoreIndexManager:
    """Manages SingleStore table creation, schema validation, and vector index definitions."""

    def __init__(
        self,
        *,
        client: SingleStoreClient,
        database: str,
        table_name: str,
        index_type: str = "hnsw_flat",
        distance_metric: str = "dot_product",
        add_sparse_vector: bool = False,
        feature_mappings: list[dict[str, str]] | None = None,
        available_features: dict[str, Any] | None = None,
        doc_column: str = "content",
    ) -> None:
        self.client = client
        self.database = database
        self.table_name = table_name
        self.index_type = index_type.upper()
        self.distance_metric = distance_metric.upper()
        self.add_sparse_vector = add_sparse_vector
        self.feature_mappings = feature_mappings or []
        self.available_features = available_features or {}
        self.doc_column = doc_column
        self._mapping_dict = build_mapping_dict(self.feature_mappings)

    @staticmethod
    def is_content_mapping(*, feature_name: str, column_name: str, doc_column: str = "content") -> bool:
        """Return True when a mapping carries document text, whatever column it is mapped to."""
        if not feature_name or not feature_name.strip() or not column_name or not column_name.strip():
            return False
        content_names = (*CONTENT_NAMES, doc_column) if doc_column else CONTENT_NAMES
        return feature_name in content_names or column_name in content_names

    @staticmethod
    def map_feature_type(
        *, feature_name: str, column_name: str, feature_type: str | None, doc_column: str = "content"
    ) -> str:
        """Map a docpipe feature to a SingleStore SQL column type."""
        if column_name in IDENTITY_COLUMNS or feature_name in IDENTITY_FEATURES:
            return "VARCHAR(255)"
        if SingleStoreIndexManager.is_content_mapping(
            feature_name=feature_name, column_name=column_name, doc_column=doc_column
        ):
            return "LONGTEXT"
        ftype = (feature_type or "text").lower()
        if ftype in _INT_TYPES:
            return "BIGINT"
        if ftype in _FLOAT_TYPES:
            return "DOUBLE"
        if ftype in _BOOL_TYPES:
            return "BOOLEAN"
        if ftype in _JSON_TYPES:
            return "JSON"
        return "LONGTEXT"

    @staticmethod
    def parse_vector_dimension(*, column_type: str | None) -> int | None:
        """Return the dimension of a ``VECTOR(n, F32)`` column type, or None when the type is not a vector."""
        match = _VECTOR_TYPE_RE.match(column_type or "")
        return int(match.group(1)) if match else None

    @staticmethod
    def parse_vector_index_options(*, create_table_sql: str, column_name: str) -> dict[str, str] | None:
        """Return ``{"index_type", "metric_type"}`` of the vector index on a column, or None without a vector index.

        A vector index without ``metric_type`` in its ``INDEX_OPTIONS`` uses SingleStore's default, DOT_PRODUCT. An
        unspecified ``index_type`` is reported as an empty string.
        """
        pattern = re.compile(
            r"VECTOR\s+(?:INDEX|KEY)\s+`?\w*`?\s*\(\s*`?" + re.escape(column_name) + r"`?\s*\)"
            r"(?:\s+INDEX_OPTIONS\s+'((?:[^'\\]|\\.)*)')?",
            re.IGNORECASE,
        )
        match = pattern.search(create_table_sql or "")
        if match is None:
            return None
        options = match.group(1) or ""
        metric = _INDEX_OPTIONS_METRIC_RE.search(options)
        index_type = _INDEX_OPTIONS_TYPE_RE.search(options)
        return {
            "index_type": index_type.group(1).upper() if index_type else "",
            "metric_type": metric.group(1).upper() if metric else DEFAULT_INDEX_METRIC,
        }

    @staticmethod
    def parse_vector_index_metric(*, create_table_sql: str, column_name: str) -> str | None:
        """Return the upper-case metric of the vector index on a column, or None when the column has no vector index."""
        options = SingleStoreIndexManager.parse_vector_index_options(
            create_table_sql=create_table_sql, column_name=column_name
        )
        return options["metric_type"] if options else None

    def vector_column(self, feature_name: str) -> str:
        """Return the column holding a dense vector feature (its mapped column, else the feature name)."""
        return self._mapping_dict.get(feature_name, feature_name)

    def table_exists(self) -> bool:
        """Check whether the table exists in the configured database."""
        rows = self.client.fetch_all(
            sql="SELECT 1 FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s LIMIT 1",
            params=[self.database, self.table_name],
        )
        return bool(rows)

    def build_create_table_sql(self, *, dimension_mapping: dict[str, int]) -> str:
        """Build the CREATE TABLE statement, including vector and optional full-text indexes."""
        columns = self._scalar_columns(dimension_mapping=dimension_mapping)
        definitions: list[str] = [
            f"{quote_identifier(_PK)} VARCHAR(255) NOT NULL",
            f"{quote_identifier(DOCUMENT_ID_COLUMN)} VARCHAR(255) NOT NULL",
            f"{quote_identifier(DOCUMENT_NAME_COLUMN)} VARCHAR(255) NULL",
        ]
        definitions.extend(f"{quote_identifier(name)} {sql_type} NULL" for name, sql_type in columns.items())

        vector_columns = [self.vector_column(feature) for feature in dimension_mapping]
        for feature, dimension in dimension_mapping.items():
            definitions.append(
                f"{quote_identifier(self.vector_column(feature))} VECTOR({int(dimension)}, F32) NOT NULL"
            )

        definitions.append(f"PRIMARY KEY ({quote_identifier(_PK)})")
        definitions.append(f"KEY ({quote_identifier(DOCUMENT_ID_COLUMN)}) USING HASH")
        for column in vector_columns:
            definitions.append(
                f"VECTOR INDEX {quote_identifier(index_name(prefix='idx_', column=column))} "
                f"({quote_identifier(column)}) "
                f'INDEX_OPTIONS \'{{"index_type": "{self.index_type}", "metric_type": "{self.distance_metric}"}}\''
            )
        if self.add_sparse_vector:
            for column in self._content_columns():
                definitions.append(
                    f"FULLTEXT USING VERSION 2 {quote_identifier(index_name(prefix='ft_', column=column))} "
                    f"({quote_identifier(column)})"
                )

        body = ",\n  ".join(definitions)
        return f"CREATE TABLE IF NOT EXISTS {quote_identifier(self.table_name)} (\n  {body}\n)"

    def create_table(self, *, dimension_mapping: dict[str, int]) -> None:
        """Create the table with its indexes, or validate it when it already exists."""
        if self.table_exists():
            logger.info("SingleStore table '%s' already exists; validating it", self.table_name)
            self.validate_existing_table(dimension_mapping=dimension_mapping)
            return

        sql = self.build_create_table_sql(dimension_mapping=dimension_mapping)
        logger.info("Creating SingleStore table '%s'", self.table_name)
        self.client.execute(sql=sql)
        logger.info("Created SingleStore table '%s'", self.table_name)

    def validate_existing_table(self, *, dimension_mapping: dict[str, int]) -> None:
        """Validate the existing table against the runtime columns, vector dimensions, and index metrics."""
        if not self.table_exists():
            raise DocpipeException(
                message=f"Table '{self.table_name}' does not exist in database '{self.database}'",
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

        existing = self._existing_columns()
        errors: list[str] = []

        for name in self._required_scalar_columns(dimension_mapping=dimension_mapping):
            if name.casefold() not in existing:
                errors.append(f"Column '{name}' is missing from table '{self.table_name}'")

        create_table_sql = self._show_create_table() if dimension_mapping else ""
        for feature, expected_dimension in dimension_mapping.items():
            column = self.vector_column(feature)
            column_type = existing.get(column.casefold())
            if column_type is None:
                errors.append(f"Vector column '{column}' is missing from table '{self.table_name}'")
                continue
            actual_dimension = self.parse_vector_dimension(column_type=column_type)
            if actual_dimension is None:
                errors.append(f"Column '{column}' has type '{column_type}', but a VECTOR column is required")
                continue
            if actual_dimension != expected_dimension:
                errors.append(
                    f"Vector dimension mismatch for '{column}': table has dimension {actual_dimension}, "
                    f"but runtime embedding has dimension {expected_dimension}"
                )
            actual_metric = self.parse_vector_index_metric(create_table_sql=create_table_sql, column_name=column)
            if actual_metric is None:
                logger.warning(
                    "Column '%s' of table '%s' has no vector index; similarity search will not use an index",
                    column,
                    self.table_name,
                )
            elif actual_metric != self.distance_metric:
                errors.append(
                    f"Existing vector index distance metric {actual_metric} on '{column}' does not match "
                    f"the configured distance_metric {self.distance_metric}"
                )

        if errors:
            raise DocpipeException(
                message="\n".join(errors),
                status_code=400,
                error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
            )

    def _existing_columns(self) -> dict[str, str]:
        """Return the table's columns as {casefolded column name: column type}."""
        rows = self.client.fetch_all(
            sql=(
                "SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s"
            ),
            params=[self.database, self.table_name],
        )
        return {str(name).casefold(): str(column_type) for name, column_type in rows}

    def _show_create_table(self) -> str:
        """Return the table's CREATE TABLE text, which carries the vector index options."""
        rows = self.client.fetch_all(
            sql=f"SHOW CREATE TABLE {quote_identifier(self.database)}.{quote_identifier(self.table_name)}"
        )
        return str(rows[0][1]) if rows and len(rows[0]) > 1 else ""

    def _content_columns(self) -> list[str]:
        """Return the mapped columns that hold document text, in mapping order without duplicates."""
        columns: list[str] = []
        for feature_name, column_name in feature_mapping_items(self.feature_mappings):
            if (
                self.is_content_mapping(feature_name=feature_name, column_name=column_name, doc_column=self.doc_column)
                and column_name.casefold() != _PK
                and column_name not in columns
            ):
                columns.append(column_name)
        return columns

    def _required_scalar_columns(self, *, dimension_mapping: dict[str, int]) -> list[str]:
        """Return every non-vector column the table must contain."""
        return [
            _PK,
            DOCUMENT_ID_COLUMN,
            DOCUMENT_NAME_COLUMN,
            *self._scalar_columns(dimension_mapping=dimension_mapping),
        ]

    def _scalar_columns(self, *, dimension_mapping: dict[str, int]) -> dict[str, str]:
        """Return {column name: SQL type} for mapped scalar features, excluding pk, identity, and vector columns."""
        vector_columns = {self.vector_column(feature).casefold() for feature in dimension_mapping}
        columns: dict[str, str] = {}
        taken = {name.casefold() for name in IDENTITY_COLUMNS} | vector_columns
        for feature_name, column_name in feature_mapping_items(self.feature_mappings):
            if not feature_name.strip() or not column_name:
                continue
            if feature_name == _SPARSE_FEATURE or feature_name in dimension_mapping:
                continue
            if column_name.casefold() in taken:
                continue
            feature_meta = self.available_features.get(feature_name, {})
            feature_type = feature_meta.get("type", "text") if isinstance(feature_meta, dict) else "text"
            columns[column_name] = self.map_feature_type(
                feature_name=feature_name,
                column_name=column_name,
                feature_type=feature_type,
                doc_column=self.doc_column,
            )
            taken.add(column_name.casefold())
        return columns
