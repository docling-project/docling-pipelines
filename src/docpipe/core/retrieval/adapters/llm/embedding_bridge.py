# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Embeds questions with the model a store was built with."""

import asyncio
import threading
from dataclasses import dataclass

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel
from docpipe.core.retrieval.domain.ports.query_embedder_port import QueryEmbedderPort
from docpipe.core.retrieval.factories.config import EmbeddingsConfig


@dataclass(frozen=True, kw_only=True)
class _LoadedModel:
    """An adapter and the slots for the calls it can take at once."""

    adapter: LLMEmbeddingPort
    slots: asyncio.Semaphore


class EmbeddingBridge(QueryEmbedderPort):
    """Keeps one adapter per provider and model, because creating one can load a local model.

    The caller checks the model against ``allowed_models`` first.
    """

    def __init__(self, *, config: EmbeddingsConfig) -> None:
        self._providers = config.providers
        self._loaded: dict[EmbeddingModel, _LoadedModel] = {}
        self._lock = threading.Lock()

    async def embed(self, *, model: EmbeddingModel, text: str) -> list[float]:
        """Return the vector for a text, without blocking the event loop."""
        loaded = await asyncio.to_thread(self._load, model=model)
        # A local model is not safe to use from two threads.
        async with loaded.slots:
            return await asyncio.to_thread(self._embed, adapter=loaded.adapter, text=text)

    def _load(self, *, model: EmbeddingModel) -> _LoadedModel:
        """Return the adapter for a model, creating it on first use."""
        with self._lock:
            if model not in self._loaded:
                adapter = LLMAdapterFactory.create_embedding_adapter(
                    provider=model.provider,
                    model_id=model.model_id,
                    provider_config=self._providers.get(model.provider),
                )
                slots = asyncio.Semaphore(adapter.get_max_concurrent_requests())
                self._loaded[model] = _LoadedModel(adapter=adapter, slots=slots)
            return self._loaded[model]

    @staticmethod
    def _embed(*, adapter: LLMEmbeddingPort, text: str) -> list[float]:
        """Embed in the current thread, keeping the text and the server address out of the logs."""
        with muted_client_logs():
            return adapter.generate_embeddings(text=text)
