# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for searching the planned vector stores."""

import asyncio
import gc
import threading
import time
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from docpipe.core.retrieval.application import vector_retriever
from docpipe.core.retrieval.application.vector_retriever import SearchOutcome, VectorRetriever
from docpipe.core.retrieval.domain.models.query import Hit, ResultItem
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.factories.config import RetrievalConfig

_QUESTION = "purple giraffe"
_HITS = [Hit(document_id="a", text="A", score=0.9), Hit(document_id="b", text="B", score=0.5)]


def _target(path: str, *, model_id: str = "e5") -> VectorStoreTarget:
    return VectorStoreTarget(
        document_set_id=f"set-{path}",
        provider="opensearch",
        path=path,
        connection={"host": "h"},
        embedding=EmbeddingModel(provider="litellm", model_id=model_id),
        document_id_field="document_id",
        document_name_field="document_name",
        text_field="text",
        vector_field="vector_embeddings",
    )


def _retriever(
    *,
    search: Callable[..., list[Hit]] = lambda **_: _HITS,
    embedder: AsyncMock | None = None,
    reranker: AsyncMock | None = None,
    focus_documents: int = 0,
    focus_sections: int = 20,
    **settings: Any,
) -> tuple[VectorRetriever, MagicMock]:
    adapter = MagicMock()
    adapter.search.side_effect = search
    retriever = VectorRetriever(
        embedder=embedder or AsyncMock(**{"embed.return_value": [0.1]}),
        adapters={"opensearch": adapter},
        config=RetrievalConfig.model_validate(
            {"vector": {"focus_documents": focus_documents, "focus_sections": focus_sections}, **settings}
        ),
        reranker=reranker,
    )
    return retriever, adapter


def _search(retriever: VectorRetriever, *targets: VectorStoreTarget, limit: int = 10) -> SearchOutcome:
    return asyncio.run(retriever.search(targets=targets, query=_QUESTION, limit=limit))


@pytest.fixture
def logged(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    logger = MagicMock()
    monkeypatch.setattr(vector_retriever, "logger", logger)
    return logger


def test_each_store_gets_the_question_and_its_vector() -> None:
    retriever, adapter = _retriever(search_timeout_seconds=7)

    outcome = _search(retriever, _target("docs"), limit=5)

    assert outcome == SearchOutcome(results=[ResultItem(document_set_id="set-docs", data=_HITS)], failed_stores=0)
    adapter.search.assert_called_once_with(
        target=_target("docs"),
        query_vector=[0.1],
        query_text=_QUESTION,
        limit=5,
        timeout_seconds=7,
        document_ids=(),
    )


def test_question_is_embedded_once_for_each_model() -> None:
    embedder = AsyncMock()
    embedder.embed.side_effect = lambda *, model, text: [1.0] if model.model_id == "e5" else [2.0]
    retriever, adapter = _retriever(embedder=embedder)

    _search(retriever, _target("one"), _target("two"), _target("three", model_id="bge"))

    assert embedder.embed.await_count == 2
    vectors = {call.kwargs["target"].path: call.kwargs["query_vector"] for call in adapter.search.call_args_list}
    assert vectors == {"one": [1.0], "two": [1.0], "three": [2.0]}


def test_failed_model_fails_only_its_own_stores(logged: MagicMock) -> None:
    def _embed(*, model: EmbeddingModel, text: str) -> list[float]:
        if model.model_id == "bge":
            raise RuntimeError(f"cannot embed {text}")
        return [0.1]

    retriever, adapter = _retriever(embedder=AsyncMock(**{"embed.side_effect": _embed}))

    outcome = _search(retriever, _target("one", model_id="bge"), _target("two"))

    assert [result.document_set_id for result in outcome.results] == ["set-two"]
    assert outcome.failed_stores == 1
    assert adapter.search.call_count == 1
    assert _QUESTION not in str(logged.warning.call_args)


def test_failed_store_does_not_stop_the_others_or_leak_its_error(logged: MagicMock) -> None:
    def _fail_one(*, target: VectorStoreTarget, **_: Any) -> list[Hit]:
        if target.path == "bad":
            raise ConnectionError("https://admin:hunter2@search.internal refused")  # pragma: allowlist secret
        return _HITS

    outcome = _search(_retriever(search=_fail_one)[0], _target("bad"), _target("good"))

    assert [result.document_set_id for result in outcome.results] == ["set-good"]
    assert outcome.failed_stores == 1
    logged.warning.assert_called_once()
    assert "hunter2" not in str(logged.mock_calls)


def test_store_with_malformed_text_fails_alone(logged: MagicMock) -> None:
    def _list_as_text(*, target: VectorStoreTarget, **_: Any) -> list[Hit]:
        return [Hit(document_id="a", text=["A"], score=1)] if target.path == "bad" else _HITS  # type: ignore[arg-type]

    outcome = _search(_retriever(search=_list_as_text)[0], _target("bad"), _target("good"))

    assert [result.document_set_id for result in outcome.results] == ["set-good"]
    assert outcome.failed_stores == 1


def test_slow_store_times_out(logged: MagicMock) -> None:
    def _slow(*, target: VectorStoreTarget, **_: Any) -> list[Hit]:
        if target.path == "slow":
            time.sleep(0.5)
        return _HITS

    outcome = _search(_retriever(search=_slow, search_timeout_seconds=0.2)[0], _target("slow"), _target("fast"))

    assert [result.document_set_id for result in outcome.results] == ["set-fast"]
    assert outcome.failed_stores == 1


def test_timed_out_call_keeps_its_slot_until_it_ends(logged: MagicMock) -> None:
    may_end = threading.Event()
    slow_has_ended = []

    def _slow_first(*, target: VectorStoreTarget, **_: Any) -> list[Hit]:
        if target.path == "slow":
            may_end.wait(5)
            raise ConnectionError("search.internal refused")
        slow_has_ended.append(may_end.is_set())
        return _HITS

    retriever, adapter = _retriever(search=_slow_first, max_concurrent_searches=1, search_timeout_seconds=0.1)
    reported: list[dict[str, Any]] = []

    async def _two_searches() -> tuple[SearchOutcome, SearchOutcome]:
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _, context: reported.append(context))
        first = await retriever.search(targets=[_target("slow")], query=_QUESTION, limit=1)
        waiting = asyncio.create_task(retriever.search(targets=[_target("fast")], query=_QUESTION, limit=1))
        await asyncio.sleep(0.2)
        assert adapter.search.call_count == 1
        may_end.set()
        return first, await waiting

    first, second = asyncio.run(_two_searches())
    gc.collect()

    assert (first.failed_stores, second.failed_stores) == (1, 0)
    assert slow_has_ended == [True]
    assert reported == []


def test_two_requests_share_the_search_limit_and_waiting_does_not_time_out() -> None:
    lock = threading.Lock()
    active, peak = 0, 0

    def _count(**_: Any) -> list[Hit]:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.1)
        with lock:
            active -= 1
        return _HITS

    retriever, _ = _retriever(search=_count, max_concurrent_searches=2, search_timeout_seconds=0.3)
    targets = [_target(str(index)) for index in range(4)]

    async def _two_requests() -> list[SearchOutcome]:
        request = {"targets": targets, "query": _QUESTION, "limit": 1}
        return list(await asyncio.gather(retriever.search(**request), retriever.search(**request)))

    outcomes = asyncio.run(_two_requests())

    assert peak == 2
    assert [outcome.failed_stores for outcome in outcomes] == [0, 0]


def test_store_without_hits_has_no_result_and_did_not_fail() -> None:
    assert _search(_retriever(search=lambda **_: [])[0], _target("docs")) == SearchOutcome(results=[], failed_stores=0)


@pytest.mark.parametrize(("limit", "candidates"), [(1, 30), (50, 50)])
def test_reranker_chooses_from_more_candidates(limit: int, candidates: int) -> None:
    reranker = AsyncMock()
    reranker.rerank.return_value = [_HITS[1]]
    retriever, adapter = _retriever(reranker=reranker)

    outcome = _search(retriever, _target("docs"), limit=limit)

    assert outcome.results[0].data == [_HITS[1]]
    assert adapter.search.call_args.kwargs["limit"] == candidates
    reranker.rerank.assert_called_once_with(query=_QUESTION, hits=_HITS, limit=limit)


def test_failed_reranker_keeps_the_original_order(logged: MagicMock) -> None:
    def _sort_and_fail(*, hits: list[Hit], **_: Any) -> None:
        hits.reverse()
        raise RuntimeError(_QUESTION)

    reranker = AsyncMock()
    reranker.rerank.side_effect = _sort_and_fail
    retriever, _ = _retriever(search=lambda **_: list(_HITS), reranker=reranker)

    outcome = _search(retriever, _target("docs"), limit=1)

    assert outcome == SearchOutcome(results=[ResultItem(document_set_id="set-docs", data=_HITS[:1])], failed_stores=0)
    assert _QUESTION not in str(logged.warning.call_args)


def test_slow_reranker_keeps_the_original_order() -> None:
    async def _hang(**_: Any) -> None:
        await asyncio.sleep(60)

    reranker = AsyncMock(**{"rerank.side_effect": _hang})
    retriever, _ = _retriever(reranker=reranker, search_timeout_seconds=0.05)

    assert _search(retriever, _target("docs")).results[0].data == _HITS


class TestMoreSections:
    """The second search, inside the documents of the best hits."""

    @staticmethod
    def _hits(*ids_and_texts: str) -> list[Hit]:
        return [Hit(document_id=item[0], text=item, score=1.0) for item in ids_and_texts]

    def test_best_documents_are_searched_again_for_sections_that_are_new(self) -> None:
        def _find(*, document_ids: list[str], **_: Any) -> list[Hit]:
            return self._hits("a2", "a1", "b2", "a3") if document_ids else self._hits("a1", "b1", "a9", "c1")

        retriever, adapter = _retriever(search=_find, focus_documents=2, focus_sections=2)

        [result] = _search(retriever, _target("docs"), limit=4).results

        assert [hit.text for hit in result.data] == ["a1", "b1", "a9", "c1", "a2", "b2"]
        second_search = adapter.search.call_args.kwargs
        assert (second_search["document_ids"], second_search["limit"]) == (["a", "b"], 6)

    def test_failed_second_search_keeps_the_first_hits(self, logged: MagicMock) -> None:
        def _fail_second(*, document_ids: list[str], **_: Any) -> list[Hit]:
            if document_ids:
                raise ConnectionError("search.internal")
            return _HITS

        outcome = _search(_retriever(search=_fail_second, focus_documents=2)[0], _target("docs"))

        assert outcome == SearchOutcome(results=[ResultItem(document_set_id="set-docs", data=_HITS)], failed_stores=0)
        assert "search.internal" not in str(logged.mock_calls)

    def test_repeats_and_other_documents_take_no_place(self) -> None:
        """A store that compares IDs word by word also returns documents that only share a word."""

        def _find(*, document_ids: list[str], **_: Any) -> list[Hit]:
            return self._hits("b1", "a2", "a2", "a3") if document_ids else self._hits("a1")

        [result] = _search(_retriever(search=_find, focus_documents=1, focus_sections=3)[0], _target("docs")).results

        assert [hit.text for hit in result.data] == ["a1", "a2", "a3"]

    def test_both_searches_share_the_time_limit(self) -> None:
        def _slow(**_: Any) -> list[Hit]:
            time.sleep(0.15)
            return _HITS

        retriever, adapter = _retriever(search=_slow, focus_documents=2, search_timeout_seconds=0.2)

        async def _timed_search() -> tuple[SearchOutcome, float]:
            started = time.monotonic()
            found = await retriever.search(targets=[_target("docs")], query=_QUESTION, limit=10)
            return found, time.monotonic() - started

        # Timed inside the loop, because asyncio.run also waits for the abandoned thread.
        outcome, seconds = asyncio.run(_timed_search())

        assert outcome.results[0].data == _HITS
        assert seconds < 0.25
        assert adapter.search.call_args.kwargs["timeout_seconds"] < 0.06

    @pytest.mark.parametrize("hits", [[], [Hit(document_id=None, text="A", score=1.0)]], ids=["no hits", "no ids"])
    def test_nothing_to_search_in(self, hits: list[Hit]) -> None:
        retriever, adapter = _retriever(search=lambda **_: hits, focus_documents=2)

        _search(retriever, _target("docs"))

        adapter.search.assert_called_once()


def test_no_targets() -> None:
    assert _search(_retriever()[0]) == SearchOutcome(results=[], failed_stores=0)


def test_search_inside_a_document_returns_only_this_document() -> None:
    """The store below ignores the filter, as one that compares IDs loosely may do for some of its hits."""
    retriever, adapter = _retriever(focus_documents=2)

    outcome = asyncio.run(retriever.search(targets=[_target("docs")], query=_QUESTION, limit=5, document_id="b"))

    assert [hit.document_id for result in outcome.results for hit in result.data] == ["b"]
    adapter.search.assert_called_once()
    assert list(adapter.search.call_args.kwargs["document_ids"]) == ["b"]
