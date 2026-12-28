# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Asks the configured model for an answer."""

import asyncio
from typing import Any

from docpipe.core.adapters.llm_adapter_factory import LLMAdapterFactory
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort, ToolChatReply
from docpipe.core.retrieval.adapters.vector.client_logs import muted_client_logs
from docpipe.core.retrieval.domain.ports.inference_port import InferencePort
from docpipe.core.retrieval.domain.ports.tool_calling_port import ToolCallingPort
from docpipe.core.retrieval.factories.config import LLMConfig


class InferenceBridge(InferencePort, ToolCallingPort):
    """Calls the model from ``retrieval.llm`` without blocking the event loop."""

    def __init__(self, *, config: LLMConfig) -> None:
        self._adapter = LLMAdapterFactory.create_inference_adapter(
            provider=config.provider, model_id=config.model_id, provider_config=config.provider_config
        )

    @property
    def can_call_tools(self) -> bool:
        """Whether the configured provider supports ``chat_with_tools``."""
        return isinstance(self._adapter, LLMToolCallingPort)

    async def chat(self, *, messages: list[dict[str, str]]) -> str:
        """Return the model's reply."""
        return await asyncio.to_thread(self._chat, messages=messages)

    def _chat(self, *, messages: list[dict[str, str]]) -> str:
        """Chat in the current thread, keeping the messages and the server address out of the logs."""
        with muted_client_logs():
            return self._adapter.chat(messages=messages)

    async def chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float
    ) -> ToolChatReply:
        """Return the model's next turn."""
        return await asyncio.to_thread(
            self._chat_with_tools, messages=messages, tools=tools, timeout_seconds=timeout_seconds
        )

    def _chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float
    ) -> ToolChatReply:
        """Send one request in the current thread, with the same care for the logs."""
        if not isinstance(self._adapter, LLMToolCallingPort):
            raise TypeError("The configured provider cannot call tools")
        with muted_client_logs():
            return self._adapter.chat_with_tools(messages=messages, tools=tools, timeout_seconds=timeout_seconds)
