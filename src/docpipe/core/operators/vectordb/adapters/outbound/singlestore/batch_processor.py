# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""SingleStore Batch Processor for bulk upserts, deletions, and document queries."""

import json
from typing import Any

from docpipe.core.constants import OperatorConstants
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.client import (
    SingleStoreClient,
    redact_secrets,
)
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.config import IDENTIFIER_REGEX, MAX_IDENTIFIER_LENGTH
from docpipe.core.operators.vectordb.adapters.outbound.singlestore.index_manager import (
    DOCUMENT_ID_COLUMN,
    DOCUMENT_NAME_COLUMN,
    quote_identifier,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException
from docpipe.exceptions.error_codes import ErrorCode
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.operators.vectordb_utils import calculate_batch_size_bytes, feature_mapping_items

logger = get_logger()

_PK = OperatorConstants.VectorDB.DEFAULT_PRIMARY_KEY_FIELD
_SPARSE_FEATURE = OperatorConstants.Columns.SPARSE_EMBEDDINGS_COLUMN_DEFAULT

DEFAULT_BATCH_SIZE: int = 100
MAX_BATCH_SIZE_MB: int = 3
# Keys per IN (...) list, so a statement stays below the server's statement size limits.
IN_LIST_CHUNK_SIZE: int = 500
# Length of the VARCHAR columns that hold the chunk key, the document id and the document name.
MAX_KEY_LENGTH: int = 255
SERVER_UNAVAILABLE_STATUS: int = 503
NAME_FEATURES: tuple[str, ...] = ("name", "doc_name")
_JSON_FEATURE_TYPES = frozenset({"object", "nested", "json", "list", "array"})


class SingleStoreBatchProcessor:
    """Manages batch upsert, delete, count, and query operations for a SingleStore table."""

    def __init__(
        self,
        *,
        client: SingleStoreClient,
        table_name: str,
        batch_size: int = DEFAULT_BATCH_SIZE,
        available_features: dict[str, Any] | None = None,
        feature_mappings: list[dict[str, str]] | None = None,
        embeddings_column: str = OperatorConstants.Operators.EMBEDDINGS,
        doc_id_column: str = OperatorConstants.Columns.DOC_ID_HASH_DEFAULT,
        secrets: list[str] | None = None,
    ) -> None:
        self.client = client
        self.table_name = table_name
        self.batch_size = batch_size
        self.available_features = available_features or {}
        self.feature_mappings = feature_mappings or []
        self.embeddings_column = embeddings_column
        self.doc_id_column = doc_id_column
        self.secrets = [s for s in (secrets or []) if s]
        self._entries = self._writable_entries()
        self._columns = self._column_order()

    @staticmethod
    def _placeholders(count: int) -> str:
        """Return a comma-separated list of count parameter placeholders."""
        return ", ".join(["%s"] * count)

    @staticmethod
    def _chunks(*, items: list[str]) -> list[list[str]]:
        """Split items into lists of at most 500."""
        return [items[i : i + IN_LIST_CHUNK_SIZE] for i in range(0, len(items), IN_LIST_CHUNK_SIZE)]

    @staticmethod
    def _fit_key(value: str) -> str:
        """Cut value to the VARCHAR length of the document id and document name columns."""
        return value[:MAX_KEY_LENGTH]

    @staticmethod
    def _failed_item(*, chunk_pk: str, reason: str) -> dict[str, Any]:
        """Build a failed item in the shape the operator reads for every provider."""
        return {"index": {"_id": chunk_pk, "error": {"reason": reason}}}

    @staticmethod
    def _reject_constant(constant: str) -> None:
        """Reject NaN and Infinity, which Python parses but a JSON column does not accept."""
        raise ValueError(f"'{constant}' is not valid JSON")

    @staticmethod
    def _to_sql_value(*, value: Any, feature_type: str, feature_name: str) -> Any:
        """Convert a feature value to a parameter the driver can send for its column type."""
        if hasattr(value, "tolist"):
            value = value.tolist()
        if feature_type == "vector":
            if isinstance(value, list | tuple):
                return json.dumps([float(x) for x in value], allow_nan=False)
            raise TypeError(f"Feature '{feature_name}' must be a list of numbers to be stored as a vector")
        if feature_type in _JSON_FEATURE_TYPES:
            if isinstance(value, str):
                try:
                    json.loads(value, parse_constant=SingleStoreBatchProcessor._reject_constant)
                except ValueError:
                    return json.dumps(value)
                return value
            return json.dumps(value, default=str, allow_nan=False)
        if isinstance(value, dict | list | tuple):
            return json.dumps(value, default=str, allow_nan=False)
        if feature_type in ("text", "string", "keyword") and not isinstance(value, str):
            return str(value)
        return value

    @property
    def columns(self) -> list[str]:
        """Columns written for every row, primary key first."""
        return list(self._columns)

    def prepare_row(self, *, chunk_pk: str, row_data: dict[str, Any]) -> dict[str, Any]:
        """Build the column values of one chunk row.

        Identity columns default from the row (document id, then document hash, then the chunk key; document name)
        and an explicit mapping to the same column overrides the default. Columns without a value stay NULL.
        """
        values: dict[str, Any] = dict.fromkeys(self._columns)
        values[DOCUMENT_ID_COLUMN] = str(
            row_data.get(OperatorConstants.Misc.ID) or row_data.get(self.doc_id_column) or chunk_pk
        )
        for name_feature in NAME_FEATURES:
            if row_data.get(name_feature) is not None:
                values[DOCUMENT_NAME_COLUMN] = str(row_data[name_feature])
                break

        for feature_name, column_name, feature_type in self._entries:
            value = row_data.get(feature_name)
            if value is None or isinstance(value, bytes | bytearray):
                continue
            values[column_name] = self._to_sql_value(value=value, feature_type=feature_type, feature_name=feature_name)
        values[_PK] = chunk_pk
        for column in (DOCUMENT_ID_COLUMN, DOCUMENT_NAME_COLUMN):
            if isinstance(values[column], str):
                values[column] = self._fit_key(values[column])
        return values

    def create_batches(
        self, *, documents: list[tuple[str, dict[str, Any]]]
    ) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
        """Group prepared rows into batches limited by batch_size and a payload cap.

        A document whose values cannot be converted is left out of the batches and reported in the returned failed
        items, in the same shape as a write failure, so it does not fail the other documents.
        """
        batches: list[list[dict[str, Any]]] = []
        failed_items: list[dict[str, Any]] = []
        current: list[dict[str, Any]] = []
        current_size = 0
        max_size_bytes = MAX_BATCH_SIZE_MB * 1024 * 1024

        for chunk_pk, row_data in documents:
            try:
                row = self.prepare_row(chunk_pk=chunk_pk, row_data=row_data)
            except (ValueError, TypeError) as exc:
                reason = self._redact(f"{exc.__class__.__name__}: {exc}")
                logger.warning("Skipping chunk '%s' that cannot be prepared for SingleStore: %s", chunk_pk, reason)
                failed_items.append(self._failed_item(chunk_pk=chunk_pk, reason=reason))
                continue

            row_size = calculate_batch_size_bytes(documents=[row])
            if current and (len(current) >= self.batch_size or current_size + row_size > max_size_bytes):
                batches.append(current)
                current = []
                current_size = 0
            current.append(row)
            current_size += row_size

        if current:
            batches.append(current)
        logger.info("Created %d batches from %d documents", len(batches), len(documents))
        return batches, failed_items

    def process_batches(self, *, batches: list[list[dict[str, Any]]]) -> tuple[int, list[dict[str, Any]]]:
        """Upsert each batch with one multi-row statement; a failed batch is retried row by row.

        The row-by-row retry isolates the rows the server rejects, so one bad row fails only itself.
        """
        total_success = 0
        all_failed: list[dict[str, Any]] = []
        for index, batch in enumerate(batches):
            try:
                self.client.execute(sql=self._upsert_sql(row_count=len(batch)), params=self._flatten(rows=batch))
                total_success += len(batch)
                continue
            except DocpipeException as exc:
                logger.warning(
                    "SingleStore batch %d/%d failed; retrying row by row: %s",
                    index + 1,
                    len(batches),
                    self._redact(str(exc)),
                )
            for position, row in enumerate(batch):
                try:
                    self.client.execute(sql=self._upsert_sql(row_count=1), params=self._flatten(rows=[row]))
                    total_success += 1
                except DocpipeException as exc:
                    reason = self._redact(str(exc))
                    all_failed.append(self._failed_item(chunk_pk=row[_PK], reason=reason))
                    if exc.status_code == SERVER_UNAVAILABLE_STATUS:
                        # The server is unreachable: every further row would repeat a failing connect attempt.
                        all_failed.extend(
                            self._failed_item(chunk_pk=remaining[_PK], reason=reason)
                            for remaining in batch[position + 1 :]
                        )
                        break
        logger.info("SingleStore insert completed: %d succeeded, %d failed", total_success, len(all_failed))
        return total_success, all_failed

    def delete_documents_by_ids(self, *, chunk_pks: list[str]) -> tuple[int, int]:
        """Delete chunks by primary key, in statements of at most 500 keys."""
        if not chunk_pks:
            return 0, 0
        total_success = 0
        total_failed = 0
        table = quote_identifier(self.table_name)
        pk = quote_identifier(_PK)
        for chunk in self._chunks(items=chunk_pks):
            try:
                self.client.execute(
                    sql=f"DELETE FROM {table} WHERE {pk} IN ({self._placeholders(len(chunk))})",  # nosec B608 - identifiers are quoted via quote_identifier; values are bound parameters
                    params=chunk,
                )
                total_success += len(chunk)
            except DocpipeException as exc:
                logger.error("Error deleting chunk batch from SingleStore: %s", self._redact(str(exc)))
                total_failed += len(chunk)
        return total_success, total_failed

    def get_document_count(self) -> int:
        """Return the total number of rows in the table."""
        rows = self.client.fetch_all(sql=f"SELECT COUNT(*) FROM {quote_identifier(self.table_name)}")  # nosec B608 - identifiers are quoted via quote_identifier; values are bound parameters
        return int(rows[0][0]) if rows else 0

    def get_chunk_ids_for_documents(self, *, file_ids: list[str]) -> dict[str, list[str]]:
        """Return the chunk primary keys stored for each file id, looked up in batches of 500 ids."""
        chunk_ids: dict[str, list[str]] = {file_id: [] for file_id in file_ids}
        # Document ids are stored cut to the column length, so they are looked up cut and mapped back.
        stored_to_requested: dict[str, list[str]] = {}
        for file_id in file_ids:
            stored_to_requested.setdefault(self._fit_key(file_id), []).append(file_id)
        for chunk in self._chunks(items=list(stored_to_requested)):
            rows = self.client.fetch_all(
                sql=(
                    f"SELECT {quote_identifier(DOCUMENT_ID_COLUMN)}, {quote_identifier(_PK)} "  # nosec B608 - identifiers are quoted via quote_identifier; values are bound parameters
                    f"FROM {quote_identifier(self.table_name)} "
                    f"WHERE {quote_identifier(DOCUMENT_ID_COLUMN)} IN ({self._placeholders(len(chunk))})"
                ),
                params=chunk,
            )
            for document_id, chunk_pk in rows:
                for file_id in stored_to_requested.get(str(document_id), [str(document_id)]):
                    chunk_ids.setdefault(file_id, []).append(str(chunk_pk))
        return chunk_ids

    def query_by_doc_names(self, *, doc_names: list[str], fields: list[str] | None = None) -> list[dict[str, Any]]:
        """Return the requested fields of every row whose document name matches, looked up in batches of 500 names."""
        if not doc_names:
            return []
        vector_columns = self._vector_columns()
        selected = fields if fields is not None else [c for c in self._columns if c not in vector_columns]
        for field in selected:
            if len(field) > MAX_IDENTIFIER_LENGTH or not IDENTIFIER_REGEX.match(field):
                raise DocpipeException(
                    message=f"Field name '{field}' is not a valid column name",
                    status_code=400,
                    error_code=ErrorCode.OPERATOR_CONFIGURATION_INVALID,
                )
        name_column = quote_identifier(self._name_column())
        select_list = ", ".join(quote_identifier(field) for field in selected)
        results: list[dict[str, Any]] = []
        for chunk in self._chunks(items=[self._fit_key(name) for name in doc_names]):
            rows = self.client.fetch_all(
                sql=(
                    f"SELECT {select_list} FROM {quote_identifier(self.table_name)} "  # nosec B608 - identifiers are quoted via quote_identifier; values are bound parameters
                    f"WHERE {name_column} IN ({self._placeholders(len(chunk))})"
                ),
                params=chunk,
            )
            results.extend(dict(zip(selected, row, strict=True)) for row in rows)
        return results

    def _writable_entries(self) -> list[tuple[str, str, str]]:
        """Return (feature, column, feature type) for each mapping that is written to a column."""
        identity_map = {
            _PK.casefold(): _PK,
            DOCUMENT_ID_COLUMN.casefold(): DOCUMENT_ID_COLUMN,
            DOCUMENT_NAME_COLUMN.casefold(): DOCUMENT_NAME_COLUMN,
        }
        entries: list[tuple[str, str, str]] = []
        for feature_name, column_name in feature_mapping_items(self.feature_mappings):
            if not feature_name.strip() or not column_name or feature_name == _SPARSE_FEATURE:
                continue
            canonical_col = identity_map.get(column_name.casefold(), column_name)
            if canonical_col == _PK:
                continue
            feature_config = self.available_features.get(feature_name, {})
            if not isinstance(feature_config, dict):
                feature_config = {}
            if not feature_config.get(OperatorConstants.Config.AVAILABLE_FOR_VECTOR_DB, True):
                continue
            feature_type = str(feature_config.get("type", "text"))
            if feature_name == self.embeddings_column:
                feature_type = "vector"
            entries.append((feature_name, canonical_col, feature_type))
        return entries

    def _column_order(self) -> list[str]:
        """Return the written columns: pk, identity columns, then the mapped columns without duplicates."""
        columns = [_PK, DOCUMENT_ID_COLUMN, DOCUMENT_NAME_COLUMN]
        seen = {name.casefold() for name in columns}
        for _, column_name, _ in self._entries:
            if column_name.casefold() not in seen:
                columns.append(column_name)
                seen.add(column_name.casefold())
        return columns

    def _vector_columns(self) -> set[str]:
        """Return the columns that hold dense vectors."""
        return {column for _, column, feature_type in self._entries if feature_type == "vector"}

    def _name_column(self) -> str:
        """Return the column mapped to the document name, independent of mapping order."""
        mapped = {feature: column for feature, column, _ in self._entries}
        for feature in NAME_FEATURES:
            if mapped.get(feature):
                return mapped[feature]
        return DOCUMENT_NAME_COLUMN

    def _upsert_sql(self, *, row_count: int) -> str:
        """Build a multi-row INSERT ... ON DUPLICATE KEY UPDATE statement for row_count rows."""
        column_list = ", ".join(quote_identifier(column) for column in self._columns)
        row_placeholder = f"({self._placeholders(len(self._columns))})"
        updates = ", ".join(
            f"{quote_identifier(column)} = VALUES({quote_identifier(column)})"
            for column in self._columns
            if column != _PK
        )
        return (
            f"INSERT INTO {quote_identifier(self.table_name)} ({column_list}) "  # nosec B608 - identifiers are quoted via quote_identifier; values are bound parameters
            f"VALUES {', '.join([row_placeholder] * row_count)} "
            f"ON DUPLICATE KEY UPDATE {updates}"
        )

    def _flatten(self, *, rows: list[dict[str, Any]]) -> list[Any]:
        """Return the statement parameters of rows in column order."""
        return [row[column] for row in rows for column in self._columns]

    def _redact(self, text: str) -> str:
        """Redact secrets from error messages."""
        return redact_secrets(text=text, secrets=self.secrets)
