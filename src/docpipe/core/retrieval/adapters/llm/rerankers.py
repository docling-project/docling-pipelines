# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Models that score how well a text answers a question.

``litellm`` and ``sentence_transformers`` are slow to import, so only the reranker that needs one does it.
"""

import asyncio
from abc import abstractmethod
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING

from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.models.query import Hit
from docpipe.core.retrieval.domain.ports.reranker_port import RerankerPort
from docpipe.core.retrieval.factories.config import RerankerConfig

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder


class _ScoringReranker(RerankerPort):
    """Sorts hits by the scores of a model, which replace the scores of the store."""

    def __init__(self, *, config: RerankerConfig) -> None:
        self._model_id = config.model_id
        self._provider_config = config.provider_config

    async def rerank(self, *, query: str, hits: list[Hit], limit: int) -> list[Hit]:
        """Return at most ``limit`` of the hits, best first."""
        scores = await self._score(query=query, texts=[hit.text or "" for hit in hits])
        scored_hits = [replace(hit, score=score) for hit, score in zip(hits, scores, strict=True)]
        return sorted(scored_hits, key=lambda hit: hit.score, reverse=True)[:limit]

    @abstractmethod
    async def _score(self, *, query: str, texts: list[str]) -> list[float]:
        """Return one score for each text, higher is better."""


class LiteLLMReranker(_ScoringReranker):
    """Calls a hosted model, such as one served by vLLM or Cohere."""

    async def _score(self, *, query: str, texts: list[str]) -> list[float]:
        """Return one score for each text, higher is better."""
        return await asyncio.to_thread(self._request, query=query, texts=texts)

    def _request(self, *, query: str, texts: list[str]) -> list[float]:
        """Send the request in the current thread, keeping the texts and the server address out of the logs."""
        import litellm

        with muted_client_logs():
            response = litellm.rerank(
                model=self._model_id, query=query, documents=list(texts), top_n=len(texts), **self._provider_config
            )
        # The results come best first, so the index tells which text a score belongs to.
        score_by_index = {result["index"]: result["relevance_score"] for result in response.results}
        return [score_by_index[index] for index in range(len(texts))]


class CrossEncoderReranker(_ScoringReranker):
    """Runs a sentence-transformers model in this process and loads it with the first question."""

    def __init__(self, *, config: RerankerConfig) -> None:
        super().__init__(config=config)
        self._model: CrossEncoder | None = None
        # The model is not safe to use from two threads. A search that stops waiting also leaves this queue.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reranker")

    async def _score(self, *, query: str, texts: list[str]) -> list[float]:
        """Return one score for each text, higher is better."""
        return await asyncio.get_running_loop().run_in_executor(self._worker, self._predict, query, texts)

    def _predict(self, query: str, texts: list[str]) -> list[float]:
        """Score in the worker thread, keeping the texts out of the logs."""
        with muted_client_logs():
            if self._model is None:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(self._model_id, **self._provider_config)
            scores = self._model.predict([(query, text) for text in texts], show_progress_bar=False)
        return [float(score) for score in scores]
