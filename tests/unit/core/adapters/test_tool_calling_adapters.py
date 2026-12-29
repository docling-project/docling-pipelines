# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Tests that the adapters hand a chat with tools to their client."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from docpipe.core.adapters.litellm import LiteLLMAdapter
from docpipe.core.adapters.watsonx import WatsonXAdapter
from docpipe.core.ports.llm_tool_calling_port import LLMToolCallingPort


@pytest.mark.parametrize("adapter_class", [LiteLLMAdapter, WatsonXAdapter])
def test_adapter_delegates_to_its_client(adapter_class: Any) -> None:
    adapter = object.__new__(adapter_class)
    client = adapter.client = MagicMock()
    request = {"messages": [{"role": "user", "content": "hi"}], "tools": [], "timeout_seconds": 3}

    assert isinstance(adapter, LLMToolCallingPort)
    assert adapter.chat_with_tools(**request) is client.chat_with_tools.return_value
    client.chat_with_tools.assert_called_once_with(**request)
