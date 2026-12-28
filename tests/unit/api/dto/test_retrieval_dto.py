# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the retrieval bodies and their mapper."""

from typing import Any

import pytest
from pydantic import ValidationError

from docpipe.api.dto.mappers.retrieval_mapper import RetrievalMapper
from docpipe.api.dto.retrieval_dto import RetrievalSearchRequest
from docpipe.core.retrieval.domain.models.agent import AgentAction, AgentBudget, AgentStep, CitedDocument
from docpipe.core.retrieval.domain.models.query import (
    AdditionalInfo,
    Hit,
    NoteCode,
    QueryRequest,
    QueryResponse,
    QueryStatus,
    ResultItem,
    SqlResultItem,
)

ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"


def _to_query(**fields: Any) -> QueryRequest:
    return RetrievalMapper.to_query(body=RetrievalSearchRequest.model_validate({"query": "Why?", **fields}))


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ({"document_library_id": ID}, {"document_library_id": ID}),
        ({"document_set_id": ID}, {"document_set_id": ID}),
        ({"asset_id": ID, "asset_type": "document_library"}, {"document_library_id": ID}),
        ({"asset_id": ID, "asset_type": "document_set"}, {"document_set_id": ID}),
    ],
)
def test_every_way_to_name_a_target(target: dict[str, str], expected: dict[str, str]) -> None:
    assert _to_query(**target) == QueryRequest(query="Why?", **expected)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["search_config", "searchConfig"])
def test_options_are_read_under_both_names(name: str) -> None:
    query = _to_query(document_set_id=ID, disable_cache=True, **{name: {"limit": 7}})

    assert query.limit == 7
    assert query.disable_cache


def test_compatibility_and_unknown_fields_are_ignored() -> None:
    ignored = {
        "container_id": "p1",
        "container_type": "project",
        "search_inference_config": {"model": "m"},
        "evaluate": True,
        "something_new": 1,
    }

    assert _to_query(document_set_id=ID, **ignored) == _to_query(document_set_id=ID)


@pytest.mark.parametrize("query", ["", " \n\t", "\x1c", "a" * 2049])
def test_query_must_hold_1_to_2048_characters(query: str) -> None:
    with pytest.raises(ValidationError):
        _to_query(query=query, document_set_id=ID)


def test_longest_query_is_accepted() -> None:
    assert len(_to_query(query="a" * 2048, document_set_id=ID).query) == 2048


@pytest.mark.parametrize("limit", [0, 101])
def test_limit_bounds(limit: int) -> None:
    with pytest.raises(ValidationError):
        _to_query(document_set_id=ID, search_config={"limit": limit})


@pytest.mark.parametrize("limit", [1, 100, None])
def test_accepted_limits(limit: int | None) -> None:
    assert _to_query(document_set_id=ID, search_config={"limit": limit}).limit == limit


@pytest.mark.parametrize(
    "target",
    [
        {},
        {"document_library_id": ID, "document_set_id": OTHER_ID},
        {"document_set_id": ID, "asset_id": OTHER_ID, "asset_type": "document_set"},
        {"asset_id": ID},
        {"asset_type": "document_set"},
        {"asset_id": ID, "asset_type": "project"},
        {"document_set_id": "not-an-id"},
    ],
)
def test_invalid_targets(target: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        _to_query(**target)


def test_response_body() -> None:
    response = QueryResponse(
        request_id="r1",
        status=QueryStatus.PARTIAL,
        execution_time_ms=12,
        results=[
            SqlResultItem(
                document_set_ids=[ID], statement="SELECT id, n FROM t", columns=["id", "n"], rows=[["d1", 2]]
            ),
            ResultItem(
                document_set_id=ID, data=[Hit(document_id="d1", document_name="a.pdf", text="chunk", score=0.5)]
            ),
        ],
        additional_info=AdditionalInfo(notes=[NoteCode.CONNECTION_NOT_CONFIGURED]),
    )

    assert RetrievalMapper.to_response(response=response).model_dump(mode="json") == {
        "request_id": "r1",
        "status": "partial",
        "execution_time": 12,
        "generated_text": None,
        "results": [
            {
                "source": "sql",
                "data": {"columns": ["id", "n"], "rows": [["d1", 2]]},
                "metadata": {"document_set_ids": [ID], "statement": "SELECT id, n FROM t"},
            },
            {
                "source": "vector",
                "data": [{"document_id": "d1", "document_name": "a.pdf", "text": "chunk", "score": 0.5}],
                "metadata": {"document_set_id": ID},
            },
        ],
        "additional_info": {"notes": ["connection_not_configured"]},
    }


def test_agent_response_adds_the_steps_and_the_budget() -> None:
    step = AgentStep(action=AgentAction.SEARCH_TEXT, reason="Find the supplier.", duration_ms=40)
    step.finish(result_count=12, document_count=5)
    response = QueryResponse(
        request_id="r1",
        status=QueryStatus.SUCCESS,
        execution_time_ms=12,
        additional_info=AdditionalInfo(
            agent_steps=[step],
            agent_budget=AgentBudget(llm_calls=2, max_llm_calls=16, tool_calls=1, max_tool_calls=24),
            cited_documents=[CitedDocument(document_id="a", document_name="a.pdf")],
        ),
    )

    body = RetrievalMapper.to_agent_response(response=response).model_dump(mode="json")

    assert body.pop("additional_info") == {
        "notes": [],
        "agent_trace": [
            {
                "action": "search_text",
                "reason": "Find the supplier.",
                "status": "done",
                "result_count": 12,
                "document_count": 5,
                "duration_ms": 40,
            }
        ],
        "agent_budget": {"llm_calls": 2, "max_llm_calls": 16, "tool_calls": 1, "max_tool_calls": 24},
        "cited_documents": [{"document_id": "a", "document_name": "a.pdf"}],
    }
    plain = RetrievalMapper.to_response(response=response).model_dump(mode="json")
    assert plain.pop("additional_info") == {"notes": []}, "a search has no steps"
    assert body == plain
