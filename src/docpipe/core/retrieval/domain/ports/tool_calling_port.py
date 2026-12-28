# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Port for asking a language model that can call tools."""

from abc import ABC, abstractmethod
from typing import Any

from docpipe.core.ports.llm_tool_calling_port import ToolChatReply


class ToolCallingPort(ABC):
    """Calls the model that the agent uses."""

    @abstractmethod
    async def chat_with_tools(
        self, *, messages: list[dict[str, Any]], tools: list[dict[str, Any]], timeout_seconds: float
    ) -> ToolChatReply:
        """Return the model's next turn from one request, without blocking the event loop."""
