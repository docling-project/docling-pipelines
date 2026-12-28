# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the parts of the agent that need no run."""

import asyncio
import json
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.retrieval.application.agent.citations import check_citations
from docpipe.core.retrieval.application.agent.deadline import finish_by
from docpipe.core.retrieval.application.agent.library_description import describe_library
from docpipe.core.retrieval.application.agent.tools import AgentTools
from docpipe.core.retrieval.application.vector_retriever import SearchOutcome
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentStep
from docpipe.core.retrieval.domain.models.query import Hit, ResultItem, SqlResultItem
from docpipe.core.retrieval.domain.models.sql import SqlColumn, SqlOutcome, SqlTable, SqlTableTarget
from tests.unit.core.retrieval.application.agent.scripted_library import call

_TARGET = SqlTableTarget(document_set_id="one", document_set_name="One", table_name="one")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A [doc:a].", ("A [doc:a].", False)),
        ("A [doc:a, doc:b].", ("A [doc:a, doc:b].", False)),
        ("A [doc:a, b].", ("A [doc:a, b].", False)),
        ("A [doc:a, doc:x].", ("A [doc:a].", True)),
        ("A 【doc:a】.", ("A 【doc:a】.", False)),
        ("A [doc:x].", ("A.", True)),
        ("A [doc:].", ("A.", True)),
        ("A [doc:c, 2026].", ("A [doc:c, 2026].", False)),
        ("See [1] and [doc].", ("See [1] and [doc].", False)),
    ],
)
def test_only_known_documents_stay_cited(text: str, expected: tuple[str, bool]) -> None:
    checked = check_citations(text=text, document_ids={"a", "b", "c, 2026"})

    assert (checked.text, checked.removed) == expected


def test_documents_are_listed_once_in_the_order_of_their_citations() -> None:
    text = f"[doc:b] [doc:c, 2026] {'ab' * 16} [doc:a, doc:b, doc:x]"

    checked = check_citations(text=text, document_ids={"a", "b", "c, 2026", "ab" * 16})

    assert checked.cited_ids == ["b", "c, 2026", "ab" * 16, "a"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"found in document {'ab' * 16}).", f"found in document [doc:{'ab' * 16}])."),
        (f"in [{'ab' * 16}] and `{'ab' * 16}`", f"in [doc:{'ab' * 16}] and [doc:{'ab' * 16}]"),
        (f"in [doc:{'ab' * 16}]", f"in [doc:{'ab' * 16}]"),
        (f"hash {'cd' * 16}, case TC2026", f"hash {'cd' * 16}, case TC2026"),
    ],
)
def test_id_of_a_known_document_becomes_a_citation(text: str, expected: str) -> None:
    checked = check_citations(text=text, document_ids={"ab" * 16, "TC2026"})

    assert (checked.text, checked.removed) == (expected, False)


def test_wait_ends_at_the_deadline_although_the_work_goes_on() -> None:
    ended = []

    async def _stubborn() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            await asyncio.sleep(0.3)
            ended.append(True)
            raise RuntimeError("read by nobody") from None

    async def _run() -> float:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            await finish_by(_stubborn(), deadline=started + 0.05)
        waited = time.monotonic() - started
        await asyncio.sleep(0.4)
        return waited

    assert asyncio.run(_run()) < 0.25
    assert ended == [True]


def test_long_description_loses_columns_and_then_text() -> None:
    columns = [SqlColumn(name=f"column_{number}", type="VARCHAR") for number in range(300)]
    document_set = DocumentSetDerivative(document_set_id="one", name="One", summary="s" * 5_000)

    def _describe(max_characters: int) -> dict[str, object]:
        [described] = describe_library(
            document_sets=[document_set],
            searchable=[True],
            tables={"one": SqlTable(target=_TARGET, columns=columns)},
            max_characters=max_characters,
        )
        assert len(json.dumps(described)) <= max_characters
        return described

    roomy, tight = _describe(15_000), _describe(2_600)

    assert roomy["table"]["columns_left_out"] == 100  # type: ignore[index]
    assert tight["table"]["columns_left_out"] == 275  # type: ignore[index]
    assert len(str(tight["summary"])) < len(str(roomy["summary"])) == 2_000


class TestTools:
    @staticmethod
    def _tools(*, hits: list[Hit] | None = None, rows: list[list[str]] | None = None) -> AgentTools:
        results = [ResultItem(document_set_id=name, data=hits or []) for name in ("one", "two")]
        table = SqlResultItem(document_set_ids=["one"], statement="SELECT", columns=["invoice_id"], rows=rows or [])
        return AgentTools(
            retriever=MagicMock(search=AsyncMock(return_value=SearchOutcome(results=results, failed_stores=0))),
            targets=[],
            set_numbers={"one": 1, "two": 2},
            limit=10,
            sql_retriever=MagicMock(run=AsyncMock(return_value=SqlOutcome(result=table))),
            tables=[_TARGET],
        )

    @staticmethod
    def _call(tools: AgentTools, name: str, *, max_characters: int = 1_000, **arguments: str) -> str:
        step = AgentStep(action=AgentAction.UNKNOWN_TOOL)
        return asyncio.run(tools.call(call=call(name, **arguments), max_characters=max_characters, step=step))

    def test_cut_search_keeps_passages_of_each_set(self) -> None:
        tools = self._tools(hits=[Hit(document_id=str(n), text="x" * 200, score=1.0) for n in range(9)])

        reply = self._call(tools, "search_text", query="q")

        assert len(reply) <= 1_000
        assert json.loads(reply)["cut"] is True
        assert {passage["document_set"] for passage in json.loads(reply)["passages"]} == {1, 2}
        shown = sum(len(item.data) for item in tools.results if isinstance(item, ResultItem))
        assert shown == len(json.loads(reply)["passages"])

    def test_document_that_is_too_long_is_shortened(self) -> None:
        tools = self._tools(hits=[Hit(document_id="a", text='"' * 5_000, score=1.0)])

        reply = self._call(tools, "search_text", query="q")

        [passage] = json.loads(reply)["passages"]
        assert 300 < len(passage["text"]) <= 500
        assert len(reply) <= 1_000
        assert json.loads(reply)["cut"] is True

    def test_long_name_leaves_no_room_for_a_passage(self) -> None:
        tools = self._tools(hits=[Hit(document_id="a", document_name="n" * 2_000, text="x", score=1.0)])

        assert json.loads(self._call(tools, "search_text", query="q")) == {"passages": [], "cut": True}

    def test_cut_rows_are_whole_and_only_these_count_as_seen(self) -> None:
        tools = self._tools(rows=[[f"id-{number}-" + "x" * 90] for number in range(50)])

        reply = self._call(tools, "query_tables", sql="SELECT 1")

        rows = json.loads(reply)["rows"]
        assert len(reply) <= 1_000
        assert 5 < len(rows) < 50
        [table] = tools.results
        assert isinstance(table, SqlResultItem)
        assert (table.rows, table.truncated) == (rows, True)
        assert len(tools.evidence.document_ids) == len(rows)

    def test_row_that_is_too_long_gets_a_hint(self) -> None:
        reply = json.loads(self._call(self._tools(rows=[["x" * 5_000]]), "query_tables", sql="SELECT 1"))

        assert (reply["rows"], reply["cut"]) == ([], True)
        assert "fewer columns" in reply["hint"]

    def test_repeated_passage_is_kept_once(self) -> None:
        tools = self._tools(hits=[Hit(document_id="a", text="A", score=1.0)])

        self._call(tools, "search_text", query="q")
        self._call(tools, "search_text", query="again")

        assert [len(item.data) for item in tools.results if isinstance(item, ResultItem)] == [1, 1]
