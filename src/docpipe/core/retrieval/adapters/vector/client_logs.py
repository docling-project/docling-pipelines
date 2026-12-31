# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Keeps server addresses, questions and document text out of the logs while a client is called."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_muted: ContextVar[bool] = ContextVar("retrieval_client_logs_muted", default=False)


class _MuteFilter(logging.Filter):
    """Drops what the searching thread logs, so other threads, such as ingestion, keep their logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Let a record through unless this thread is inside a search."""
        return not _muted.get()


_MUTE_FILTER = _MuteFilter()


@contextmanager
def muted_client_logs() -> Iterator[None]:
    """Silence the current thread, because store and model clients log request URLs and, at DEBUG, request bodies."""
    # The filter is on the handlers: on a logger it would miss the child loggers that clients create while connecting.
    for logger in [logging.root, *logging.root.manager.loggerDict.values()]:
        # A placeholder for a logger that does not exist yet has no handlers.
        for handler in getattr(logger, "handlers", ()):
            handler.addFilter(_MUTE_FILTER)
    if logging.lastResort is not None:
        logging.lastResort.addFilter(_MUTE_FILTER)

    token = _muted.set(True)
    try:
        yield
    finally:
        _muted.reset(token)
