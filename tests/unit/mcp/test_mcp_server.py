# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``docpipe.mcp.server``."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp.types import TextContent

from docpipe.exceptions.docpipe_exceptions import ConfigurationError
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


def test_create_server_fails_closed_when_auth_enabled_without_oidc(monkeypatch: pytest.MonkeyPatch):
    """Direct create_server() fails closed instead of falling back to auth=None."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_JWKS_URI", raising=False)

    with pytest.raises(ConfigurationError, match="DOCPIPE_MCP_OAUTH_ISSUER_URL"):
        create_server()


def test_mcp_entrypoint_imports_cleanly_in_fresh_process():
    """Importing docpipe.mcp and docpipe.mcp.__main__ in a clean process has no circular imports."""
    repo_src = Path(__file__).resolve().parents[3] / "src"
    env = {**os.environ, "PYTHONPATH": str(repo_src)}
    result = subprocess.run(
        [sys.executable, "-c", "import docpipe.mcp, docpipe.mcp.__main__; print('OK')"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, f"Fresh import failed:\n{result.stderr}"
    assert "OK" in result.stdout


def test_main_runs_streamable_http_server(monkeypatch: pytest.MonkeyPatch):
    """Standalone main() configures transport security and starts streamable-http transport."""
    import docpipe.mcp.__main__ as mcp_main

    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("DOCPIPE_MCP_PORT", "8099")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_HOSTS", "mcp.example.com, localhost")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_ORIGINS", "https://app.example.com")

    run_calls: list[dict[str, Any]] = []

    class _DummyServer:
        def run(self, **kwargs: Any) -> None:
            run_calls.append(kwargs)

    monkeypatch.setattr(mcp_main, "setup_logging", lambda: None)
    monkeypatch.setattr(mcp_main, "create_server", lambda *, auth: _DummyServer())

    mcp_main.main()

    assert run_calls == [
        {
            "transport": "streamable-http",
            "path": "/mcp",
            "host": "0.0.0.0",
            "port": 8099,
            "json_response": False,
            "host_origin_protection": "auto",
            "allowed_hosts": ["mcp.example.com", "localhost"],
            "allowed_origins": ["https://app.example.com"],
        }
    ]

    run_calls.clear()
    monkeypatch.setenv("DOCPIPE_MCP_HOST", "")
    monkeypatch.setenv("DOCPIPE_MCP_PORT", "")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_HOSTS", "")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_ORIGINS", "")

    mcp_main.main()

    assert run_calls == [
        {
            "transport": "streamable-http",
            "path": "/mcp",
            "host": "127.0.0.1",
            "port": 8001,
            "json_response": False,
            "host_origin_protection": "auto",
            "allowed_hosts": None,
            "allowed_origins": None,
        }
    ]
