# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Answers a question from the vector stores and tables of a document set or a library."""

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import replace
from typing import Any

from docpipe.core.assets.derivatives.domain.models.derivative import DocumentSetDerivative
from docpipe.core.assets.derivatives.domain.ports.derivative_resolver import DerivativeResolverPort
from docpipe.core.retrieval.application.agent.retrieval_agent import RetrievalAgent
from docpipe.core.retrieval.application.sql_retriever import SqlRetriever
from docpipe.core.retrieval.application.synthesizer import Synthesizer
from docpipe.core.retrieval.application.target_planner import TargetPlan, TargetPlanner
from docpipe.core.retrieval.application.vector_retriever import VectorRetriever
from docpipe.core.retrieval.domain.exceptions import AgentDisabledException
from docpipe.core.retrieval.domain.models.agent import AgentStep
from docpipe.core.retrieval.domain.models.query import (
    AdditionalInfo,
    NoteCode,
    QueryRequest,
    QueryResponse,
    QueryStatus,
    ResultItem,
    SqlResultItem,
)
from docpipe.core.retrieval.domain.models.sql import SqlOutcome
from docpipe.core.retrieval.domain.ports.cache_port import RetrievalCachePort
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.telemetry_service import get_telemetry_service

# These say something about a document set, but nothing that could be searched was left out.
_INFORMATIONAL_NOTES = {
    NoteCode.NO_VECTOR_STORE,
    NoteCode.NO_STORES_FOUND,
    NoteCode.EMBEDDING_CONFLICT,
    NoteCode.SQL_DISABLED,
    NoteCode.SQL_NOT_APPLICABLE,
    NoteCode.AGENT_NO_QUESTION,
}


class SearchService:
    """Runs a search from the data cards to the answer."""

    def __init__(
        self,
        *,
        resolver: DerivativeResolverPort,
        adapters: Mapping[str, VectorStoreQueryPort],
        retriever: VectorRetriever,
        synthesizer: Synthesizer,
        cache: RetrievalCachePort | None,
        config: RetrievalConfig,
        sql_retriever: SqlRetriever | None = None,
        agent: RetrievalAgent | None = None,
    ) -> None:
        self._resolver = resolver
        self._adapters = adapters
        self._retriever = retriever
        self._synthesizer = synthesizer
        self._cache = cache
        self._config = config
        self._sql_retriever = sql_retriever
        self._agent = agent

    @staticmethod
    def _cache_key(
        *, request: QueryRequest, limit: int, caller: str, derivatives: Sequence[DocumentSetDerivative]
    ) -> str:
        """Identify the caller, the request and the state of each document set.

        A new run or a changed access flag gives another key, so an outdated response is not found again.
        """
        sets = [(item.document_set_id, item.acl_protected, str(item.updated_at)) for item in derivatives]
        target = [request.document_library_id, request.document_set_id]
        parts = [caller, request.query.strip(), target, limit, sets]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    @staticmethod
    def _response(
        *,
        results: list[ResultItem | SqlResultItem],
        text: str | None,
        notes: Sequence[NoteCode],
        has_failed: bool,
        is_partial: bool,
    ) -> QueryResponse:
        """Build the response. A note about something that was left out makes it partial."""
        if has_failed:
            status = QueryStatus.ERROR
        elif is_partial or not _INFORMATIONAL_NOTES.issuperset(notes):
            status = QueryStatus.PARTIAL
        else:
            status = QueryStatus.SUCCESS
        return QueryResponse(
            # search() sets the ID and the time.
            request_id="",
            execution_time_ms=0,
            status=status,
            generated_text=text,
            results=results,
            additional_info=AdditionalInfo(notes=list(dict.fromkeys(notes))),
        )

    @property
    def has_agent(self) -> bool:
        """Whether ``ask_agent`` can be used."""
        return self._agent is not None

    async def search(self, *, request: QueryRequest, caller: str) -> QueryResponse:
        """Search as ``caller``, who gets only the chunks of a protected document set that name them as a reader.

        Raises:
            DocpipeException: 404 when the document set or library does not exist.
        """
        return await self._measured(search=self._cached_or_new(request=request, caller=caller))

    async def ask_agent(self, *, request: QueryRequest, caller: str, steps: list[AgentStep]) -> QueryResponse:
        """Let the agent answer in several steps, with the access of a search by ``caller``.

        Each step is added to ``steps`` when it starts, so the caller can follow the run. The response is not cached.

        Raises:
            DocpipeException: 404 when the document set or library does not exist.
            AgentDisabledException: If the agent is not available.
        """
        return await self._measured(search=self._run_agent(request=request, caller=caller, steps=steps))

    async def _measured(self, *, search: Coroutine[Any, Any, QueryResponse]) -> QueryResponse:
        """Run a search, record its time and status, and give the response an ID."""
        started = time.monotonic()
        telemetry = get_telemetry_service()
        status = QueryStatus.ERROR
        try:
            with telemetry.span("retrieval.search") as span:
                response = await search
                status = response.status
                telemetry.set_span_attribute("retrieval.status", status.value, span=span)
                telemetry.set_span_attribute("retrieval.result_count", len(response.results), span=span)
        finally:
            duration_seconds = time.monotonic() - started
            telemetry.record_retrieval_search(duration_seconds=duration_seconds, status=status.value)
        # A cached response answers a new request, so it gets an ID and a time of its own.
        return replace(response, request_id=str(uuid.uuid4()), execution_time_ms=round(duration_seconds * 1000))

    async def _cached_or_new(self, *, request: QueryRequest, caller: str) -> QueryResponse:
        """Return the cached response, or search and cache the new one."""
        # The data cards are read even for a cached response, because the key holds their state.
        derivatives = await asyncio.to_thread(self._resolve, request=request)
        limit = request.limit or self._config.default_limit
        if self._cache is None or request.disable_cache:
            return await self._search_stores(request=request, limit=limit, caller=caller, derivatives=derivatives)

        key = self._cache_key(request=request, limit=limit, caller=caller, derivatives=derivatives)
        response = self._cache.get(key=key)
        if response is None:
            response = await self._search_stores(request=request, limit=limit, caller=caller, derivatives=derivatives)
            self._cache.put(key=key, response=response)
        return response

    def _resolve(self, *, request: QueryRequest) -> list[DocumentSetDerivative]:
        """Return the document sets to search, in library order."""
        if request.document_set_id:
            return [self._resolver.get_for_document_set(document_set_id=request.document_set_id)]
        # QueryRequest guarantees that one of the two IDs is set.
        return self._resolver.list_for_library(library_id=request.document_library_id or "")

    async def _search_stores(
        self,
        *,
        request: QueryRequest,
        limit: int,
        caller: str,
        derivatives: Sequence[DocumentSetDerivative],
    ) -> QueryResponse:
        """Search the stores of the document sets and write the answer."""
        searched_sets, plans, notes = self._plan(derivatives=derivatives, caller=caller)
        targets = [target for plan in plans for target in plan.targets]
        outcome, sql_outcomes = await asyncio.gather(
            self._retriever.search(targets=targets, query=request.query, limit=limit),
            self._query_tables(document_sets=searched_sets, plans=plans, question=request.query),
        )
        queried_tables = [sql_outcome for sql_outcome in sql_outcomes if sql_outcome.attempted]

        notes.extend(sql_outcome.note for sql_outcome in sql_outcomes if sql_outcome.note)
        if not targets and not queried_tables:
            has_stores = any(item.vector_stores for item in searched_sets)
            notes.append(NoteCode.NO_STORES_ATTEMPTED if has_stores else NoteCode.NO_STORES_FOUND)
        if outcome.failed_stores:
            notes.append(NoteCode.STORE_FAILED)

        # Stay in library order: every store scores in its own way, and a hybrid score only ranks hits inside its store.
        results: list[ResultItem | SqlResultItem] = [item.result for item in queried_tables if item.result]
        results += outcome.results
        answer = await self._synthesizer.answer(query=request.query, results=results)

        attempted = len(targets) + len(queried_tables)
        failed = outcome.failed_stores + sum(item.failed for item in queried_tables)
        return self._response(
            results=results,
            text=answer.text,
            notes=notes,
            has_failed=bool(attempted) and failed == attempted,
            is_partial=answer.failed,
        )

    def _plan(
        self, *, derivatives: Sequence[DocumentSetDerivative], caller: str
    ) -> tuple[Sequence[DocumentSetDerivative], list[TargetPlan], list[NoteCode]]:
        """Return the document sets within the limit, what to search in each, and notes on what is left out."""
        searched_sets = derivatives[: self._config.max_document_sets]
        plans = [
            TargetPlanner.plan(derivative=item, config=self._config, adapters=self._adapters, caller=caller)
            for item in searched_sets
        ]
        notes = [note for plan in plans for note in plan.notes]
        if len(derivatives) > len(searched_sets):
            notes.append(NoteCode.DOCUMENT_SET_LIMIT)
        return searched_sets, plans, notes

    async def _run_agent(self, *, request: QueryRequest, caller: str, steps: list[AgentStep]) -> QueryResponse:
        """Give the agent the stores and tables that a search would use."""
        if self._agent is None:
            raise AgentDisabledException
        started = time.monotonic()
        derivatives = await asyncio.to_thread(self._resolve, request=request)
        limit = request.limit or self._config.default_limit
        document_sets, plans, notes = self._plan(derivatives=derivatives, caller=caller)
        if not any(plan.targets or plan.query_table for plan in plans):
            # There is nothing to call a tool for, and a search says why in its notes.
            return await self._search_stores(request=request, limit=limit, caller=caller, derivatives=derivatives)

        answered = await self._agent.answer(
            question=request.query, limit=limit, document_sets=document_sets, plans=plans, started=started, steps=steps
        )
        asks_nothing = NoteCode.AGENT_NO_QUESTION in answered.notes
        response = self._response(
            results=answered.results,
            text=answered.text,
            notes=[*notes, *answered.notes],
            has_failed=not (answered.text or answered.results or asks_nothing),
            is_partial=answered.text is None and not asks_nothing,
        )
        info = replace(
            response.additional_info,
            agent_steps=steps,
            agent_budget=answered.budget,
            cited_documents=answered.cited_documents,
        )
        return replace(response, additional_info=info)

    async def _query_tables(
        self, *, document_sets: Sequence[DocumentSetDerivative], plans: Sequence[TargetPlan], question: str
    ) -> list[SqlOutcome]:
        """Query the table of each document set whose plan allows it, all at the same time."""
        if self._sql_retriever is None:
            return []
        return await asyncio.gather(
            *(
                self._sql_retriever.query(
                    document_set_id=document_set.document_set_id or "",
                    question=question,
                    correlatable=any(target.correlatable for target in plan.targets),
                )
                for document_set, plan in zip(document_sets, plans, strict=True)
                if plan.query_table
            )
        )
