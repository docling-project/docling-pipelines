# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Embeds questions with the model a store was built with."""

import asyncio
import threading

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.ports.llm_embedding_port import LLMEmbeddingPort
from docpipe.core.retrieval.domain.models.targets import EmbeddingModel
from docpipe.core.retrieval.factories.config import EmbeddingsConfig


class EmbeddingBridge:
    """Keeps one adapter per provider and model, because creating one can load a local model.

    The caller checks the model against ``allowed_models`` first.
    """

    def __init__(self, *, config: EmbeddingsConfig) -> None:
        self._providers = config.providers
        self._adapters: dict[tuple[str, str], LLMEmbeddingPort] = {}
        self._lock = threading.Lock()

    async def embed(self, *, model: EmbeddingModel, text: str) -> list[float]:
        """Return the vector for a text, without blocking the event loop."""
        return await asyncio.to_thread(self._embed, model=model, text=text)

    def _embed(self, *, model: EmbeddingModel, text: str) -> list[float]:
        """Embed in the current thread."""
        return self._adapter(model=model).generate_embeddings(text=text)

    def _adapter(self, *, model: EmbeddingModel) -> LLMEmbeddingPort:
        """Return the adapter for a model, creating it on first use."""
        key = (model.provider, model.model_id)
        with self._lock:
            if key not in self._adapters:
                self._adapters[key] = LLMAdapterFactory.create_embedding_adapter(
                    provider=model.provider,
                    model_id=model.model_id,
                    provider_config=self._providers.get(model.provider),
                )
            return self._adapters[key]
