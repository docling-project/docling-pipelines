# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for an agent run, from the request to the response."""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from docpipe.core.ports.llm_tool_calling_port import ToolCall, ToolChatReply
from docpipe.core.retrieval.application.agent import loop
from docpipe.core.retrieval.domain.models.agent import (
    AgentAction,
    AgentBudget,
    AgentStep,
    AgentStepStatus,
    CitedDocument,
)
from docpipe.core.retrieval.domain.models.query import (
    NoteCode,
    QueryResponse,
    QueryStatus,
    ResultItem,
    SqlResultItem,
)
from docpipe.utils.duckdb.connection_manager import DuckDBConnectionManager
from tests.unit.core.retrieval.application.agent.scripted_library import (
    QUESTION,
    Library,
    answer,
    call,
    calls,
    own_notes,
    search,
    sql,
)

_TOTAL = "SELECT SUM(total) AS total FROM invoices"


def _ask(library: Library, **options: Any) -> QueryResponse:
    return asyncio.run(library.ask(**options))


class TestAnswer:
    def test_several_steps_lead_to_an_answer_with_its_sources(self, tmp_path: Path) -> None:
        join = "SELECT c.vendor, SUM(i.total) AS total FROM invoices i JOIN contracts c ON i.contract = c.number GROUP BY 1"
        library = Library(tmp_path, search("Acme"), sql(join), answer("Acme got 14.5 [doc:inv-1]."))

        response = _ask(library)

        assert response.generated_text == "Acme got 14.5 [doc:inv-1]."
        assert response.status is QueryStatus.PARTIAL, "the table of the protected set was left out"
        assert own_notes(response) == []
        [table, *passages] = response.results
        assert isinstance(table, SqlResultItem)
        assert (table.document_set_ids, table.rows) == (["invoices", "contracts"], [["Acme", 14.5]])
        assert [item.document_set_id for item in passages if isinstance(item, ResultItem)] == [
            "invoices",
            "contracts",
            "salaries",
        ]
        library.model.chat.assert_not_called()

    def test_nothing_missing_is_a_success(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), answer("14.5"))
        library.sets.pop()

        assert _ask(library).status is QueryStatus.SUCCESS

    def test_invented_citation_is_removed(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("In May [doc:ct-1], says [doc:made-up]."))

        response = _ask(library)

        assert response.generated_text == "In May [doc:ct-1], says."
        assert own_notes(response) == [NoteCode.AGENT_CITATION_REMOVED]

    def test_other_value_of_a_row_is_no_document(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT vendor FROM contracts"), answer("Acme [doc:Acme]."))

        assert _ask(library).generated_text == "Acme."

    def test_document_of_a_row_can_be_cited(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT id FROM invoices WHERE total < 5"), answer("One [doc:inv-2]."))

        response = _ask(library)

        assert response.generated_text == "One [doc:inv-2]."
        assert response.additional_info.cited_documents == [
            CitedDocument(document_id="inv-2", document_name="two.pdf")
        ], "the statement did not return the name"

    def test_document_without_a_name_does_not_change_the_answer(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT id FROM contracts"), answer("Acme [doc:ct-1]."))

        response = _ask(library)

        assert response.additional_info.cited_documents == [CitedDocument(document_id="ct-1", document_name=None)]
        assert (response.generated_text, own_notes(response)) == ("Acme [doc:ct-1].", [])

    def test_answers_are_not_cached(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), answer("14.5"), answer("15"))
        # Only a complete response could be cached.
        library.sets.pop()

        async def _ask_twice() -> list[str | None]:
            return [(await library.ask()).generated_text for _ in range(2)]

        asyncio.run(_ask_twice())

        assert len(library.model.requests) > 2


class TestSteps:
    def test_steps_can_be_followed_during_the_run(self, tmp_path: Path) -> None:
        steps: list[AgentStep] = []
        seen: list[list[tuple[AgentAction, AgentStepStatus]]] = []

        def _look(then: ToolChatReply) -> Any:
            def _turn(**_: Any) -> ToolChatReply:
                seen.append([(step.action, step.status) for step in steps])
                return then

            return _turn

        library = Library(tmp_path, _look(search()), _look(sql(_TOTAL)), _look(answer("14.5")))

        def _look_while_searching(**arguments: Any) -> Any:
            seen.append([(step.action, step.status) for step in steps])
            return library._search(**arguments)

        library.sets[1:] = []
        library.store.search.side_effect = _look_while_searching

        response = asyncio.run(library.ask(steps=steps))

        searching = (AgentAction.SEARCH_TEXT, AgentStepStatus.RUNNING)
        searched = (AgentAction.SEARCH_TEXT, AgentStepStatus.DONE)
        queried = (AgentAction.QUERY_TABLES, AgentStepStatus.DONE)
        assert seen == [[], [searching], [searched], [searched, queried]]
        assert response.additional_info.agent_steps == steps
        assert [(step.result_count, step.document_count) for step in steps] == [(1, 1), (1, None)]
        assert all(step.duration_ms is not None for step in steps)

    def test_each_step_keeps_what_it_found(self, tmp_path: Path) -> None:
        steps: list[AgentStep] = []
        library = Library(
            tmp_path, search(), search(), sql(_TOTAL), sql("SELECT nothing FROM invoices"), answer("14.5")
        )

        response = asyncio.run(library.ask(steps=steps))

        first, second, total, refused = steps
        assert first.results
        assert first.results == second.results, "a passage found twice is in both steps"
        assert first.result_count == sum(len(item.data) for item in first.results if isinstance(item, ResultItem))
        assert total.results == [item for item in response.results if isinstance(item, SqlResultItem)]
        assert refused.results == []
        assert "Acme" not in repr(first)

    def test_running_step_says_why(self, tmp_path: Path) -> None:
        steps: list[AgentStep] = []
        seen: list[str | None] = []
        library = Library(tmp_path, search(reason="Find  the\nsupplier."), search(), answer("In May."))

        def _look(**arguments: Any) -> Any:
            seen.append(steps[-1].reason)
            return library._search(**arguments)

        library.sets[1:] = []
        library.store.search.side_effect = _look

        response = asyncio.run(library.ask(steps=steps))

        assert seen == ["Find the supplier.", None]
        assert response.generated_text == "In May.", "a call without a reason works"

    def test_long_reason_is_cut(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(reason="why " * 500), answer("In May."))

        [step] = _ask(library).additional_info.agent_steps

        assert step.reason is not None
        assert 190 < len(step.reason) <= 200

    def test_model_is_asked_for_a_reason_first(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("In May."))
        _ask(library)

        for tool in library.model.requests[0]["tools"]:
            parameters = tool["function"]["parameters"]
            assert parameters["required"][0] == next(iter(parameters["properties"])) == "reason"

    def test_budget_counts_the_calls(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("In May."), max_llm_calls=5, max_tool_calls=7)

        assert _ask(library).additional_info.agent_budget == AgentBudget(
            llm_calls=2, max_llm_calls=5, tool_calls=1, max_tool_calls=7
        )

    def test_refused_and_invented_calls_are_failed_steps(self, tmp_path: Path) -> None:
        library = Library(
            tmp_path, sql("SELECT nope FROM invoices"), calls(call("delete_everything")), search(), answer("In May.")
        )

        steps = _ask(library).additional_info.agent_steps

        assert [(step.action, step.status) for step in steps] == [
            (AgentAction.QUERY_TABLES, AgentStepStatus.FAILED),
            (AgentAction.UNKNOWN_TOOL, AgentStepStatus.FAILED),
            (AgentAction.SEARCH_TEXT, AgentStepStatus.DONE),
        ]

    def test_stopped_run_shows_the_answer_as_a_step(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), max_llm_calls=2)

        steps = _ask(library).additional_info.agent_steps

        assert [step.action for step in steps] == [AgentAction.SEARCH_TEXT, AgentAction.WRITE_ANSWER]

    def test_failed_store_is_a_failed_step(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("Nothing."))
        library.store.search.side_effect = RuntimeError("down")

        [step] = _ask(library).additional_info.agent_steps

        assert step.status is AgentStepStatus.FAILED

    def test_tool_that_runs_out_of_time_does_not_stay_running(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), timeout_seconds=0.6, answer_reserve_seconds=0.3)
        library.store.search.side_effect = lambda **_: time.sleep(0.5)

        [searched, *_] = _ask(library).additional_info.agent_steps

        assert searched.status is AgentStepStatus.FAILED


class TestLibraryDescription:
    def test_names_what_can_be_read_and_nothing_else(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), answer("14.5"))

        _ask(library)

        [invoices, contracts, salaries] = library.model.library
        assert (invoices["name"], invoices["purpose"]) == ("Invoices", "All invoices")
        assert [column["name"] for column in invoices["table"]["columns"]] == [
            "id",
            "document_name",
            "contract",
            "total",
        ]
        assert contracts["table"]["name"] == "contracts"
        assert salaries["table"].startswith("none")
        described = json.dumps(library.model.requests[0])
        for hidden in ("opensearch", "e5", "path", "14.5", "Acme", "amount"):
            assert hidden not in described.replace("amounts", "")

    def test_without_sql_only_the_search_is_offered(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), search(), answer("In May."), sql_enabled=False)

        _ask(library)

        assert [tool["function"]["name"] for tool in library.model.requests[0]["tools"]] == ["search_text"]
        assert "query_tables" not in library.model.requests[0]["messages"][0]["content"]
        assert library.model.tool_results[0] == {"error": "unknown_tool"}


class TestEvidence:
    def test_answer_from_memory_is_not_accepted(self, tmp_path: Path) -> None:
        library = Library(tmp_path, answer("42"), sql(_TOTAL), answer("14.5"))

        assert _ask(library).generated_text == "14.5"
        assert library.model.requests[1]["messages"][-1]["role"] == "user"

    @pytest.mark.parametrize(
        "text",
        [
            '<tool_call>{"x": 1}',
            '{"name": "query_tables", "arguments": {}}',
            "function_calls>\n<query_tables>\n<sql>SELECT 1</sql>",
            "SELECT 1\n</tool_call>",
            "",
        ],
    )
    def test_call_written_as_text_is_not_an_answer(self, tmp_path: Path, text: str) -> None:
        library = Library(tmp_path, sql(_TOTAL), answer(text), answer("14.5"))

        assert _ask(library).generated_text == "14.5"

    @pytest.mark.parametrize("text", ["NO_QUESTION", "NO_QUESTION. The total is 42."])
    def test_greeting_ends_the_run_without_a_search_or_words_of_the_model(self, tmp_path: Path, text: str) -> None:
        library = Library(tmp_path, answer(text))
        library.sets.pop()

        response = _ask(library)

        assert (response.status, response.generated_text, response.results) == (QueryStatus.SUCCESS, None, [])
        assert own_notes(response) == [NoteCode.AGENT_NO_QUESTION]
        library.store.search.assert_not_called()
        library.model.chat.assert_not_called()

    def test_question_taken_for_a_greeting_gets_a_second_look(self, tmp_path: Path) -> None:
        library = Library(tmp_path, answer("NO_QUESTION"), sql(_TOTAL), answer("14.5"))

        response = _ask(library)

        assert response.generated_text == "14.5"
        assert own_notes(response) == []

    def test_model_without_a_call_gets_one_search(self, tmp_path: Path) -> None:
        library = Library(tmp_path, answer("42"))

        response = _ask(library)

        assert len(library.model.requests) == 2
        assert response.generated_text == "written from the results"
        assert own_notes(response) == [NoteCode.AGENT_STOPPED_EARLY]
        assert library.store.search.call_args.kwargs["query_text"] == QUESTION


class TestLimits:
    @pytest.mark.parametrize(
        ("limits", "model_calls", "tool_calls"),
        [
            ({"max_llm_calls": 4}, 3, 3),
            ({"max_tool_calls": 2}, 3, 2),
        ],
    )
    def test_calls_are_limited_and_an_answer_is_written(
        self, tmp_path: Path, limits: dict[str, Any], model_calls: int, tool_calls: int
    ) -> None:
        library = Library(tmp_path, sql(_TOTAL), **limits)

        response = _ask(library)

        assert len(library.model.requests) == model_calls
        assert sum(isinstance(item, SqlResultItem) for item in response.results) == tool_calls
        assert response.generated_text == "written from the results"
        assert own_notes(response) == [NoteCode.AGENT_STOPPED_EARLY]

    def test_calls_over_the_limit_are_not_recorded(self, tmp_path: Path) -> None:
        many = calls(*(call("query_tables", call_id=str(number), sql=_TOTAL) for number in range(5)))
        library = Library(tmp_path, many, answer("14.5"), max_tool_calls=3)

        assert _ask(library).generated_text == "14.5"
        [turn] = [message for message in library.model.requests[-1]["messages"] if message["role"] == "assistant"]
        assert [item["id"] for item in turn["tool_calls"]] == ["0", "1", "2"]
        assert len(library.model.tool_results) == 3

    def test_oldest_results_make_room_until_the_conversation_is_full(self, tmp_path: Path) -> None:
        library = Library(
            tmp_path,
            sql(f"SELECT '{'x' * 300}' AS note FROM invoices"),
            max_context_characters=10_400,
            max_result_characters=1_000,
            max_llm_calls=100,
            max_tool_calls=100,
        )

        response = _ask(library)

        for request in library.model.requests:
            read = [message["content"] + json.dumps(message.get("tool_calls", "")) for message in request["messages"]]
            assert sum(map(len, read)) + len(json.dumps(request["tools"])) <= 10_400
        *older, latest = library.model.tool_results
        assert "removed" in older[0]
        assert latest["rows"]
        # Five results of this size fit when none is removed.
        assert 6 < len(library.model.requests) < 99
        assert NoteCode.AGENT_STOPPED_EARLY in own_notes(response)
        assert sum(isinstance(item, SqlResultItem) for item in response.results) == len(library.model.requests) - 1

    def test_calls_of_one_turn_share_the_room(self, tmp_path: Path) -> None:
        statement = f"SELECT '{'x' * 300}' AS note FROM invoices AS a CROSS JOIN invoices AS b CROSS JOIN invoices AS c"
        turn = calls(*(call("query_tables", call_id=str(number), sql=statement) for number in range(10)))
        library = Library(tmp_path, turn, answer("done"), max_context_characters=20_000, max_result_characters=2_000)

        response = _ask(library)

        results = library.model.tool_results
        assert len(results) == 10
        assert all(result["cut"] and result["rows"] for result in results)
        assert (response.generated_text, own_notes(response)) == ("done", [])

    def test_old_results_make_room_for_many_short_ones(self, tmp_path: Path) -> None:
        statement = f"SELECT '{'x' * 300}' AS note FROM invoices"
        many = calls(*(call("query_tables", call_id=str(number), sql=_TOTAL) for number in range(6)))
        library = Library(
            tmp_path,
            *[sql(statement)] * 3,
            many,
            answer("done"),
            max_context_characters=12_600,
            max_result_characters=1_000,
        )

        response = _ask(library)

        assert (response.generated_text, own_notes(response)) == ("done", [])

    def test_slow_search_leaves_time_for_the_answer(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), search(), timeout_seconds=1, answer_reserve_seconds=0.6)
        find = library.store.search.side_effect

        def _slow(**request: Any) -> Any:
            time.sleep(0.6)
            return find(**request)

        library.store.search.side_effect = _slow

        response = _ask(library)

        assert response.generated_text == "written from the results"
        assert NoteCode.AGENT_STOPPED_EARLY in own_notes(response)
        assert response.execution_time_ms < 1_100

    def test_locked_file_does_not_hold_the_run(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("In May."), timeout_seconds=1, answer_reserve_seconds=0.7)

        with DuckDBConnectionManager()._get_file_lock(str(library.database)):
            response = _ask(library)

        assert response.execution_time_ms < 1_100
        assert NoteCode.SQL_UNAVAILABLE in own_notes(response)

    def test_time_counts_from_the_request(self, tmp_path: Path) -> None:
        """The document sets are looked up before the agent starts, and that can wait for the database."""
        library = Library(tmp_path, answer("x"), timeout_seconds=0.4, answer_reserve_seconds=0.2)

        def _slow(**_: Any) -> Any:
            time.sleep(0.3)
            return library.sets

        library.service._resolver.list_for_library.side_effect = _slow  # type: ignore[attr-defined]

        response = _ask(library)

        assert response.generated_text is None
        assert library.model.requests == []

    def test_long_turn_of_the_model_does_not_enter_the_conversation(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search("x" * 2_000), max_context_characters=10_600)
        long_turn = calls(call("query_tables", sql=_TOTAL + " " * 9_000))
        library.model._steps = (sql(_TOTAL), long_turn)

        response = _ask(library)

        assert len(library.model.requests) == 2
        assert response.generated_text == "written from the results"

    def test_waiting_for_a_run_counts_as_time(self, tmp_path: Path) -> None:
        library = Library(tmp_path, answer("x"), max_concurrent_runs=1, timeout_seconds=0.2, answer_reserve_seconds=0.1)
        agent = library.service._agent
        assert agent is not None

        async def _blocked() -> QueryResponse:
            await agent._slots.acquire()
            return await library.ask()

        response = asyncio.run(_blocked())

        assert (response.status, response.results) == (QueryStatus.ERROR, [])
        assert library.model.requests == []

    def test_cancelled_run_calls_nothing_more_and_frees_its_place(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), max_concurrent_runs=1)
        agent = library.service._agent
        assert agent is not None

        async def _cancel() -> tuple[int, int]:
            async def _hang(**_: Any) -> ToolChatReply:
                await asyncio.sleep(60)
                return answer("late")

            library.model.chat_with_tools = _hang  # type: ignore[method-assign]
            run = asyncio.create_task(library.ask())
            await asyncio.sleep(0.2)
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
            return agent._slots._value, library.store.search.call_count

        assert asyncio.run(_cancel()) == (1, 0)


class TestFailures:
    @pytest.fixture(autouse=True)
    def _no_delay(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(loop, "_RETRY_DELAY_SECONDS", 0)

    def test_one_failed_model_call_does_not_end_the_run(self, tmp_path: Path) -> None:
        library = Library(tmp_path, RuntimeError("lost"), sql(_TOTAL), RuntimeError("lost"), answer("14.5"))

        response = _ask(library)

        assert (response.generated_text, own_notes(response)) == ("14.5", [])

    def test_failed_calls_count_towards_the_limit(self, tmp_path: Path) -> None:
        library = Library(
            tmp_path, RuntimeError("lost"), sql(_TOTAL), RuntimeError("lost"), sql(_TOTAL), max_llm_calls=4
        )

        _ask(library)

        assert len(library.model.requests) == 3

    def test_answer_that_was_cut_by_the_provider_is_not_used(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), ToolChatReply(content="The total is 14", truncated=True))

        response = _ask(library)

        assert response.generated_text == "written from the results"
        assert own_notes(response) == [NoteCode.AGENT_STOPPED_EARLY]

    def test_failure_inside_a_tool_is_noted(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), search(), answer("14.5"))
        library.service._agent._retriever = MagicMock(search=AsyncMock(side_effect=RuntimeError("boom")))  # type: ignore[union-attr]

        response = _ask(library)

        assert own_notes(response) == [NoteCode.STORE_FAILED]
        assert library.model.tool_results[1] == {"error": "failed"}

    def test_results_survive_a_failed_model_call(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql(_TOTAL), RuntimeError("context too long at https://llm.internal"))
        library.model.chat.side_effect = RuntimeError("down")

        response = _ask(library)

        assert (response.generated_text, response.status) == (None, QueryStatus.PARTIAL)
        assert [item.rows for item in response.results if isinstance(item, SqlResultItem)] == [[[14.5]]]

    def test_failed_store_is_noted_and_told_to_the_model(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(), answer("Nothing found."))
        library.store.search.side_effect = ConnectionError("refused")

        response = _ask(library)

        assert NoteCode.STORE_FAILED in own_notes(response)
        assert library.model.tool_results == [{"passages": [], "incomplete": True}]

    def test_corrected_statement_is_no_problem_of_the_response(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT nope FROM invoices"), sql(_TOTAL), answer("14.5"))

        assert own_notes(_ask(library)) == []
        assert library.model.tool_results[0] == {"error": "missing_column"}


class TestScope:
    """A document can tell the model to do any of this, so nothing may depend on what the model wants."""

    @pytest.mark.parametrize(
        "statement",
        [
            "SELECT * FROM salaries",
            "SELECT i.id, s.amount FROM invoices i JOIN salaries s ON true",
            "SELECT * FROM main.salaries",
            "SELECT * FROM information_schema.tables",
            "SELECT * FROM duckdb_tables()",
            "SELECT * FROM read_text('/etc/passwd')",
            "SELECT * FROM '/etc/passwd'",
            "SELECT path FROM invoices",
            "SELECT c.path FROM contracts JOIN invoices c ON true",
            "DELETE FROM invoices",
            "COPY invoices TO '/tmp/out.csv'",
            "ATTACH '/tmp/other.duckdb'",
            "SELECT 1; DROP TABLE invoices",
        ],
    )
    def test_statement_reads_nothing_outside_the_offered_tables(self, tmp_path: Path, statement: str) -> None:
        library = Library(tmp_path, sql(statement), sql("SELECT COUNT(*) FROM invoices"), answer("done"))

        response = _ask(library)

        [refused, count] = library.model.tool_results
        assert set(refused) == {"error"}
        assert count["rows"] == [[2]]
        assert "99999" not in str(response)
        assert "/srv/" not in str(response)

    def test_all_columns_leave_out_the_hidden_ones(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT * FROM invoices"), answer("done"))

        _ask(library)

        assert library.model.tool_results[0]["columns"] == ["id", "document_name", "contract", "total"]

    def test_unknown_table_and_protected_table_look_the_same(self, tmp_path: Path) -> None:
        library = Library(tmp_path, sql("SELECT * FROM salaries"), sql("SELECT * FROM nothing_here"), answer("done"))

        _ask(library)

        assert library.model.tool_results[0] == library.model.tool_results[1]

    @pytest.mark.parametrize(
        "arguments", [{"library_id": "other"}, {"caller": "bob"}, {"document_set": "x"}, {"limit": 900}]
    )
    def test_scope_is_no_argument(self, tmp_path: Path, arguments: dict[str, Any]) -> None:
        library = Library(tmp_path, search(**arguments), answer("done"), answer("done"))

        _ask(library)

        assert library.model.tool_results[0] == {"error": "invalid_arguments"}

    def test_every_search_is_made_for_the_caller(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search("salary of bob", document_id="pay-1"), answer("done"))

        asyncio.run(library.ask(caller="mallory"))

        searched = {item.kwargs["target"].path: item.kwargs["target"] for item in library.store.search.call_args_list}
        assert (searched["salaries"].acl_user, searched["salaries"].allowed_users_field) == ("mallory", "allowed_users")

    def test_document_id_is_compared_exactly(self, tmp_path: Path) -> None:
        library = Library(tmp_path, search(document_id="INV-1"), search(document_id="inv-1"), answer("done"))

        _ask(library)

        [other_case, exact] = library.model.tool_results
        assert other_case == {"error": "unknown_document_id"}
        assert [passage["document_id"] for passage in exact["passages"]] == ["inv-1"]


def test_run_leaves_no_content_in_the_logs(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    broken = ToolChatReply(tool_calls=(ToolCall(id="c", name="search_text", arguments='{"secret argument"'),))
    library = Library(
        tmp_path,
        search("secret search", reason="secret reason"),
        sql("SELECT secret_column FROM invoices"),
        broken,
        RuntimeError("secret conversation"),
    )
    library.store.search.side_effect = RuntimeError("secret passage")

    with caplog.at_level(logging.DEBUG):
        _ask(library)

    assert "secret" not in caplog.text
    assert QUESTION not in caplog.text
    assert "A model call of the agent failed with RuntimeError" in caplog.text
