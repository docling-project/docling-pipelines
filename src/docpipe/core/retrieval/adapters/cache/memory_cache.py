# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Keeps search responses in the memory of this process."""

import threading
import time
from collections.abc import Callable

from cachetools import TTLCache

from docpipe.core.retrieval.domain.models.query import QueryResponse, QueryStatus
from docpipe.core.retrieval.domain.ports.cache_port import RetrievalCachePort
from docpipe.core.retrieval.factories.config import CacheConfig


class MemoryRetrievalCache(RetrievalCachePort):
    """Drops a response when it is too old, or the least recently used one when the cache is full."""

    def __init__(self, *, config: CacheConfig, timer: Callable[[], float] = time.monotonic) -> None:
        self._responses: TTLCache[str, QueryResponse] = TTLCache(
            maxsize=config.max_size, ttl=config.ttl_seconds, timer=timer
        )
        # TTLCache changes its order on reads too, so both methods need the lock.
        self._lock = threading.Lock()

    def get(self, *, key: str) -> QueryResponse | None:
        """Return the cached response, or None when it is missing or expired."""
        with self._lock:
            return self._responses.get(key)

    def put(self, *, key: str, response: QueryResponse) -> None:
        """Store a response; one that is not ``success`` is ignored."""
        if response.status is not QueryStatus.SUCCESS:
            return
        with self._lock:
            self._responses[key] = response
