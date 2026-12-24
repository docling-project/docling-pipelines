# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Integration tests for mounting Flow MCP at ``/mcp`` inside FastAPI."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastmcp import Context
from pydantic import AnyHttpUrl

from docpipe.api.main import app
from docpipe.mcp.auth import MCPOAuthConfig, build_mcp_auth
from docpipe.mcp.server import create_server, mount_mcp_routes, unmount_mcp_routes


def _initialize_session(*, client: TestClient, headers: dict[str, str] | None = None) -> str:
    """Initialize a Streamable HTTP MCP session and return its session ID."""
    req_headers = {"Accept": "application/json, text/event-stream", **(headers or {})}
    init_resp = client.post(
        "/mcp",
        headers=req_headers,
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
    return session_id


def test_fastapi_app_serves_mcp_endpoint_and_keeps_rest_routes(monkeypatch):
    """Main FastAPI app mounts ``/mcp`` during lifespan and unmounts it on shutdown."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        not_found = client.get("/nonexistent-path")
        assert not_found.status_code == 404
        assert not_found.json()["errors"][0]["code"] == "not_found"

        session_id = _initialize_session(client=client)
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
                "params": {"name": "greeting", "arguments": {}},
            },
        )
        assert call_resp.status_code == 200
        assert "Hello, world! Current date and time: " in call_resp.text

    assert all(getattr(route, "path", None) != "/mcp" for route in app.router.routes)


def test_fastapi_app_skips_mcp_mount_when_auth_enabled_without_oidc(monkeypatch):
    """With DOCPIPE_AUTH_ENABLED=true and no OIDC config, API starts normally and skips ``/mcp``."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_JWKS_URI", raising=False)
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        mcp_resp = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert mcp_resp.status_code == 404


def test_fastapi_app_streams_sse_progress_notifications(monkeypatch):
    """Mounted ``/mcp`` streams ``notifications/progress`` SSE events through FastAPI middlewares."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    server = create_server(auth=None)

    @server.tool()
    async def progress_probe(ctx: Context) -> str:
        """Emit two SSE progress notifications and return a result."""
        await ctx.report_progress(progress=50, total=100, message="halfway")
        await ctx.report_progress(progress=100, total=100, message="complete")
        return "done"

    def _mount_probe(*, target_app: FastAPI):
        return mount_mcp_routes(target_app=target_app, mcp_server=server)

    monkeypatch.setattr("docpipe.mcp.server.mount_mcp_routes", _mount_probe)

    with TestClient(app, follow_redirects=False) as client:
        session_id = _initialize_session(client=client)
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
                "params": {
                    "name": "progress_probe",
                    "arguments": {},
                    "_meta": {"progressToken": "tok-1"},
                },
            },
        )
        assert call_resp.status_code == 200
        assert "text/event-stream" in call_resp.headers.get("content-type", "")
        assert "notifications/progress" in call_resp.text
        assert "halfway" in call_resp.text
        assert "complete" in call_resp.text
        assert "done" in call_resp.text


def test_mount_mcp_routes_enforces_transport_security_and_oauth_metadata(monkeypatch):
    """mount_mcp_routes enforces Host/Origin allowlists and exposes RFC 9728 metadata."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    auth = build_mcp_auth(
        config=MCPOAuthConfig(
            issuer_url=AnyHttpUrl("https://auth.example.com"),
            resource_server_url=AnyHttpUrl("https://mcp.example.com"),
            jwks_uri=AnyHttpUrl("https://auth.example.com/.well-known/jwks.json"),
        )
    )
    server = create_server(auth=auth)

    @asynccontextmanager
    async def lifespan(target_app: FastAPI):
        mounted = mount_mcp_routes(
            target_app=target_app,
            mcp_server=server,
            allowed_hosts=["mcp.example.com"],
            allowed_origins=["https://app.example.com"],
        )
        assert mounted is not None
        mcp_app, added_routes = mounted
        try:
            async with mcp_app.router.lifespan_context(mcp_app):
                yield
        finally:
            unmount_mcp_routes(target_app=target_app, routes=added_routes)

    test_app = FastAPI(lifespan=lifespan)

    with TestClient(test_app, base_url="https://mcp.example.com", follow_redirects=False) as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200
        assert meta.json()["resource"] == "https://mcp.example.com/mcp"

        meta_options = client.options("/.well-known/oauth-protected-resource/mcp")
        assert meta_options.status_code == 200

        bad_host = client.post(
            "/mcp",
            headers={"Host": "evil.example.com"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert bad_host.status_code == 421

        bad_origin = client.post(
            "/mcp",
            headers={"Origin": "https://evil.example.com"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert bad_origin.status_code == 403

        unauth = client.post(
            "/mcp",
            headers={"Origin": "https://app.example.com"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert unauth.status_code == 401
        assert "Bearer" in unauth.headers.get("www-authenticate", "")
