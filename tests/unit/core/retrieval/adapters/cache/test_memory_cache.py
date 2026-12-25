# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests for the in-memory result cache."""

import pytest

from docpipe.core.retrieval.adapters.cache.memory_cache import MemoryRetrievalCache
from docpipe.core.retrieval.domain.models.query import QueryResponse, QueryStatus
from docpipe.core.retrieval.factories.config import CacheConfig


def _response(status: QueryStatus = QueryStatus.SUCCESS) -> QueryResponse:
    return QueryResponse(request_id="r", status=status, execution_time_ms=1)


def test_response_expires() -> None:
    now = [0.0]
    cache = MemoryRetrievalCache(config=CacheConfig(ttl_seconds=10), timer=lambda: now[0])
    cache.put(key="k", response=_response())

    now[0] = 9.9
    assert cache.get(key="k") == _response()
    now[0] = 10.0
    assert cache.get(key="k") is None


def test_full_cache_drops_the_least_recently_used_response() -> None:
    cache = MemoryRetrievalCache(config=CacheConfig(max_size=2))
    cache.put(key="a", response=_response())
    cache.put(key="b", response=_response())
    cache.get(key="a")

    cache.put(key="c", response=_response())

    assert [key for key in "abc" if cache.get(key=key)] == ["a", "c"]


@pytest.mark.parametrize("status", [QueryStatus.PARTIAL, QueryStatus.ERROR])
def test_only_a_success_is_stored(status: QueryStatus) -> None:
    cache = MemoryRetrievalCache(config=CacheConfig())

    cache.put(key="k", response=_response(status))

    assert cache.get(key="k") is None
