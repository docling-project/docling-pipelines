# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Integration tests for mounting Flow MCP at ``/mcp`` inside FastAPI."""

from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl

from docpipe.api.main import app
from docpipe.mcp.auth import MCPOAuthConfig, build_mcp_auth
from docpipe.mcp.server import create_server, mount_mcp_routes


def test_fastapi_app_serves_mcp_endpoint_and_keeps_rest_routes(monkeypatch):
    """Main FastAPI app serves Streamable HTTP ``/mcp`` alongside ``/health`` and 404 JSON."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ENABLED", "false")
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        not_found = client.get("/nonexistent-path")
        assert not_found.status_code == 404
        assert not_found.json()["errors"][0]["code"] == "not_found"

        init_resp = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
        )
        assert init_resp.status_code == 200
        session_id = init_resp.headers.get("mcp-session-id")
        assert session_id

        call_resp = client.post(
            "/mcp",
            headers={
                "Accept": "application/json, text/event-stream",
                "mcp-session-id": session_id,
            },
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "greating", "arguments": {}},
            },
        )
        assert call_resp.status_code == 200
        assert "Hello, world! Current date and time: " in call_resp.text


def test_mount_mcp_routes_exposes_oauth_metadata_when_enabled():
    """mount_mcp_routes registers RFC 9728 metadata at root alongside ``/mcp``."""
    from contextlib import asynccontextmanager

    from fastapi import FastAPI

    auth = build_mcp_auth(
        config=MCPOAuthConfig(
            enabled=True,
            issuer_url=AnyHttpUrl("https://auth.example.com"),
            resource_server_url=AnyHttpUrl("https://mcp.example.com"),
            jwks_uri=AnyHttpUrl("https://auth.example.com/.well-known/jwks.json"),
        )
    )
    server = create_server(auth=auth)

    mcp_app = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        assert mcp_app is not None
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    test_app = FastAPI(lifespan=lifespan)
    mcp_app = mount_mcp_routes(target_app=test_app, mcp_server=server)

    with TestClient(test_app, follow_redirects=False) as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200
        assert meta.json()["resource"] == "https://mcp.example.com/mcp"

        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401
        assert "Bearer" in unauth.headers.get("www-authenticate", "")
