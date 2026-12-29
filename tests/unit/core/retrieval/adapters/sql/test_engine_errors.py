# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for turning DuckDB errors into categories."""

from unittest.mock import MagicMock

import duckdb
import pytest

from docpipe.core.retrieval.adapters.sql import engine_errors
from docpipe.core.retrieval.adapters.sql.engine_errors import classify, log_failure
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory
from docpipe.utils.duckdb import DuckDBLockTimeoutError

_SECRETS = r"'Acme Ltd' in /srv/data/sets.duckdb and C:\data\sets.duckdb"


@pytest.mark.parametrize(
    ("sql", "category"),
    [
        ("SELEC 1", SqlErrorCategory.SYNTAX_ERROR),
        ("SELECT id, name FROM t GROUP BY id", SqlErrorCategory.SYNTAX_ERROR),
        ("SELECT nope FROM t", SqlErrorCategory.MISSING_COLUMN),
        ("SELECT x.id FROM t", SqlErrorCategory.MISSING_COLUMN),
        ("SELECT t.nope FROM t", SqlErrorCategory.MISSING_COLUMN),
        ("SELECT sum(name) FROM t", SqlErrorCategory.TYPE_MISMATCH),
        ("SELECT name + 1 FROM t", SqlErrorCategory.TYPE_MISMATCH),
        ("SELECT name::INT FROM t", SqlErrorCategory.TYPE_MISMATCH),
        ("SELECT made_up(id) FROM t", SqlErrorCategory.FAILED),
        ("SELECT 9223372036854775807::BIGINT + 1::BIGINT", SqlErrorCategory.FAILED),
    ],
)
def test_errors_of_the_installed_duckdb(sql: str, category: SqlErrorCategory) -> None:
    connection = duckdb.connect()
    connection.execute("CREATE TABLE t AS SELECT 1 AS id, 'Acme' AS name")

    with pytest.raises(duckdb.Error) as error:
        connection.execute(sql).fetchall()

    assert classify(error=error.value) is category


@pytest.mark.parametrize(
    ("error", "category"),
    [
        (duckdb.IOException(_SECRETS), SqlErrorCategory.UNAVAILABLE),
        (duckdb.InterruptException("Interrupted!"), SqlErrorCategory.CANCELLED),
        (DuckDBLockTimeoutError(), SqlErrorCategory.LOCK_TIMEOUT),
        (SqlQueryError(category=SqlErrorCategory.CANCELLED), SqlErrorCategory.CANCELLED),
        (duckdb.OutOfMemoryException(_SECRETS), SqlErrorCategory.FAILED),
        (ValueError(_SECRETS), SqlErrorCategory.FAILED),
    ],
)
def test_other_errors(error: Exception, category: SqlErrorCategory) -> None:
    result = classify(error=error)

    assert result is category
    assert not any(secret in repr(vars(SqlQueryError(category=result))) for secret in ("Acme", "srv", "C:"))


def test_record_holds_only_the_category_and_the_class(monkeypatch: pytest.MonkeyPatch) -> None:
    logger = MagicMock()
    monkeypatch.setattr(engine_errors, "logger", logger)

    log_failure(error=SqlQueryError(category=SqlErrorCategory.TYPE_MISMATCH, error_type="ConversionException"))

    [call] = logger.mock_calls
    message, *arguments = call.args[1:]
    assert message % tuple(arguments) == "A document set query failed: type_mismatch (ConversionException)"
    assert call.kwargs == {}
