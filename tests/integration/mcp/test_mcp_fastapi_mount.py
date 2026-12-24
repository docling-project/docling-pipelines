# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Integration tests for mounting Flow MCP at ``/mcp`` inside FastAPI."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastmcp import Context

from docpipe.api.main import app
from docpipe.mcp.server import create_server, mount_mcp_routes

_INIT_PAYLOAD = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}


def _initialize_session(*, client: TestClient, headers: dict[str, str] | None = None) -> tuple[str, dict[str, str]]:
    """Initialize a Streamable HTTP MCP session and return ``(session_id, response_headers)``."""
    resp = client.post(
        "/mcp", headers={"Accept": "application/json, text/event-stream", **(headers or {})}, json=_INIT_PAYLOAD
    )
    assert resp.status_code == 200
    session_id = resp.headers.get("mcp-session-id")
    assert session_id
    return session_id, dict(resp.headers)


def test_fastapi_app_serves_mcp_endpoint_and_keeps_rest_routes(monkeypatch):
    """Main FastAPI app mounts ``/mcp``, exposes Mcp-Session-Id via CORS, and unmounts on shutdown."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        not_found = client.get("/nonexistent-path")
        assert not_found.status_code == 404 and not_found.json()["errors"][0]["code"] == "not_found"

        session_id, resp_headers = _initialize_session(client=client, headers={"Origin": "http://localhost:3000"})
        assert "Mcp-Session-Id" in resp_headers.get("access-control-expose-headers", "")

        call_resp = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream", "mcp-session-id": session_id},
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "greeting", "arguments": {}}},
        )
        assert call_resp.status_code == 200 and "Hello, world! Current date and time: " in call_resp.text

    assert all(getattr(route, "path", None) != "/mcp" for route in app.router.routes)


def test_fastapi_app_skips_mcp_mount_when_auth_enabled_without_oidc(monkeypatch):
    """With DOCPIPE_AUTH_ENABLED=true and no OIDC config, API starts normally and skips ``/mcp``."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    for key in (
        "DOCPIPE_MCP_OAUTH_ISSUER_URL",
        "DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL",
        "DOCPIPE_MCP_OAUTH_JWKS_URI",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/health").status_code == 200
        assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 404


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
        session_id, _ = _initialize_session(client=client)
        call_resp = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream", "mcp-session-id": session_id},
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "progress_probe", "arguments": {}, "_meta": {"progressToken": "tok-1"}},
            },
        )
        assert call_resp.status_code == 200
        assert "text/event-stream" in call_resp.headers.get("content-type", "")
        assert all(text in call_resp.text for text in ("notifications/progress", "halfway", "complete", "done"))


def test_mount_mcp_routes_enforces_transport_security_and_oauth_metadata(monkeypatch):
    """Main FastAPI app enforces Host/Origin allowlists, OIDC Bearer auth, and RFC 9728 metadata."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "https://auth.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "https://mcp.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_JWKS_URI", "https://auth.example.com/.well-known/jwks.json")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_HOSTS", "mcp.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_ALLOWED_ORIGINS", "https://app.example.com")
    monkeypatch.setattr("docpipe.api.main._start_bff", lambda: (None, ""))

    with TestClient(app, base_url="https://mcp.example.com", follow_redirects=False) as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200 and meta.json()["resource"] == "https://mcp.example.com/mcp"
        assert client.options("/.well-known/oauth-protected-resource/mcp").status_code == 200

        list_req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        assert client.post("/mcp", headers={"Host": "evil.example.com"}, json=list_req).status_code == 421
        assert client.post("/mcp", headers={"Origin": "https://evil.example.com"}, json=list_req).status_code == 403

        unauth = client.post("/mcp", headers={"Origin": "https://app.example.com"}, json=list_req)
        assert unauth.status_code == 401 and "Bearer" in unauth.headers.get("www-authenticate", "")

    assert all(
        getattr(route, "path", None) != "/mcp" and not str(getattr(route, "path", "")).startswith("/.well-known/")
        for route in app.router.routes
    )
