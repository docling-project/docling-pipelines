# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Runs searches in the background, for clients that submit a question and poll for the answer."""

import asyncio
import uuid
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from docpipe.core.retrieval.domain.exceptions import QueryNotFoundException, QueueFullException, SearchFailedException
from docpipe.core.retrieval.domain.models.agent import AgentStep
from docpipe.core.retrieval.domain.models.query import QueryResponse
from docpipe.core.retrieval.factories.config import AsyncQueueConfig
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger()


@dataclass(frozen=True, kw_only=True)
class _Job:
    """A search, the user who submitted it, and the list that its steps are added to."""

    owner: str
    task: asyncio.Task[QueryResponse]
    steps: Sequence[AgentStep]


class SearchJobQueue:
    """Keeps jobs in this process, so a poll must reach the replica that took the submit.

    Use it from one event loop only. No method awaits while it changes the jobs, so it needs no lock.
    """

    def __init__(self, *, config: AsyncQueueConfig) -> None:
        self._config = config
        self._pending: dict[str, _Job] = {}
        self._finished: dict[str, _Job] = {}
        self._expiry_timers: dict[str, asyncio.TimerHandle] = {}

    def submit(
        self,
        *,
        owner: str,
        search: Callable[[], Coroutine[Any, Any, QueryResponse]],
        steps: Sequence[AgentStep] = (),
    ) -> str:
        """Start a search and return the ID to poll for. ``steps`` is the list that the search adds its steps to.

        Raises:
            QueueFullException: If too many searches are pending. The search is not started.
        """
        if len(self._pending) >= self._config.max_depth:
            raise QueueFullException

        query_id = str(uuid.uuid4())
        task = asyncio.create_task(search())
        self._pending[query_id] = _Job(owner=owner, task=task, steps=steps)
        task.add_done_callback(partial(self._finish, query_id))
        return query_id

    def poll(self, *, owner: str, query_id: str) -> QueryResponse | None:
        """Return the response, or None while the search is running.

        Raises:
            QueryNotFoundException: If the ID is unknown or expired, or belongs to another user.
            SearchFailedException: If the search failed.
        """
        job = self._find(owner=owner, query_id=query_id)
        if not job.task.done():
            return None
        if job.task.cancelled() or job.task.exception():
            raise SearchFailedException
        return job.task.result()

    def steps(self, *, owner: str, query_id: str) -> Sequence[AgentStep]:
        """Return the steps that the search has started so far.

        Raises:
            QueryNotFoundException: If the ID is unknown or expired, or belongs to another user.
        """
        return self._find(owner=owner, query_id=query_id).steps

    async def shutdown(self) -> None:
        """Cancel the running searches and wait until they have stopped."""
        tasks = [job.task for job in self._pending.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _find(self, *, owner: str, query_id: str) -> _Job:
        """Return the job of this user. One of another user looks like an unknown one."""
        job = self._pending.get(query_id) or self._finished.get(query_id)
        if job is None or job.owner != owner:
            raise QueryNotFoundException
        return job

    def _finish(self, query_id: str, task: asyncio.Task[QueryResponse]) -> None:
        """Keep a finished job until it expires or newer ones push it out."""
        self._finished[query_id] = self._pending.pop(query_id)
        if len(self._finished) > self._config.max_results:
            oldest_id = next(iter(self._finished))
            self._forget(oldest_id)
        self._expiry_timers[query_id] = asyncio.get_running_loop().call_later(
            self._config.result_ttl_seconds, self._forget, query_id
        )

        if not task.cancelled() and (error := task.exception()):
            # The error text can hold a host, a password or the question.
            logger.error("An asynchronous search failed with %s", type(error).__name__)

    def _forget(self, query_id: str) -> None:
        """Drop a finished job and its timer."""
        del self._finished[query_id]
        self._expiry_timers.pop(query_id).cancel()
