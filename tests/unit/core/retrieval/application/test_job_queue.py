# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for searches that run in the background."""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.retrieval.application import job_queue
from docpipe.core.retrieval.application.job_queue import SearchJobQueue
from docpipe.core.retrieval.domain.exceptions import QueryNotFoundException, QueueFullException, SearchFailedException
from docpipe.core.retrieval.domain.models.query import QueryResponse, QueryStatus
from docpipe.core.retrieval.factories.config import AsyncQueueConfig

_RESPONSE = QueryResponse(request_id="r", status=QueryStatus.SUCCESS, execution_time_ms=1)


async def _search() -> QueryResponse:
    return _RESPONSE


async def _settle() -> None:
    """Let started searches run to their end or to their next wait."""
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_poll_returns_the_response_once_the_search_is_done() -> None:
    release = asyncio.Event()

    async def _wait() -> QueryResponse:
        await release.wait()
        return _RESPONSE

    queue = SearchJobQueue(config=AsyncQueueConfig())
    query_id = queue.submit(owner="alice", search=_wait)
    await _settle()
    assert queue.poll(owner="alice", query_id=query_id) is None

    release.set()
    await _settle()
    assert queue.poll(owner="alice", query_id=query_id) == _RESPONSE


@pytest.mark.asyncio
async def test_job_of_another_user_looks_like_an_unknown_one() -> None:
    queue = SearchJobQueue(config=AsyncQueueConfig())
    query_id = queue.submit(owner="alice", search=_search)

    errors = []
    for unreadable_id in (query_id, "unknown"):
        with pytest.raises(QueryNotFoundException) as raised:
            queue.poll(owner="bob", query_id=unreadable_id)
        errors.append((raised.value.status_code, str(raised.value)))

    assert errors == [(404, "Search not found")] * 2


@pytest.mark.asyncio
async def test_failed_search_does_not_leak_its_error(monkeypatch: pytest.MonkeyPatch) -> None:
    logger = MagicMock()
    monkeypatch.setattr(job_queue, "logger", logger)

    async def _fail() -> QueryResponse:
        raise ConnectionError("search.internal refused hunter2")

    queue = SearchJobQueue(config=AsyncQueueConfig())
    query_id = queue.submit(owner="alice", search=_fail)
    await _settle()

    with pytest.raises(SearchFailedException) as raised:
        queue.poll(owner="alice", query_id=query_id)
    assert (raised.value.status_code, str(raised.value)) == (500, "The search failed")
    logger.error.assert_called_once()
    assert "hunter2" not in str(logger.mock_calls)


@pytest.mark.asyncio
async def test_full_queue_starts_no_search_until_one_has_finished() -> None:
    queue = SearchJobQueue(config=AsyncQueueConfig(max_depth=1))
    rejected = MagicMock()
    queue.submit(owner="alice", search=_search)

    with pytest.raises(QueueFullException):
        queue.submit(owner="alice", search=rejected)
    rejected.assert_not_called()

    await _settle()
    assert queue.submit(owner="alice", search=_search)


@pytest.mark.asyncio
async def test_finished_job_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()
    start = loop.time()
    monkeypatch.setattr(loop, "time", lambda: start)
    queue = SearchJobQueue(config=AsyncQueueConfig(result_ttl_seconds=900))
    query_id = queue.submit(owner="alice", search=_search)
    await _settle()

    monkeypatch.setattr(loop, "time", lambda: start + 899)
    await _settle()
    assert queue.poll(owner="alice", query_id=query_id) == _RESPONSE

    monkeypatch.setattr(loop, "time", lambda: start + 901)
    await _settle()
    with pytest.raises(QueryNotFoundException):
        queue.poll(owner="alice", query_id=query_id)


@pytest.mark.asyncio
async def test_oldest_finished_job_makes_room(monkeypatch: pytest.MonkeyPatch) -> None:
    loop = asyncio.get_running_loop()
    call_later = loop.call_later
    timers = []

    def _call_later(*args: Any) -> asyncio.TimerHandle:
        timers.append(call_later(*args))
        return timers[-1]

    monkeypatch.setattr(loop, "call_later", _call_later)
    queue = SearchJobQueue(config=AsyncQueueConfig(max_results=2))
    query_ids = []
    for _ in range(3):
        query_ids.append(queue.submit(owner="alice", search=_search))
        await _settle()

    with pytest.raises(QueryNotFoundException):
        queue.poll(owner="alice", query_id=query_ids[0])
    assert [queue.poll(owner="alice", query_id=query_id) for query_id in query_ids[1:]] == [_RESPONSE] * 2
    assert [timer.cancelled() for timer in timers] == [True, False, False]


@pytest.mark.asyncio
async def test_shutdown_stops_running_searches() -> None:
    stopped = []

    async def _never_done() -> QueryResponse:
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(True)
        return _RESPONSE

    queue = SearchJobQueue(config=AsyncQueueConfig())
    query_id = queue.submit(owner="alice", search=_never_done)
    await _settle()

    await queue.shutdown()

    assert stopped == [True]
    with pytest.raises(SearchFailedException):
        queue.poll(owner="alice", query_id=query_id)
