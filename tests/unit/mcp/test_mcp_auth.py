# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Unit tests for ``docpipe.mcp`` OIDC auth, ``ActorContext`` mapping, and RBAC."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastmcp import FastMCP
from fastmcp.server.auth.auth import AccessToken
from pydantic import AnyHttpUrl, ValidationError
from starlette.testclient import TestClient

from docpipe.api.auth.roles import Role
from docpipe.core.models.actor_context import SYSTEM_ACTOR
from docpipe.exceptions.docpipe_exceptions import PermissionDeniedException
from docpipe.mcp.auth import MCPOAuthConfig, build_mcp_auth, require_role, resolve_mcp_actor


def _enabled_config(**overrides: object) -> MCPOAuthConfig:
    """Create an enabled ``MCPOAuthConfig`` for tests."""
    defaults: dict[str, object] = {
        "enabled": True,
        "issuer_url": AnyHttpUrl("https://auth.example.com"),
        "resource_server_url": AnyHttpUrl("https://mcp.example.com"),
        "jwks_uri": AnyHttpUrl("https://auth.example.com/.well-known/jwks.json"),
    }
    defaults.update(overrides)
    return MCPOAuthConfig(**defaults)  # type: ignore[arg-type]


def test_disabled_oauth_returns_none():
    """Disabled config (including empty-string Docker env vars) returns None."""
    assert build_mcp_auth(config=MCPOAuthConfig(enabled=False)) is None
    assert (
        build_mcp_auth(
            config=MCPOAuthConfig(
                enabled=False,
                issuer_url="",  # type: ignore[arg-type]
                resource_server_url="",  # type: ignore[arg-type]
                jwks_uri="",  # type: ignore[arg-type]
            )
        )
        is None
    )


def test_enabled_oauth_requires_urls_and_jwks():
    """Enabled OAuth requires issuer_url, resource_server_url, and jwks_uri."""
    with pytest.raises(ValidationError):
        MCPOAuthConfig(enabled=True)

    with pytest.raises(ValidationError):
        MCPOAuthConfig(
            enabled=True,
            issuer_url=AnyHttpUrl("https://auth.example.com"),
            resource_server_url=AnyHttpUrl("https://mcp.example.com"),
        )


def test_resolve_actor_unauthenticated_respects_auth_enabled(monkeypatch: pytest.MonkeyPatch):
    """Missing token returns SYSTEM_ACTOR only when both API auth and MCP OAuth are disabled."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ENABLED", "false")
    assert resolve_mcp_actor(token=None) is SYSTEM_ACTOR

    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=None)


def test_resolve_actor_maps_oidc_groups_to_role(monkeypatch: pytest.MonkeyPatch):
    """JWT claims map username and group membership to ActorContext roles."""
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_ADMIN", "mcp-admins")

    viewer_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "alice", "groups": ["other-group"]},
    )
    viewer_actor = resolve_mcp_actor(token=viewer_token)
    assert viewer_actor.username == "alice"
    assert viewer_actor.roles == frozenset({Role.VIEWER.value})
    assert not viewer_actor.is_system

    editor_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "bob", "realm_access": {"roles": ["mcp-editors"]}},
    )
    editor_actor = resolve_mcp_actor(token=editor_token)
    assert editor_actor.username == "bob"
    assert editor_actor.roles == frozenset({Role.EDITOR.value})


def test_resolve_actor_rejects_reserved_username():
    """Reserved principal names in JWT claims are rejected."""
    bad_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "<system>", "groups": ["mcp-admins"]},
    )
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=bad_token)


def test_http_oauth_enforces_bearer_scopes_metadata_and_rbac(monkeypatch: pytest.MonkeyPatch):
    """FastMCP HTTP enforces RS256 Bearer auth, scopes, and Viewer vs Editor RBAC."""
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    auth = build_mcp_auth(config=_enabled_config(required_scopes=["flows:read"]))
    assert auth is not None

    async def _get_key(_token: str) -> bytes:
        return public_pem

    monkeypatch.setattr(auth.token_verifier, "_get_verification_key", _get_key)

    server = FastMCP("docpipe-auth-test", auth=auth)

    @server.tool(auth=require_role(minimum_role=Role.VIEWER))
    def viewer_ping() -> str:
        """Viewer tool."""
        return "pong"

    @server.tool(auth=require_role(minimum_role=Role.EDITOR))
    def editor_action() -> str:
        """Editor-only tool."""
        return "edited"

    app = server.http_app(transport="streamable-http", stateless_http=True)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200
        assert meta.json()["resource"] == "https://mcp.example.com/mcp"

        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401
        assert "Bearer" in unauth.headers.get("www-authenticate", "")

        now = datetime.now(UTC)
        wrong_scope = jwt.encode(
            {
                "iss": "https://auth.example.com",
                "aud": "https://mcp.example.com",
                "sub": "demo-user",
                "scope": "other:scope",
                "exp": now + timedelta(minutes=10),
            },
            private_key,
            algorithm="RS256",
        )
        assert (
            client.post(
                "/mcp",
                headers={"Authorization": f"Bearer {wrong_scope}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            ).status_code
            == 403
        )

        viewer_jwt = jwt.encode(
            {
                "iss": "https://auth.example.com",
                "aud": "https://mcp.example.com",
                "sub": "viewer-user",
                "scope": "flows:read",
                "groups": [],
                "exp": now + timedelta(minutes=10),
            },
            private_key,
            algorithm="RS256",
        )
        headers = {"Authorization": f"Bearer {viewer_jwt}", "Accept": "application/json, text/event-stream"}
        listed = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert listed.status_code == 200
        assert "viewer_ping" in listed.text
        assert "editor_action" not in listed.text

        forbidden_call = client.post(
            "/mcp",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "editor_action", "arguments": {}},
            },
        )
        assert forbidden_call.status_code == 200
        assert "error" in forbidden_call.text.lower() or "authorization" in forbidden_call.text.lower()

        editor_jwt = jwt.encode(
            {
                "iss": "https://auth.example.com",
                "aud": "https://mcp.example.com",
                "sub": "editor-user",
                "scope": "flows:read",
                "groups": ["mcp-editors"],
                "exp": now + timedelta(minutes=10),
            },
            private_key,
            algorithm="RS256",
        )
        editor_headers = {"Authorization": f"Bearer {editor_jwt}", "Accept": "application/json, text/event-stream"}
        allowed_call = client.post(
            "/mcp",
            headers=editor_headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "editor_action", "arguments": {}},
            },
        )
        assert allowed_call.status_code == 200
        assert "edited" in allowed_call.text
