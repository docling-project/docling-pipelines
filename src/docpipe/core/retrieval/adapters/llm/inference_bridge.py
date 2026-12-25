# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Asks the configured model for an answer."""

import asyncio

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.retrieval.factories.config import LLMConfig


class InferenceBridge:
    """Calls the model from ``retrieval.llm`` without blocking the event loop."""

    def __init__(self, *, config: LLMConfig) -> None:
        self._adapter = LLMAdapterFactory.create_inference_adapter(
            provider=config.provider, model_id=config.model_id, provider_config=config.provider_config
        )

    async def chat(self, *, messages: list[dict[str, str]]) -> str:
        """Return the model's reply."""
        return await asyncio.to_thread(self._adapter.chat, messages=messages)
