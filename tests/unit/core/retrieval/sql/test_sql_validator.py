# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the check that a generated statement passes before it runs."""

import logging
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from docpipe.core.retrieval.application.sql_validator import SqlRejectedError, SqlRule, SqlValidator
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.sql import SqlErrorCategory

_CORPUS: dict[str, Any] = yaml.safe_load((Path(__file__).parent / "golden_corpus.yaml").read_text())
_REJECTED = [(rule, sql) for rule, statements in _CORPUS["rejected"].items() for sql in statements]


def _validate(sql: str, *, allowed_table: str = "invoices") -> str:
    return SqlValidator.validate(sql=sql, allowed_tables=[allowed_table]).text


@pytest.fixture(scope="module")
def database() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute(
        "CREATE TABLE invoices (id VARCHAR, entity_vendor VARCHAR, entity_currency VARCHAR, entity_total VARCHAR,"
        ' amount DOUBLE, due DATE, "user" VARCHAR)'
    )
    connection.execute(
        "INSERT INTO invoices VALUES ('a', 'Acme', 'EUR', '1,200.50', 1200.5, '2024-01-31', 'x'),"
        " ('b', 'Beta', 'USD', '80', 80, '2099-02-01', 'y')"
    )
    return connection


@pytest.mark.parametrize("sql", _CORPUS["accepted"])
def test_accepted_statement_returns_the_same_rows_as_written(database: duckdb.DuckDBPyConnection, sql: str) -> None:
    expected = database.execute(sql).fetchall()
    assert sorted(database.execute(_validate(sql)).fetchall(), key=str) == sorted(expected, key=str)


@pytest.mark.parametrize(("rule", "sql"), _REJECTED)
def test_rejected_statement_breaks_its_rule(rule: str, sql: str) -> None:
    with pytest.raises(SqlRejectedError) as error:
        _validate(sql)

    assert error.value.rule == rule
    assert error.value.category is SqlErrorCategory.REJECTED


def test_every_rule_has_a_rejected_statement() -> None:
    assert {rule for rule, statements in _CORPUS["rejected"].items() if statements} == set(SqlRule)


def test_statement_is_written_from_the_tree() -> None:
    text = _validate("select /* */ Id from Invoices -- */ ; DROP TABLE invoices")

    assert text == "SELECT Id FROM Invoices"


def test_name_of_the_target_table_is_compared_without_regard_to_case() -> None:
    assert _validate("SELECT * FROM invoices", allowed_table="Invoices") == "SELECT * FROM invoices"


@pytest.mark.parametrize("sql", ["SELECT * FROM", "SELECT (1 FROM invoices", "SELECT 'open FROM invoices"])
def test_broken_sql_is_a_syntax_error_that_quotes_nothing(sql: str) -> None:
    with pytest.raises(SqlQueryError) as error:
        _validate(sql)

    assert error.value.category is SqlErrorCategory.SYNTAX_ERROR
    assert "invoices" not in str(error.value)


def test_very_deep_nesting_is_rejected() -> None:
    with pytest.raises(SqlRejectedError):
        _validate("SELECT " + "(" * 5000 + "1" + ")" * 5000)


def test_parser_logs_no_statement(caplog: pytest.LogCaptureFixture) -> None:
    """sqlglot logs the text of statements it does not analyse, and the text can repeat the question."""
    with caplog.at_level(logging.DEBUG), pytest.raises(SqlRejectedError):
        _validate("SELECT 1; CALL purple_giraffe()")

    assert caplog.records == []


class TestSeveralTables:
    _TABLES = ("invoices", "Contracts", "payroll")

    def _read(self, sql: str) -> frozenset[str]:
        return SqlValidator.validate(sql=sql, allowed_tables=self._TABLES).tables

    @pytest.mark.parametrize(
        ("sql", "tables"),
        [
            ("SELECT * FROM invoices", {"invoices"}),
            ("SELECT * FROM Invoices i JOIN CONTRACTS c ON i.ref = c.id", {"invoices", "contracts"}),
            ("SELECT id FROM invoices WHERE id IN (SELECT id FROM payroll)", {"invoices", "payroll"}),
            ("WITH c AS (SELECT * FROM contracts) SELECT * FROM c", {"contracts"}),
            ("SELECT id FROM invoices UNION SELECT id FROM contracts", {"invoices", "contracts"}),
            ("SELECT 1", set()),
            ('WITH "ÄRZTe" AS (SELECT * FROM invoices) SELECT * FROM "ÄrztE"', {"invoices"}),
        ],
    )
    def test_names_the_tables_that_are_read(self, sql: str, tables: set[str]) -> None:
        assert self._read(sql) == tables

    @pytest.mark.parametrize(
        ("sql", "rule"),
        [
            ("SELECT * FROM invoices JOIN salaries ON true", SqlRule.OTHER_TABLE),
            ("WITH contracts AS (SELECT * FROM invoices) SELECT * FROM contracts", SqlRule.SHADOWED_TABLE),
            ("SELECT * FROM invoices, main.contracts", SqlRule.QUALIFIED_NAME),
        ],
    )
    def test_rules_hold_for_each_table(self, sql: str, rule: SqlRule) -> None:
        with pytest.raises(SqlRejectedError) as error:
            self._read(sql)

        assert error.value.rule is rule
