# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``docpipe.mcp.server``."""

import pytest
from mcp.types import TextContent

from docpipe.mcp import create_server


@pytest.mark.asyncio
async def test_server_exposes_and_calls_greeting(monkeypatch: pytest.MonkeyPatch):
    """create_server registers ``greeting`` and returns hello world with a timestamp."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    server = create_server()

    tools = await server.list_tools()
    assert [tool.name for tool in tools] == ["greeting"]

    result = await server.call_tool("greeting", {})
    assert not result.is_error
    block = result.content[0]
    assert isinstance(block, TextContent)
    assert block.text.startswith("Hello, world! Current date and time: ")
