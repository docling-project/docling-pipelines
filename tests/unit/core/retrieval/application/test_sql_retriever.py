# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for writing, running and correcting a query."""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import duckdb
import pytest

from docpipe.core.retrieval.adapters.sql.duckdb_sql_engine import DuckDBSqlEngine
from docpipe.core.retrieval.application import sql_retriever
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.domain.exceptions import SqlQueryError
from docpipe.core.retrieval.domain.models.query import Hit, NoteCode, ResultItem, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import (
    SqlColumn,
    SqlErrorCategory,
    SqlOutcome,
    SqlRows,
    SqlTableTarget,
)
from docpipe.core.retrieval.factories.config import RetrievalConfig, SynthesisConfig
from docpipe.utils.duckdb import connection_manager

_TARGET = SqlTableTarget(document_set_id="set", document_set_name="Invoices 2024", table_name="invoices")
_COLUMNS = [SqlColumn(name="id", type="VARCHAR"), SqlColumn(name="total", type="VARCHAR")]
_ROWS = SqlRows(columns=["id"], rows=[["a"]], truncated=False)
_SQL = "SELECT id FROM invoices"
_QUESTION = "purple giraffe"


class _Setup:
    """A retriever with the real validator, and stubs for the attachment, the engine and the model."""

    def __init__(self, *replies: str, outcomes: list[Any] | None = None, max_retries: int = 2) -> None:
        self.source = MagicMock(**{"target_for.return_value": _TARGET})
        self.engine = MagicMock(describe=AsyncMock(return_value=_COLUMNS))
        self.engine.execute = AsyncMock(side_effect=outcomes or [_ROWS])
        self.model = MagicMock(chat=AsyncMock(side_effect=list(replies)))
        self.config = RetrievalConfig.model_validate({"sql": {"max_retries": max_retries}})

    def query(self, *, correlatable: bool = False) -> SqlOutcome:
        retriever = SqlRetriever(source=self.source, engine=self.engine, model=self.model, config=self.config)
        return asyncio.run(retriever.query(document_set_id="set", question=_QUESTION, correlatable=correlatable))

    def prompt(self, number: int = 0) -> tuple[str, dict[str, Any]]:
        """Return the instructions and the content of a call to the model."""
        [system, user] = self.model.chat.call_args_list[number].kwargs["messages"]
        assert (system["role"], user["role"]) == ("system", "user")
        return system["content"], json.loads(user["content"])


def _error(category: SqlErrorCategory) -> SqlQueryError:
    return SqlQueryError(category=category)


def test_rows_are_returned_with_the_statement_that_ran() -> None:
    setup = _Setup("select ID from Invoices -- comment")

    assert setup.query() == SqlOutcome(
        result=SqlResultItem(
            document_set_ids=["set"], statement="SELECT ID FROM Invoices", columns=["id"], rows=[["a"]]
        )
    )
    assert setup.engine.execute.call_args.kwargs["sql"].text == "SELECT ID FROM Invoices"
    assert setup.engine.execute.call_args.kwargs["sql"].tables == {"invoices"}


@pytest.mark.parametrize(
    "reply", [f"```sql\n{_SQL}\n```", f"```\n{_SQL}\n```", f"Here it is:\n```SQL\n{_SQL};\n```\nDone.", f"\n{_SQL} ;"]
)
def test_sql_is_taken_out_of_the_reply(reply: str) -> None:
    setup = _Setup(reply)

    outcome = setup.query()

    assert outcome.result is not None
    assert outcome.result.statement == _SQL


def test_dropped_rows_are_noted() -> None:
    outcome = _Setup(_SQL, outcomes=[SqlRows(columns=["id"], rows=[["a"]], truncated=True)]).query()

    assert outcome.note is NoteCode.SQL_ROWS_TRUNCATED
    assert outcome.result is not None
    assert outcome.result.truncated


class TestPrompt:
    def test_holds_the_schema_and_nothing_else(self) -> None:
        setup = _Setup(_SQL)
        setup.query()

        _, content = setup.prompt()

        assert content == {
            "question": _QUESTION,
            "document_set": "Invoices 2024",
            "table": "invoices",
            "columns": [{"name": "id", "type": "VARCHAR"}, {"name": "total", "type": "VARCHAR"}],
        }

    def test_gives_the_description_of_a_column(self) -> None:
        setup = _Setup(_SQL)
        setup.engine.describe.return_value = [SqlColumn(name="id", type="VARCHAR", description="Identifies it.")]
        setup.query()

        assert setup.prompt()[1]["columns"] == [{"name": "id", "type": "VARCHAR", "description": "Identifies it."}]

    def test_lists_at_most_200_columns(self) -> None:
        setup = _Setup(_SQL)
        setup.engine.describe.return_value = [SqlColumn(name=f"c{i}", type="VARCHAR") for i in range(203)]
        setup.query()

        _, content = setup.prompt()

        assert len(content["columns"]) == 200
        assert content["columns_left_out"] == 3

    @pytest.mark.parametrize("correlatable", [True, False])
    def test_asks_for_the_id_only_when_it_can_be_joined(self, correlatable: bool) -> None:
        setup = _Setup("SELECT nope FROM invoices", _SQL, outcomes=[_error(SqlErrorCategory.MISSING_COLUMN), _ROWS])
        setup.query(correlatable=correlatable)

        assert ["must include the id column" in setup.prompt(number)[0] for number in (0, 1)] == [correlatable] * 2

    def test_explains_numbers_stored_as_text(self) -> None:
        setup = _Setup(_SQL)
        setup.query()

        assert "TRY_CAST(REPLACE(total, ',', '') AS DOUBLE)" in setup.prompt()[0]


class TestCorrection:
    @pytest.mark.parametrize(
        "category", [SqlErrorCategory.SYNTAX_ERROR, SqlErrorCategory.MISSING_COLUMN, SqlErrorCategory.TYPE_MISMATCH]
    )
    def test_corrected_statement_is_run(self, category: SqlErrorCategory) -> None:
        first = "SELECT nope FROM invoices"
        setup = _Setup(first, _SQL, outcomes=[_error(category), _ROWS])

        outcome = setup.query()

        assert outcome.note is None
        assert outcome.result is not None
        _, content = setup.prompt(1)
        assert content == {
            "error": category.value,
            "statement": first,
            "columns": [{"name": "id", "type": "VARCHAR"}, {"name": "total", "type": "VARCHAR"}],
        }

    def test_statement_that_does_not_parse_is_corrected(self) -> None:
        setup = _Setup("SELECT FROM WHERE", _SQL)

        assert setup.query().result is not None
        assert setup.prompt(1)[1]["error"] == "syntax_error"

    @pytest.mark.parametrize("max_retries", [0, 2])
    def test_model_is_not_asked_after_the_last_attempt(self, max_retries: int) -> None:
        attempts = max_retries + 1
        setup = _Setup(
            *[_SQL] * (attempts + 1),
            outcomes=[_error(SqlErrorCategory.TYPE_MISMATCH)] * (attempts + 1),
            max_retries=max_retries,
        )

        assert setup.query() == SqlOutcome(note=NoteCode.SQL_FAILED)
        assert setup.engine.execute.await_count == attempts
        assert setup.model.chat.await_count == attempts

    @pytest.mark.parametrize(
        ("category", "note"),
        [
            (SqlErrorCategory.TIMEOUT, NoteCode.SQL_TIMEOUT),
            (SqlErrorCategory.CANCELLED, NoteCode.SQL_TIMEOUT),
            (SqlErrorCategory.LOCK_TIMEOUT, NoteCode.SQL_UNAVAILABLE),
            (SqlErrorCategory.UNAVAILABLE, NoteCode.SQL_UNAVAILABLE),
            (SqlErrorCategory.FAILED, NoteCode.SQL_FAILED),
        ],
    )
    def test_other_errors_are_final(self, category: SqlErrorCategory, note: NoteCode) -> None:
        setup = _Setup(_SQL, _SQL, outcomes=[_error(category), _ROWS])

        assert setup.query() == SqlOutcome(note=note)
        assert setup.model.chat.await_count == 1

    def test_rejected_statement_is_neither_run_nor_corrected(self) -> None:
        setup = _Setup("SELECT * FROM payroll", _SQL)

        assert setup.query() == SqlOutcome(note=NoteCode.SQL_REJECTED)
        setup.engine.execute.assert_not_called()
        assert setup.model.chat.await_count == 1


class TestEmptyResult:
    _EMPTY = SqlRows(columns=["id"], rows=[], truncated=False)
    _WRONG = "SELECT id FROM invoices WHERE buyer = 'Acme'"

    @pytest.mark.parametrize("rows", [[], [[None]], [[0]], [[None, 0]]])
    def test_corrected_filter_replaces_the_empty_result(self, rows: list[list[Any]]) -> None:
        empty = SqlRows(columns=["id"], rows=rows, truncated=False)
        setup = _Setup(self._WRONG, _SQL, outcomes=[empty, _ROWS])

        outcome = setup.query()

        assert outcome.result is not None
        assert (outcome.result.statement, outcome.result.rows) == (_SQL, _ROWS.rows)
        instructions, content = setup.prompt(1)
        assert "keep every condition" in instructions
        assert (content["question"], content["statement"]) == (_QUESTION, self._WRONG)

    @pytest.mark.parametrize(
        ("reply", "second"),
        [
            (_WRONG, _EMPTY),
            (_SQL, _EMPTY),
            (_SQL, _error(SqlErrorCategory.TIMEOUT)),
            ("SELECT * FROM payroll", _EMPTY),
            ("NONE", _EMPTY),
        ],
    )
    def test_empty_result_stands(self, reply: str, second: Any) -> None:
        setup = _Setup(self._WRONG, reply, outcomes=[self._EMPTY, second])

        outcome = setup.query()

        assert outcome.note is None
        assert outcome.result is not None
        assert (outcome.result.statement, outcome.result.rows) == (self._WRONG, [])
        assert setup.model.chat.await_count == 2

    @pytest.mark.parametrize("cell", [False, "", "0", 0.0])
    def test_a_stored_value_is_a_result(self, cell: Any) -> None:
        """A document with this value was found, unlike a count of 0."""
        setup = _Setup(self._WRONG, outcomes=[SqlRows(columns=["paid"], rows=[[cell]], truncated=False)])

        setup.query()

        assert setup.model.chat.await_count == 1

    def test_failure_of_the_model_keeps_the_result(self) -> None:
        setup = _Setup(self._WRONG, outcomes=[self._EMPTY])
        setup.model.chat.side_effect = [self._WRONG, ConnectionError("db.internal")]

        assert setup.query().result is not None

    def test_no_second_look_without_corrections(self) -> None:
        setup = _Setup(self._WRONG, _SQL, outcomes=[self._EMPTY, _ROWS], max_retries=0)

        setup.query()

        assert setup.model.chat.await_count == 1

    def test_rows_with_one_empty_cell_are_a_result(self) -> None:
        setup = _Setup(_SQL, _SQL, outcomes=[SqlRows(columns=["id", "total"], rows=[["a", None]], truncated=False)])

        setup.query()

        assert setup.model.chat.await_count == 1


@pytest.mark.parametrize("note", [NoteCode.SQL_UNSUPPORTED_BACKEND, NoteCode.SQL_TARGET_INVALID])
def test_unusable_attachment_stops_before_the_engine_and_the_model(note: NoteCode) -> None:
    setup = _Setup(_SQL)
    setup.source.target_for.return_value = note

    outcome = setup.query()

    assert outcome == SqlOutcome(note=note)
    assert not outcome.attempted
    setup.engine.describe.assert_not_called()
    setup.model.chat.assert_not_called()


@pytest.mark.parametrize("reply", ["NONE", "none", "```\nNONE\n```"])
def test_model_can_decline_a_question_about_other_documents(reply: str) -> None:
    setup = _Setup(reply)

    outcome = setup.query()

    assert outcome == SqlOutcome(note=NoteCode.SQL_NOT_APPLICABLE)
    assert (outcome.attempted, outcome.failed) == (True, False)
    setup.engine.execute.assert_not_called()


def test_missing_table_is_an_invalid_target() -> None:
    setup = _Setup(_SQL)
    setup.engine.describe.return_value = []

    assert setup.query() == SqlOutcome(note=NoteCode.SQL_TARGET_INVALID)
    setup.model.chat.assert_not_called()


@pytest.mark.parametrize("broken", ["source.target_for", "model.chat"])
def test_other_failures_become_a_note_and_leak_nothing(monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    logger = MagicMock()
    monkeypatch.setattr(sql_retriever, "logger", logger)
    setup = _Setup(_SQL)
    part, method = broken.split(".")
    getattr(getattr(setup, part), method).side_effect = ConnectionError("db.internal refused hunter2")

    assert setup.query() == SqlOutcome(note=NoteCode.SQL_FAILED)
    [call] = logger.mock_calls
    assert "ConnectionError" in str(call)
    assert "hunter2" not in str(call)
    assert "exc_info" not in call.kwargs


def test_concurrent_queries_are_limited() -> None:
    setup = _Setup()
    setup.config = setup.config.model_copy(update={"max_concurrent_searches": 2})
    running = 0
    highest = 0

    async def _describe(**_: Any) -> list[SqlColumn]:
        nonlocal running, highest
        running += 1
        highest = max(highest, running)
        await asyncio.sleep(0.01)
        running -= 1
        return []

    setup.engine.describe = _describe

    async def _run() -> None:
        retriever = SqlRetriever(source=setup.source, engine=setup.engine, model=setup.model, config=setup.config)
        await asyncio.gather(
            *(retriever.query(document_set_id="set", question="q", correlatable=False) for _ in range(6))
        )

    asyncio.run(_run())

    assert highest == 2


class TestRealEngine:
    """The whole path on a DuckDB file, with only the model replaced."""

    @staticmethod
    def _setup(database: Path, *replies: str) -> _Setup:
        with duckdb.connect(str(database)) as connection:
            connection.execute("CREATE TABLE invoices (id VARCHAR, total VARCHAR)")
            connection.execute("INSERT INTO invoices VALUES ('a', '1,300.50'), ('b', '200'), ('c', '/srv/acme-secret')")
        setup = _Setup(*replies)
        # The first use logs a line of its own, which the tests that read the log do not expect.
        connection_manager.DuckDBConnectionManager()
        setup.engine = DuckDBSqlEngine(database_path=str(database), config=setup.config.sql)
        return setup

    def test_failed_conversion_is_corrected_without_leaking_the_value(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        database = tmp_path / "private.duckdb"
        setup = self._setup(
            database,
            "SELECT SUM(CAST(total AS DOUBLE)) AS s FROM invoices",
            "SELECT SUM(TRY_CAST(REPLACE(total, ',', '') AS DOUBLE)) AS s FROM invoices",
        )

        with caplog.at_level(logging.DEBUG, logger=connection_manager.__name__):
            outcome = setup.query()

        assert outcome.result is not None
        assert outcome.result.rows == [[1500.5]]
        correction = str(setup.model.chat.call_args_list[1])
        assert "type_mismatch" in correction
        for secret in ("acme-secret", "/srv", "1,300.50", str(database), "Could not convert"):
            assert secret not in correction
            assert secret not in caplog.text
        assert "Traceback" not in caplog.text
        assert [record.getMessage() for record in caplog.records] == [
            "A document set query failed: type_mismatch (ConversionException)"
        ]

    def test_total_over_a_correlatable_set_stands_beside_the_text(self, tmp_path: Path) -> None:
        """A total belongs to no document, so it has no ``id`` and nothing to join."""
        statement = "SELECT SUM(TRY_CAST(REPLACE(total, ',', '') AS DOUBLE)) AS total FROM invoices"
        setup = self._setup(tmp_path / "private.duckdb", statement)

        outcome = setup.query(correlatable=True)

        assert outcome.note is None
        assert outcome.result is not None
        assert (outcome.result.columns, outcome.result.rows) == (["total"], [[1500.5]])

        hits = ResultItem(
            document_set_id="set", data=[Hit(document_id="a", text="text a", score=1.0)], correlatable=True
        )
        model = AsyncMock(**{"chat.return_value": "1500.5"})
        synthesizer = Synthesizer(model=model, config=SynthesisConfig())
        asyncio.run(synthesizer.answer(query=_QUESTION, results=[outcome.result, hits]))

        assert json.loads(model.chat.call_args.kwargs["messages"][1]["content"]) == {
            "question": _QUESTION,
            "documents": [{"sections": ["text a"]}],
            "tables": ["| total |\n| --- |\n| 1500.5 |"],
        }

    def test_file_is_free_while_the_model_writes(self, tmp_path: Path) -> None:
        database = tmp_path / "private.duckdb"
        setup = self._setup(database)
        lock = connection_manager.DuckDBConnectionManager()._get_file_lock(str(database))
        replies = iter(["SELECT nope FROM invoices", _SQL])

        async def _chat(**_: Any) -> str:
            assert not lock.locked()
            return next(replies)

        setup.model.chat = _chat

        outcome = setup.query()

        assert outcome.result is not None
        assert outcome.result.rows == [["a"], ["b"], ["c"]]
