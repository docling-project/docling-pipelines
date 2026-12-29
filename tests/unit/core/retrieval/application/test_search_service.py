# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for a search from the data cards to the answer."""

import asyncio
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from docpipe.core.assets.derivatives.domain.models.derivative import (
    ColumnMapping,
    DerivativeConflict,
    DocumentSetDerivative,
    EmbeddingSpec,
    VectorStoreDerivative,
)
from docpipe.core.retrieval.adapters.cache.memory_cache import MemoryRetrievalCache
from docpipe.core.retrieval.application import search_service, vector_retriever
from docpipe.core.retrieval.application.search_service import SearchService
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.exceptions import AgentDisabledException
from docpipe.core.retrieval.domain.models.query import (
    Hit,
    NoteCode,
    QueryRequest,
    QueryResponse,
    QueryStatus,
    ResultItem,
    SqlResultItem,
)
from docpipe.core.retrieval.domain.models.sql import SqlOutcome
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.exceptions.docpipe_exceptions import DocpipeException

_QUESTION = "purple giraffe"
_LIBRARY = QueryRequest(query=_QUESTION, document_library_id="lib")


def _store(path: str, *, connection: str | None = None) -> VectorStoreDerivative:
    return VectorStoreDerivative(
        provider="opensearch",
        path=path,
        connection=connection,
        embedding=EmbeddingSpec(embedding_type="dense", provider="litellm", model_id="e5"),
        column_mapping=ColumnMapping(allowed_users="allowed_users"),
    )


def _set(name: str, *stores: VectorStoreDerivative, protected: bool = False, **fields: Any) -> DocumentSetDerivative:
    return DocumentSetDerivative(document_set_id=name, vector_stores=list(stores), acl_protected=protected, **fields)


def _rows(name: str, *, truncated: bool = False, rows: list[list[Any]] | None = None) -> SqlOutcome:
    """Return the outcome of a query on the table of a document set."""
    return SqlOutcome(
        result=SqlResultItem(
            document_set_ids=[name],
            statement="SELECT id FROM t",
            columns=["id"],
            rows=[["a"]] if rows is None else rows,
            truncated=truncated,
        ),
        note=NoteCode.SQL_ROWS_TRUNCATED if truncated else None,
    )


def _hits_by_path(**scores: float) -> Callable[..., list[Hit]]:
    """Return one hit with the given score for each store, and fail for a store that is not listed."""

    def _search(*, target: Any, **_: Any) -> list[Hit]:
        if target.path not in scores:
            raise ConnectionError("https://admin:hunter2@search.internal refused")  # pragma: allowlist secret
        return [Hit(document_id=target.path, text=f"text of {target.path}", score=scores[target.path])]

    return _search


class _Setup:
    """A service with real parts, except for the data cards, the stores and the models."""

    def __init__(
        self,
        *derivatives: DocumentSetDerivative,
        model: AsyncMock | None = None,
        tables: dict[str, SqlOutcome] | None = None,
        **settings: Any,
    ) -> None:
        self.resolver = MagicMock()
        self.resolver.list_for_library.return_value = list(derivatives)
        self.resolver.get_for_document_set.side_effect = lambda *, document_set_id: next(
            item for item in derivatives if item.document_set_id == document_set_id
        )
        self.store = MagicMock(supports_acl_filter=True)
        self.store.search.side_effect = _hits_by_path(a=0.5, b=0.9, c=0.5)
        self.sql = MagicMock()
        if tables is not None:
            self.sql.query = AsyncMock(side_effect=lambda *, document_set_id, **_: tables[document_set_id])
            settings |= {"sql": {"enabled": True}, "llm": {"provider": "litellm", "model_id": "m"}}
        config = RetrievalConfig.model_validate(
            {
                "vector_stores": {"opensearch": {"host": "h"}},
                "vector": {"focus_documents": 0},
                "embeddings": {"allowed_models": {"litellm": ["e5"]}},
                **settings,
            }
        )
        adapters = {"opensearch": self.store}
        self.service = SearchService(
            resolver=self.resolver,
            adapters=adapters,
            retriever=VectorRetriever(
                embedder=AsyncMock(**{"embed.return_value": [0.1]}), adapters=adapters, config=config
            ),
            synthesizer=Synthesizer(model=model, config=config.synthesis),
            cache=MemoryRetrievalCache(config=config.cache) if config.cache.enabled else None,
            config=config,
            sql_retriever=self.sql if tables is not None else None,
        )

    def search(self, request: QueryRequest = _LIBRARY, *, caller: str = "alice") -> QueryResponse:
        return asyncio.run(self.service.search(request=request, caller=caller))

    @property
    def searched(self) -> list[str]:
        return [call.kwargs["target"].path for call in self.store.search.call_args_list]


def test_document_set_is_searched_and_returned() -> None:
    setup = _Setup(_set("one", _store("a")), _set("two", _store("b")))

    response = setup.search(QueryRequest(query=_QUESTION, document_set_id="two", limit=3))

    assert response.status is QueryStatus.SUCCESS
    assert [(result.document_set_id, result.data[0].document_id) for result in response.results] == [("two", "b")]
    assert response.request_id
    assert response.execution_time_ms >= 0
    assert response.additional_info.notes == [NoteCode.SQL_DISABLED]
    assert setup.store.search.call_args.kwargs["limit"] == 3


def test_default_limit_applies_when_none_is_given() -> None:
    setup = _Setup(_set("one", _store("a")), default_limit=7)
    setup.search()
    assert setup.store.search.call_args.kwargs["limit"] == 7


def test_results_stay_in_library_order() -> None:
    """Set two has the best score, but scores of two stores do not mean the same."""
    setup = _Setup(_set("one", _store("a")), _set("two", _store("b")), _set("three", _store("c")))
    assert [result.document_set_id for result in setup.search().results] == ["one", "two", "three"]


def test_only_the_first_sets_of_a_large_library_are_searched() -> None:
    setup = _Setup(_set("one", _store("a")), _set("two", _store("b")), _set("three", _store("c")), max_document_sets=2)

    response = setup.search()

    assert sorted(setup.searched) == ["a", "b"]
    assert response.additional_info.notes == [NoteCode.SQL_DISABLED, NoteCode.DOCUMENT_SET_LIMIT]
    assert response.status is QueryStatus.PARTIAL


def test_failed_store_makes_the_response_partial() -> None:
    setup = _Setup(_set("one", _store("a")), _set("two", _store("broken")))

    response = setup.search()

    assert response.status is QueryStatus.PARTIAL
    assert [result.document_set_id for result in response.results] == ["one"]
    assert response.additional_info.notes == [NoteCode.SQL_DISABLED, NoteCode.STORE_FAILED]
    assert "hunter2" not in repr(response)


def test_error_when_every_searched_store_failed() -> None:
    skipped = _store("a", connection="not-configured")
    response = _Setup(_set("one", _store("broken"), skipped)).search()

    assert response.status is QueryStatus.ERROR
    assert response.results == []
    assert response.additional_info.notes == [
        NoteCode.CONNECTION_NOT_CONFIGURED,
        NoteCode.SQL_DISABLED,
        NoteCode.STORE_FAILED,
    ]


def test_skipped_store_makes_the_response_partial() -> None:
    response = _Setup(_set("one", _store("a"), _store("b", connection="not-configured"))).search()

    assert response.status is QueryStatus.PARTIAL
    assert len(response.results) == 1
    assert response.additional_info.notes == [NoteCode.CONNECTION_NOT_CONFIGURED, NoteCode.SQL_DISABLED]


def test_partial_when_every_store_is_skipped() -> None:
    response = _Setup(_set("one", _store("a", connection="not-configured"))).search()

    assert response.status is QueryStatus.PARTIAL
    assert response.results == []
    assert response.additional_info.notes == [
        NoteCode.CONNECTION_NOT_CONFIGURED,
        NoteCode.SQL_DISABLED,
        NoteCode.NO_STORES_ATTEMPTED,
    ]


@pytest.mark.parametrize(
    ("derivatives", "notes"),
    [
        ([], [NoteCode.NO_STORES_FOUND]),
        ([_set("one"), _set("two")], [NoteCode.NO_VECTOR_STORE, NoteCode.SQL_DISABLED, NoteCode.NO_STORES_FOUND]),
    ],
)
def test_library_without_stores_is_a_success(derivatives: list[DocumentSetDerivative], notes: list[NoteCode]) -> None:
    response = _Setup(*derivatives).search()

    assert response.status is QueryStatus.SUCCESS
    assert response.results == []
    assert response.additional_info.notes == notes


def test_notes_that_leave_nothing_out_keep_the_success_status() -> None:
    conflict = DerivativeConflict(provider="opensearch", kind="embedding_model")
    response = _Setup(_set("one", _store("a"), conflicts=[conflict]), _set("two")).search()

    assert response.status is QueryStatus.SUCCESS
    assert response.additional_info.notes == [
        NoteCode.EMBEDDING_CONFLICT,
        NoteCode.SQL_DISABLED,
        NoteCode.NO_VECTOR_STORE,
    ]


def test_answer_is_written_from_the_results_of_all_sets() -> None:
    model = AsyncMock(**{"chat.return_value": "Because."})
    response = _Setup(_set("one", _store("a")), _set("two", _store("b")), model=model).search()

    assert response.generated_text == "Because."
    prompt = model.chat.call_args.kwargs["messages"][-1]["content"]
    assert prompt.index("text of a") < prompt.index("text of b")


def test_failed_answer_keeps_the_results() -> None:
    model = AsyncMock(**{"chat.side_effect": RuntimeError})
    response = _Setup(_set("one", _store("a")), model=model).search()

    assert response.status is QueryStatus.PARTIAL
    assert response.generated_text is None
    assert len(response.results) == 1


def test_protected_set_is_searched_as_the_caller() -> None:
    setup = _Setup(_set("one", _store("a"), protected=True))
    setup.search(caller="bob")
    assert setup.store.search.call_args.kwargs["target"].acl_user == "bob"


def test_unknown_library_is_reported() -> None:
    setup = _Setup()
    setup.resolver.list_for_library.side_effect = DocpipeException("not found", status_code=404)
    with pytest.raises(DocpipeException):
        setup.search()


class TestCache:
    """A response is reused only for the same caller, request and document set state."""

    def test_repeated_request_is_answered_from_the_cache(self) -> None:
        setup = _Setup(_set("one", _store("a")))

        first = setup.search()
        second = setup.search()

        assert setup.searched == ["a"]
        assert second.results == first.results
        assert second.request_id != first.request_id

    @pytest.mark.parametrize(
        "request_",
        [
            QueryRequest(query="another question", document_library_id="lib"),
            QueryRequest(query=_QUESTION, document_library_id="lib", limit=3),
            QueryRequest(query=_QUESTION, document_library_id="other"),
            QueryRequest(query=_QUESTION, document_set_id="one"),
        ],
    )
    def test_other_request_searches_again(self, request_: QueryRequest) -> None:
        setup = _Setup(_set("one", _store("a")))
        setup.search()
        setup.search(request_)
        assert setup.searched == ["a", "a"]

    def test_other_caller_searches_again(self) -> None:
        setup = _Setup(_set("one", _store("a")))
        setup.search(caller="alice")
        setup.search(caller="bob")
        assert setup.searched == ["a", "a"]

    @pytest.mark.parametrize(
        "changed",
        [
            _set("one", _store("a"), updated_at=datetime(2026, 1, 1, tzinfo=UTC)),
            _set("one", _store("a"), protected=True),
        ],
    )
    def test_changed_document_set_searches_again(self, changed: DocumentSetDerivative) -> None:
        setup = _Setup(_set("one", _store("a")))
        setup.search()
        setup.resolver.list_for_library.return_value = [changed]
        setup.search()
        assert setup.searched == ["a", "a"]

    def test_disable_cache_neither_reads_nor_writes(self) -> None:
        setup = _Setup(_set("one", _store("a")))
        uncached = QueryRequest(query=_QUESTION, document_library_id="lib", disable_cache=True)

        setup.search(uncached)
        setup.search()
        setup.search(uncached)

        assert setup.searched == ["a", "a", "a"]

    def test_partial_response_is_not_cached(self) -> None:
        setup = _Setup(_set("one", _store("a"), _store("broken")))
        setup.search()
        setup.search()
        assert setup.searched.count("a") == 2

    def test_cache_can_be_switched_off(self) -> None:
        setup = _Setup(_set("one", _store("a")), cache={"enabled": False})
        setup.search()
        setup.search()
        assert setup.searched == ["a", "a"]


class TestTables:
    """Tables of document sets are queried next to their vector stores."""

    def test_rows_come_before_the_hits(self) -> None:
        setup = _Setup(
            _set("one", _store("a")), _set("two", _store("b")), tables={"one": _rows("one"), "two": _rows("two")}
        )

        response = setup.search()

        assert response.status is QueryStatus.SUCCESS
        assert response.additional_info.notes == []
        first, second, *hits = response.results
        assert isinstance(first, SqlResultItem)
        assert isinstance(second, SqlResultItem)
        assert (first.document_set_ids, second.document_set_ids) == (["one"], ["two"])
        assert [item.document_set_id for item in hits if isinstance(item, ResultItem)] == ["one", "two"]

    def test_table_and_store_are_searched_at_the_same_time(self) -> None:
        setup = _Setup(_set("one", _store("a")), tables={})
        store_reached = asyncio.Event()

        async def _query(**_: Any) -> SqlOutcome:
            # Hangs if the vector search only starts after the query.
            await asyncio.wait_for(store_reached.wait(), 5)
            return _rows("one")

        async def _search() -> QueryResponse:
            loop = asyncio.get_running_loop()
            find = setup.store.search.side_effect

            def _find(**arguments: Any) -> list[Hit]:
                loop.call_soon_threadsafe(store_reached.set)
                return find(**arguments)

            setup.store.search.side_effect = _find
            return await setup.service.search(request=_LIBRARY, caller="alice")

        setup.sql.query.side_effect = _query

        assert len(asyncio.run(_search()).results) == 2

    @pytest.mark.parametrize("correlatable", [True, False])
    def test_id_is_requested_when_a_store_can_be_joined(self, correlatable: bool) -> None:
        store = replace(_store("a"), correlatable=correlatable)
        setup = _Setup(_set("one", store), tables={"one": _rows("one")})

        setup.search()

        setup.sql.query.assert_awaited_once_with(document_set_id="one", question=_QUESTION, correlatable=correlatable)

    def test_protected_set_is_not_queried(self) -> None:
        setup = _Setup(_set("one", _store("a"), protected=True), _set("two"), tables={"two": _rows("two")})

        response = setup.search()

        assert [call.kwargs["document_set_id"] for call in setup.sql.query.call_args_list] == ["two"]
        assert response.status is QueryStatus.PARTIAL
        assert NoteCode.ACL_PROTECTED_STORE_SKIPPED in response.additional_info.notes

    def test_disabled_sql_is_informational_and_the_response_is_cached(self) -> None:
        setup = _Setup(_set("one", _store("a")))

        assert setup.search().status is QueryStatus.SUCCESS
        setup.search()

        assert setup.searched == ["a"]

    @pytest.mark.parametrize("stores", [[], [_store("a")]])
    def test_declined_question_is_no_failure_and_the_response_is_cached(self, stores: list[Any]) -> None:
        setup = _Setup(_set("one", *stores), tables={"one": SqlOutcome(note=NoteCode.SQL_NOT_APPLICABLE)})

        assert setup.search().status is QueryStatus.SUCCESS
        response = setup.search()

        assert NoteCode.SQL_NOT_APPLICABLE in response.additional_info.notes
        assert len(setup.searched) == len(stores)

    def test_failed_query_keeps_the_hits(self) -> None:
        setup = _Setup(_set("one", _store("a")), tables={"one": SqlOutcome(note=NoteCode.SQL_FAILED)})

        response = setup.search()
        setup.search()

        assert response.status is QueryStatus.PARTIAL
        assert [item.document_set_id for item in response.results] == ["one"]
        assert response.additional_info.notes == [NoteCode.SQL_FAILED]
        # A partial response is not cached.
        assert setup.searched == ["a", "a"]

    def test_failed_store_keeps_the_rows(self) -> None:
        response = _Setup(_set("one", _store("broken")), tables={"one": _rows("one")}).search()

        assert response.status is QueryStatus.PARTIAL
        assert response.additional_info.notes == [NoteCode.STORE_FAILED]
        assert len(response.results) == 1

    def test_error_when_the_store_and_the_query_failed(self) -> None:
        response = _Setup(_set("one", _store("broken")), tables={"one": SqlOutcome(note=NoteCode.SQL_TIMEOUT)}).search()

        assert response.status is QueryStatus.ERROR
        assert response.additional_info.notes == [NoteCode.SQL_TIMEOUT, NoteCode.STORE_FAILED]

    @pytest.mark.parametrize("note", [NoteCode.SQL_UNSUPPORTED_BACKEND, NoteCode.SQL_TARGET_INVALID])
    def test_set_without_a_usable_table_was_not_attempted(self, note: NoteCode) -> None:
        response = _Setup(_set("one", _store("broken")), tables={"one": SqlOutcome(note=note)}).search()

        assert response.status is QueryStatus.ERROR
        response = _Setup(_set("one"), tables={"one": SqlOutcome(note=note)}).search()
        assert response.status is QueryStatus.PARTIAL
        assert response.additional_info.notes == [NoteCode.NO_VECTOR_STORE, note, NoteCode.NO_STORES_FOUND]

    def test_dropped_rows_make_the_response_partial(self) -> None:
        response = _Setup(_set("one"), tables={"one": _rows("one", truncated=True)}).search()

        assert response.status is QueryStatus.PARTIAL
        assert response.additional_info.notes == [NoteCode.NO_VECTOR_STORE, NoteCode.SQL_ROWS_TRUNCATED]

    def test_query_without_matches_is_a_success(self) -> None:
        response = _Setup(_set("one"), tables={"one": _rows("one", rows=[])}).search()

        assert response.status is QueryStatus.SUCCESS
        [item] = response.results
        assert item.rows == []


def test_telemetry_holds_only_counts_and_statuses(monkeypatch: pytest.MonkeyPatch) -> None:
    telemetry = MagicMock()
    telemetry.span.side_effect = lambda name: nullcontext(name)
    for module in (search_service, vector_retriever):
        monkeypatch.setattr(module, "get_telemetry_service", lambda: telemetry)

    _Setup(_set("one", _store("a")), _set("two", _store("broken"))).search()

    attributes = [(call.kwargs["span"], *call.args) for call in telemetry.set_span_attribute.call_args_list]
    assert sorted(attributes) == [
        ("retrieval.search", "retrieval.result_count", 1),
        ("retrieval.search", "retrieval.status", "partial"),
        ("retrieval.store_search", "retrieval.hit_count", 0),
        ("retrieval.store_search", "retrieval.hit_count", 1),
        ("retrieval.store_search", "retrieval.status", "error"),
        ("retrieval.store_search", "retrieval.status", "success"),
    ]
    metric = telemetry.record_retrieval_search.call_args.kwargs
    assert metric["status"] == "partial"
    assert metric["duration_seconds"] >= 0


def test_search_that_raises_is_counted_as_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    telemetry = MagicMock()
    monkeypatch.setattr(search_service, "get_telemetry_service", lambda: telemetry)
    setup = _Setup()
    setup.resolver.list_for_library.side_effect = DocpipeException("not found", status_code=404)

    with pytest.raises(DocpipeException):
        setup.search()

    telemetry.record_retrieval_search.assert_called_once()
    assert telemetry.record_retrieval_search.call_args.kwargs["status"] == "error"


def test_disabled_agent_is_refused_and_a_search_still_works() -> None:
    setup = _Setup(_set("one", _store("a")))

    with pytest.raises(AgentDisabledException):
        asyncio.run(setup.service.ask_agent(request=_LIBRARY, caller="alice", steps=[]))

    assert setup.searched == []
    assert setup.search().status is QueryStatus.SUCCESS
