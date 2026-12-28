# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for chat models that can call tools."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, kw_only=True)
class ToolCall:
    """A call that the model asks for. ``arguments`` is the JSON text it wrote, which the caller has to check."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, kw_only=True)
class ToolChatReply:
    """One turn of the model: text, tool calls, or both. A token count is 0 when the provider reports none.

    ``truncated`` tells that the model ran out of tokens, so its text or its last call is not complete.
    """

    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    truncated: bool = False


class LLMToolCallingPort(ABC):
    """Chats with a model that can call tools. Not every provider can, so it is separate from the inference port."""

    @abstractmethod
    def chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float
    ) -> ToolChatReply:
        """Send one request, without a retry, so that the caller can count them.

        Args:
            messages: The conversation. The result of a call is ``{"role": "tool", "tool_call_id": ..., "content": ...}``.
            tools: Tools as ``{"type": "function", "function": {"name", "description", "parameters"}}``.
            timeout_seconds: How long to wait for the reply.

        Raises:
            ExternalServiceError: If the request fails.
        """
