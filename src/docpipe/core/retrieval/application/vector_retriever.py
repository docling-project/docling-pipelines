# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Searches the planned vector stores for a question."""

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from docpipe.core.retrieval.domain.models.query import Hit, ResultItem
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel, VectorStoreTarget
from docpipe.core.retrieval.domain.ports.query_embedder_port import QueryEmbedderPort
from docpipe.core.retrieval.domain.ports.reranker_port import RerankerPort
from docpipe.core.retrieval.domain.ports.vector_store_port import VectorStoreQueryPort
from docpipe.core.retrieval.factories.config import RetrievalConfig
from docpipe.utils.infrastructure.logging import get_logger
from docpipe.utils.infrastructure.telemetry_service import get_telemetry_service

logger = get_logger()


@dataclass(frozen=True, kw_only=True)
class SearchOutcome:
    """One result for each store with hits, in the order of the targets, and how many stores failed."""

    results: list[ResultItem]
    failed_stores: int


class VectorRetriever:
    """Searches stores at the same time; one that fails does not stop the others.

    Create it once per process, because all requests share its limit on concurrent searches.
    """

    def __init__(
        self,
        *,
        embedder: QueryEmbedderPort,
        adapters: Mapping[str, VectorStoreQueryPort],
        config: RetrievalConfig,
        reranker: RerankerPort | None = None,
    ) -> None:
        self._embedder = embedder
        self._adapters = adapters
        self._reranker = reranker
        self._rerank_candidates = config.vector.rerank_candidates
        self._focus_documents = config.vector.focus_documents
        self._focus_sections = config.vector.focus_sections
        self._timeout_seconds = config.search_timeout_seconds
        self._search_slots = asyncio.Semaphore(config.max_concurrent_searches)

    async def search(
        self, *, targets: Sequence[VectorStoreTarget], query: str, limit: int, document_id: str | None = None
    ) -> SearchOutcome:
        """Return at most ``limit`` hits from each store, best first, then more sections of the best documents.

        With a ``document_id``, only hits of this document are returned.
        """
        models = list({target.embedding for target in targets})
        vectors = await asyncio.gather(*(self._embed(model=model, query=query) for model in models))
        vector_by_model = dict(zip(models, vectors, strict=True))

        hits_by_store = await asyncio.gather(
            *(
                self._search_store(
                    target=target,
                    query=query,
                    query_vector=vector_by_model[target.embedding],
                    limit=limit,
                    document_id=document_id,
                )
                for target in targets
            )
        )
        return SearchOutcome(
            results=[
                ResultItem(document_set_id=target.document_set_id, data=hits, correlatable=target.correlatable)
                for target, hits in zip(targets, hits_by_store, strict=True)
                if hits
            ],
            failed_stores=hits_by_store.count(None),
        )

    async def _embed(self, *, model: EmbeddingModel, query: str) -> list[float] | None:
        """Return the question's vector, or None when the model failed."""
        try:
            return await self._embedder.embed(model=model, text=query)
        except Exception as error:
            # Only the type is logged here and below: the text can hold a host, a password or the question.
            logger.warning("Embedding a question failed with %s", type(error).__name__)
            return None

    async def _search_store(
        self,
        *,
        target: VectorStoreTarget,
        query: str,
        query_vector: list[float] | None,
        limit: int,
        document_id: str | None,
    ) -> list[Hit] | None:
        """Return the store's best hits, or None when it failed or took too long."""
        if query_vector is None:
            return None

        telemetry = get_telemetry_service()
        deadline = time.monotonic() + self._timeout_seconds
        with telemetry.span("retrieval.store_search") as span:
            hits = await self._query_store(
                target=target,
                query=query,
                query_vector=query_vector,
                limit=limit,
                timeout_seconds=self._timeout_seconds,
                document_ids=(document_id,) if document_id else (),
            )
            if hits and document_id:
                # A store can compare IDs loosely, for example word by word or without regard to case.
                hits = [hit for hit in hits if hit.document_id == document_id]
            elif hits:
                hits = hits + await self._more_sections(
                    target=target, query=query, query_vector=query_vector, hits=hits, deadline=deadline
                )
            telemetry.set_span_attribute("retrieval.status", "error" if hits is None else "success", span=span)
            telemetry.set_span_attribute("retrieval.hit_count", len(hits or []), span=span)
        return hits

    async def _more_sections(
        self, *, target: VectorStoreTarget, query: str, query_vector: list[float], hits: list[Hit], deadline: float
    ) -> list[Hit]:
        """Search again inside the documents of the best hits, in the time that the first search has left.

        Documents of one kind share their wording, so the section with the answer can rank below similar sections of
        other documents, even when its own document was found.
        """
        ranked_ids = dict.fromkeys(hit.document_id for hit in hits if hit.document_id)
        document_ids = list(ranked_ids)[: self._focus_documents]
        seconds_left = deadline - time.monotonic()
        if not document_ids or seconds_left <= 0:
            return []
        try:
            # This limits the wait for a search slot as well.
            async with asyncio.timeout(seconds_left):
                found = await self._query_store(
                    target=target,
                    query=query,
                    query_vector=query_vector,
                    # The sections that are already known come back as well.
                    limit=self._focus_sections + len(hits),
                    timeout_seconds=seconds_left,
                    document_ids=document_ids,
                )
        except TimeoutError:
            return []

        known = {(hit.document_id, hit.text) for hit in hits}
        new_hits = []
        for hit in found or []:
            section = (hit.document_id, hit.text)
            if hit.document_id in document_ids and section not in known:
                known.add(section)
                new_hits.append(hit)
        return new_hits[: self._focus_sections]

    async def _query_store(
        self,
        *,
        target: VectorStoreTarget,
        query: str,
        query_vector: list[float],
        limit: int,
        timeout_seconds: float,
        document_ids: Sequence[str] = (),
    ) -> list[Hit] | None:
        """Query the store once a search slot is free, and rerank what it returns."""
        candidates = limit if self._reranker is None else max(limit, self._rerank_candidates)
        await self._search_slots.acquire()
        call = asyncio.create_task(
            asyncio.to_thread(
                self._adapters[target.provider].search,
                target=target,
                query_vector=query_vector,
                query_text=query,
                limit=candidates,
                timeout_seconds=timeout_seconds,
                document_ids=document_ids,
            )
        )
        call.add_done_callback(self._release_slot)
        try:
            # The timeout starts once a slot is free, so a busy server does not fail searches that only waited.
            async with asyncio.timeout(timeout_seconds):
                # A thread cannot be stopped, so the call goes on after a timeout and keeps its slot until it ends.
                hits = await asyncio.shield(call)
        except Exception as error:
            logger.warning(
                "Searching a %s store of document set %s failed with %s",
                target.provider,
                target.document_set_id,
                type(error).__name__,
            )
            return None
        return await self._best_hits(query=query, hits=hits, limit=limit)

    def _release_slot(self, call: asyncio.Task[list[Hit]]) -> None:
        """Free the slot of a store call that has ended."""
        self._search_slots.release()
        if not call.cancelled():
            # Reading the error of an abandoned call keeps asyncio from logging it, with the host it can hold.
            call.exception()

    async def _best_hits(self, *, query: str, hits: list[Hit], limit: int) -> list[Hit]:
        """Rerank the hits when a reranker is set, and keep the store's order when it fails or takes too long."""
        if self._reranker is None or not hits:
            return hits[:limit]
        try:
            async with asyncio.timeout(self._timeout_seconds):
                # A copy, because a reranker may sort the list before it fails.
                return await self._reranker.rerank(query=query, hits=list(hits), limit=limit)
        except Exception as error:
            logger.warning("Reranking failed with %s, keeping the original order", type(error).__name__)
            return hits[:limit]
