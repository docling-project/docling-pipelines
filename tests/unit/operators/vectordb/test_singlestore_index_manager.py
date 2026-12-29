# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for SingleStoreIndexManager with the client mocked."""

import re
from unittest.mock import MagicMock

import pytest

from docpipe.core.operators.vectordb.adapters.outbound.singlestore.index_manager import (
    SingleStoreIndexManager,
    index_name,
    quote_identifier,
    validate_column_names,
    validate_primary_key_mapping,
)
from docpipe.exceptions.docpipe_exceptions import DocpipeException

MAPPINGS = [
    {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
    {"feature_name": "id", "mapped_column_name": "document_id"},
    {"feature_name": "name", "mapped_column_name": "document_name"},
    {"feature_name": "content", "mapped_column_name": "text"},
    {"feature_name": "page_count", "mapped_column_name": "pages"},
    {"feature_name": "meta", "mapped_column_name": "metadata"},
    {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
]
FEATURES = {
    "page_count": {"type": "integer"},
    "meta": {"type": "object"},
    "embeddings": {"type": "vector"},
}


def _manager(*, client: MagicMock | None = None, **overrides: object) -> SingleStoreIndexManager:
    """Build an index manager over a mocked client."""
    kwargs: dict[str, object] = {
        "client": client or MagicMock(),
        "database": "docs",
        "table_name": "chunks",
        "feature_mappings": MAPPINGS,
        "available_features": FEATURES,
    }
    kwargs.update(overrides)
    return SingleStoreIndexManager(**kwargs)  # type: ignore[arg-type]


def _client(*, exists: bool = True, columns: list[tuple[str, str]] | None = None, create_sql: str = "") -> MagicMock:
    """Build a client mock answering the information_schema and SHOW CREATE TABLE queries."""
    client = MagicMock()

    def fetch_all(*, sql: str, params: list | None = None) -> list[tuple]:
        if "information_schema.TABLES" in sql:
            return [(1,)] if exists else []
        if "information_schema.COLUMNS" in sql:
            return columns or []
        if sql.startswith("SHOW CREATE TABLE"):
            return [("chunks", create_sql)]
        raise AssertionError(sql)

    client.fetch_all.side_effect = fetch_all
    return client


GOOD_COLUMNS = [
    ("pk", "varchar(255)"),
    ("document_id", "varchar(255)"),
    ("document_name", "varchar(255)"),
    ("text", "longtext"),
    ("pages", "bigint(20)"),
    ("metadata", "JSON"),
    ("vector_embeddings", "vector(384, F32)"),
]
GOOD_CREATE_SQL = (
    "CREATE TABLE `chunks` (... VECTOR INDEX `idx_vector_embeddings` (`vector_embeddings`) "
    'INDEX_OPTIONS \'{"index_type":"HNSW_FLAT","metric_type":"DOT_PRODUCT"}\')'
)


class TestCreateTableSql:
    """DDL generation."""

    def test_columns_keys_and_vector_index(self) -> None:
        """The DDL carries the identity columns, mapped columns, vector column, and indexes."""
        sql = _manager().build_create_table_sql(dimension_mapping={"embeddings": 384})
        assert sql.startswith("CREATE TABLE IF NOT EXISTS `chunks`")
        assert "`pk` VARCHAR(255) NOT NULL" in sql
        assert "`document_id` VARCHAR(255) NOT NULL" in sql
        assert "`document_name` VARCHAR(255) NULL" in sql
        assert "`text` LONGTEXT NULL" in sql
        assert "`pages` BIGINT NULL" in sql
        assert "`metadata` JSON NULL" in sql
        assert "`vector_embeddings` VECTOR(384, F32) NOT NULL" in sql
        assert "PRIMARY KEY (`pk`)" in sql
        assert "KEY (`document_id`)" in sql
        assert (
            "VECTOR INDEX `idx_vector_embeddings` (`vector_embeddings`) "
            'INDEX_OPTIONS \'{"index_type": "HNSW_FLAT", "metric_type": "DOT_PRODUCT"}\''
        ) in sql
        assert "FULLTEXT" not in sql

    def test_identity_and_pk_columns_are_declared_once(self) -> None:
        """Default mappings of pk and identity features do not duplicate columns."""
        sql = _manager().build_create_table_sql(dimension_mapping={"embeddings": 384})
        assert sql.count("`pk` ") == 1
        assert sql.count("`document_id` ") == 1
        assert sql.count("`document_name` ") == 1

    def test_index_type_and_metric_are_configurable(self) -> None:
        """The configured index type and metric reach INDEX_OPTIONS."""
        manager = _manager(index_type="ivf_flat", distance_metric="euclidean_distance")
        sql = manager.build_create_table_sql(dimension_mapping={"embeddings": 8})
        assert '"index_type": "IVF_FLAT"' in sql
        assert '"metric_type": "EUCLIDEAN_DISTANCE"' in sql

    def test_sparse_adds_fulltext_index_on_content(self) -> None:
        """add_sparse_vector creates a version 2 full-text index on the content column."""
        sql = _manager(add_sparse_vector=True).build_create_table_sql(dimension_mapping={"embeddings": 384})
        assert "FULLTEXT USING VERSION 2 `ft_text` (`text`)" in sql

    def test_sparse_feature_gets_no_column(self) -> None:
        """The sparse vector feature is never stored."""
        mappings = [*MAPPINGS, {"feature_name": "sparse_embeddings", "mapped_column_name": "sparse_col"}]
        sql = _manager(feature_mappings=mappings).build_create_table_sql(dimension_mapping={"embeddings": 384})
        assert "sparse_col" not in sql

    def test_multiple_vector_features_get_their_own_columns_and_indexes(self) -> None:
        """Each dense vector feature maps to its own VECTOR column and index."""
        mappings = [
            *MAPPINGS,
            {"feature_name": "embeddings_2", "mapped_column_name": "vec2"},
        ]
        sql = _manager(feature_mappings=mappings).build_create_table_sql(
            dimension_mapping={"embeddings": 384, "embeddings_2": 768}
        )
        assert "`vector_embeddings` VECTOR(384, F32)" in sql
        assert "`vec2` VECTOR(768, F32)" in sql
        assert "`idx_vec2`" in sql

    @pytest.mark.parametrize(
        ("feature_type", "expected"),
        [("integer", "BIGINT"), ("float", "DOUBLE"), ("boolean", "BOOLEAN"), ("object", "JSON"), ("text", "LONGTEXT")],
    )
    def test_type_mapping(self, *, feature_type: str, expected: str) -> None:
        """Feature types map to SingleStore SQL types."""
        assert (
            SingleStoreIndexManager.map_feature_type(feature_name="x", column_name="x", feature_type=feature_type)
            == expected
        )

    def test_identity_and_content_types(self) -> None:
        """Identity columns are VARCHAR(255) and content is LONGTEXT."""
        assert (
            SingleStoreIndexManager.map_feature_type(feature_name="name", column_name="file", feature_type="text")
            == "VARCHAR(255)"
        )
        assert (
            SingleStoreIndexManager.map_feature_type(feature_name="content", column_name="body", feature_type="text")
            == "LONGTEXT"
        )


class TestCreateTable:
    """Table creation flow."""

    def test_creates_table_when_missing(self) -> None:
        """A missing table is created with one CREATE TABLE statement."""
        client = _client(exists=False)
        _manager(client=client).create_table(dimension_mapping={"embeddings": 384})
        client.execute.assert_called_once()
        assert client.execute.call_args.kwargs["sql"].startswith("CREATE TABLE IF NOT EXISTS")

    def test_validates_instead_of_creating_when_present(self) -> None:
        """An existing table is validated and not recreated."""
        client = _client(exists=True, columns=GOOD_COLUMNS, create_sql=GOOD_CREATE_SQL)
        _manager(client=client).create_table(dimension_mapping={"embeddings": 384})
        client.execute.assert_not_called()


class TestValidateExistingTable:
    """Existing table validation."""

    def test_matching_table_is_accepted(self) -> None:
        """A table with the right columns, dimension, and metric validates."""
        client = _client(columns=GOOD_COLUMNS, create_sql=GOOD_CREATE_SQL)
        _manager(client=client).validate_existing_table(dimension_mapping={"embeddings": 384})

    def test_missing_table_is_rejected(self) -> None:
        """Validating a table that does not exist is a configuration error."""
        with pytest.raises(DocpipeException) as exc_info:
            _manager(client=_client(exists=False)).validate_existing_table(dimension_mapping={"embeddings": 384})
        assert "does not exist" in str(exc_info.value)

    def test_dimension_mismatch_is_rejected(self) -> None:
        """A table dimension differing from the runtime vectors fails before any write."""
        columns = [(n, "vector(768, F32)" if n == "vector_embeddings" else t) for n, t in GOOD_COLUMNS]
        with pytest.raises(DocpipeException) as exc_info:
            _manager(client=_client(columns=columns, create_sql=GOOD_CREATE_SQL)).validate_existing_table(
                dimension_mapping={"embeddings": 384}
            )
        assert "dimension mismatch" in str(exc_info.value)
        assert "768" in str(exc_info.value)
        assert "384" in str(exc_info.value)

    def test_metric_mismatch_is_rejected(self) -> None:
        """An index with another metric than the configured one fails validation."""
        create_sql = GOOD_CREATE_SQL.replace("DOT_PRODUCT", "EUCLIDEAN_DISTANCE")
        with pytest.raises(DocpipeException) as exc_info:
            _manager(client=_client(columns=GOOD_COLUMNS, create_sql=create_sql)).validate_existing_table(
                dimension_mapping={"embeddings": 384}
            )
        assert "does not match" in str(exc_info.value)
        assert "EUCLIDEAN_DISTANCE" in str(exc_info.value)

    def test_non_vector_column_is_rejected(self) -> None:
        """The embeddings column must be a VECTOR type."""
        columns = [(n, "longtext" if n == "vector_embeddings" else t) for n, t in GOOD_COLUMNS]
        with pytest.raises(DocpipeException) as exc_info:
            _manager(client=_client(columns=columns, create_sql=GOOD_CREATE_SQL)).validate_existing_table(
                dimension_mapping={"embeddings": 384}
            )
        assert "VECTOR column is required" in str(exc_info.value)

    def test_missing_columns_are_all_reported(self) -> None:
        """Every missing column is named in one error."""
        columns = [(n, t) for n, t in GOOD_COLUMNS if n not in ("pages", "document_id")]
        with pytest.raises(DocpipeException) as exc_info:
            _manager(client=_client(columns=columns, create_sql=GOOD_CREATE_SQL)).validate_existing_table(
                dimension_mapping={"embeddings": 384}
            )
        message = str(exc_info.value)
        assert "'pages'" in message
        assert "'document_id'" in message

    def test_column_names_compare_case_insensitively(self) -> None:
        """SingleStore column names are case-insensitive."""
        columns = [(n.upper(), t) for n, t in GOOD_COLUMNS]
        _manager(client=_client(columns=columns, create_sql=GOOD_CREATE_SQL)).validate_existing_table(
            dimension_mapping={"embeddings": 384}
        )

    def test_sparse_only_run_skips_vector_checks(self) -> None:
        """Without vectors only scalar columns are checked."""
        columns = [(n, t) for n, t in GOOD_COLUMNS if n != "vector_embeddings"]
        mappings = [m for m in MAPPINGS if m["feature_name"] != "embeddings"]
        client = _client(columns=columns)
        _manager(client=client, feature_mappings=mappings).validate_existing_table(dimension_mapping={})
        assert not any(c.kwargs["sql"].startswith("SHOW") for c in client.fetch_all.call_args_list)


class TestParsing:
    """Parsing of information_schema and SHOW CREATE TABLE text."""

    @pytest.mark.parametrize(
        ("column_type", "expected"),
        [("vector(384, F32)", 384), ("VECTOR(4,F64)", 4), ("longtext", None), (None, None)],
    )
    def test_parse_vector_dimension(self, *, column_type: str | None, expected: int | None) -> None:
        """Only VECTOR types yield a dimension."""
        assert SingleStoreIndexManager.parse_vector_dimension(column_type=column_type) == expected

    def test_parse_metric(self) -> None:
        """The metric is read from the index options of the named column."""
        assert (
            SingleStoreIndexManager.parse_vector_index_metric(
                create_table_sql=GOOD_CREATE_SQL, column_name="vector_embeddings"
            )
            == "DOT_PRODUCT"
        )

    def test_parse_metric_defaults_without_options(self) -> None:
        """An index without options uses the SingleStore default metric."""
        sql = "CREATE TABLE t (VECTOR INDEX `i` (`v`), KEY (`a`))"
        assert SingleStoreIndexManager.parse_vector_index_metric(create_table_sql=sql, column_name="v") == "DOT_PRODUCT"

    def test_parse_metric_without_index(self) -> None:
        """A column without a vector index has no metric."""
        assert (
            SingleStoreIndexManager.parse_vector_index_metric(create_table_sql="CREATE TABLE t ()", column_name="v")
            is None
        )

    def test_parse_metric_picks_the_right_column(self) -> None:
        """With two vector indexes each column gets its own metric."""
        sql = (
            'VECTOR INDEX `a` (`v1`) INDEX_OPTIONS \'{"metric_type":"EUCLIDEAN_DISTANCE"}\', '
            'VECTOR INDEX `b` (`v2`) INDEX_OPTIONS \'{"metric_type":"DOT_PRODUCT"}\''
        )
        assert (
            SingleStoreIndexManager.parse_vector_index_metric(create_table_sql=sql, column_name="v1")
            == "EUCLIDEAN_DISTANCE"
        )
        assert (
            SingleStoreIndexManager.parse_vector_index_metric(create_table_sql=sql, column_name="v2") == "DOT_PRODUCT"
        )


class TestMappingValidation:
    """Column name and primary key validation."""

    @pytest.mark.parametrize("name", ["bad-name", "1col", "a b", "x`y", "a" * 65])
    def test_invalid_column_names_are_rejected(self, *, name: str) -> None:
        """Only plain identifiers may be quoted into SQL."""
        with pytest.raises(DocpipeException):
            validate_column_names(column_names=[name])

    def test_case_folded_duplicates_are_rejected(self) -> None:
        """Column names that differ only by case collide in SingleStore."""
        with pytest.raises(DocpipeException) as exc_info:
            validate_column_names(column_names=["Text", "text"])
        assert "Duplicate" in str(exc_info.value)

    def test_exact_duplicates_are_rejected(self) -> None:
        """Two features mapped to the same column are rejected, not silently merged."""
        with pytest.raises(DocpipeException) as exc_info:
            validate_column_names(column_names=["text", "text"])
        assert "Duplicate" in str(exc_info.value)

    def test_valid_names_are_accepted(self) -> None:
        """Ordinary identifiers pass."""
        validate_column_names(column_names=["text", "_meta", "vec_2"])

    def test_primary_feature_must_map_to_pk(self) -> None:
        """doc_id_hash must map to pk."""
        with pytest.raises(DocpipeException):
            validate_primary_key_mapping(feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "x"}])

    def test_other_feature_cannot_map_to_pk(self) -> None:
        """No other feature may map to pk."""
        with pytest.raises(DocpipeException):
            validate_primary_key_mapping(feature_mappings=[{"feature_name": "name", "mapped_column_name": "pk"}])

    def test_default_mappings_are_accepted(self) -> None:
        """The default mapping set is valid."""
        validate_primary_key_mapping(feature_mappings=MAPPINGS)

    def test_pk_mapping_is_case_insensitive(self) -> None:
        """PK comparison in primary key mapping validation is case-insensitive."""
        validate_primary_key_mapping(feature_mappings=[{"feature_name": "doc_id_hash", "mapped_column_name": "PK"}])
        with pytest.raises(DocpipeException) as exc_info:
            validate_primary_key_mapping(feature_mappings=[{"feature_name": "name", "mapped_column_name": "PK"}])
        assert "Only the primary feature" in str(exc_info.value)


class TestQuoteIdentifier:
    """Escaping of SQL identifiers."""

    def test_plain_identifier_is_quoted(self) -> None:
        assert quote_identifier("table_name") == "`table_name`"

    def test_embedded_backticks_are_escaped(self) -> None:
        assert quote_identifier("foo`bar") == "`foo``bar`"
        assert quote_identifier("a`b`c") == "`a``b``c`"


class TestCustomDocColumn:
    """Index manager support for custom doc_column."""

    def test_custom_doc_column_creates_fulltext_index(self) -> None:
        mappings = [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "id", "mapped_column_name": "document_id"},
            {"feature_name": "body", "mapped_column_name": "body"},
            {"feature_name": "embeddings", "mapped_column_name": "vector_embeddings"},
        ]
        manager = _manager(feature_mappings=mappings, doc_column="body", add_sparse_vector=True)
        sql = manager.build_create_table_sql(dimension_mapping={"embeddings": 384})
        assert "FULLTEXT USING VERSION 2 `ft_body` (`body`)" in sql
        assert "`body` LONGTEXT NULL" in sql

    def test_long_column_names_get_index_names_within_the_identifier_limit(self) -> None:
        """A 64-character column still yields vector and full-text index names of at most 64 characters."""
        column = "c" * 64
        mappings = [
            {"feature_name": "doc_id_hash", "mapped_column_name": "pk"},
            {"feature_name": "id", "mapped_column_name": "document_id"},
            {"feature_name": "content", "mapped_column_name": column},
            {"feature_name": "embeddings", "mapped_column_name": "v" * 64},
        ]
        manager = _manager(feature_mappings=mappings, add_sparse_vector=True)
        sql = manager.build_create_table_sql(dimension_mapping={"embeddings": 384})
        names = re.findall(r"(?:VECTOR INDEX|FULLTEXT USING VERSION 2) `([^`]+)`", sql)
        assert len(names) == 2
        assert all(len(name) <= 64 for name in names)
        assert index_name(prefix="idx_", column="v" * 64) == names[0]

    def test_short_index_name_is_prefix_plus_column(self) -> None:
        """A name within the limit is left unchanged."""
        assert index_name(prefix="idx_", column="vec") == "idx_vec"
