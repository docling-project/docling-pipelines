# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Keeps cluster addresses and query text out of the logs during a search."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

# The store clients log request URLs, and OpenSearch logs request bodies at DEBUG.
_CLIENT_LOGGERS = frozenset({"docpipe", "opensearch", "urllib3", "httpx", "httpcore", "pymilvus", "weaviate-client"})

_muted: ContextVar[bool] = ContextVar("retrieval_client_logs_muted", default=False)


class _MuteFilter(logging.Filter):
    """Drops records from the searching thread only, so ingestion keeps its logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Let a record through unless this thread is inside a search."""
        return not _muted.get()


_MUTE_FILTER = _MuteFilter()


@contextmanager
def muted_client_logs() -> Iterator[None]:
    """Silence the store clients for the current thread."""
    # A logger's filter does not cover its children, and clients create loggers as they are imported.
    for name in list(logging.root.manager.loggerDict):
        if name.partition(".")[0] in _CLIENT_LOGGERS:
            logging.getLogger(name).addFilter(_MUTE_FILTER)

    token = _muted.set(True)
    try:
        yield
    finally:
        _muted.reset(token)
