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
from pydantic import AnyHttpUrl
from starlette.testclient import TestClient

from docpipe.api.auth.roles import Role
from docpipe.core.models.actor_context import SYSTEM_ACTOR
from docpipe.exceptions.docpipe_exceptions import ConfigurationError, PermissionDeniedException
from docpipe.mcp.auth import (
    MCPOAuthConfig,
    build_mcp_auth,
    require_role,
    resolve_mcp_actor,
    resolve_mcp_auth_provider,
)


def _oauth_config(**overrides: object) -> MCPOAuthConfig:
    """Create a fully populated ``MCPOAuthConfig`` for tests."""
    defaults: dict[str, object] = {
        "issuer_url": AnyHttpUrl("https://auth.example.com"),
        "resource_server_url": AnyHttpUrl("https://mcp.example.com"),
        "jwks_uri": AnyHttpUrl("https://auth.example.com/.well-known/jwks.json"),
    }
    defaults.update(overrides)
    return MCPOAuthConfig(**defaults)  # type: ignore[arg-type]


def test_empty_env_strings_fall_back_to_defaults(monkeypatch: pytest.MonkeyPatch):
    """Empty-string Docker/K8s env vars fall back to defaults for optional and non-optional fields."""
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_JWKS_URI", "")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_AUDIENCE", "")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ALGORITHM", "")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES", "")

    cfg = MCPOAuthConfig()
    assert cfg.issuer_url is None
    assert cfg.resource_server_url is None
    assert cfg.jwks_uri is None
    assert cfg.audience is None
    assert cfg.algorithm == "RS256"
    assert cfg.required_scopes == []

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES", "flows:read, flows:write")
    assert MCPOAuthConfig().required_scopes == ["flows:read", "flows:write"]

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES", '["flows:read"]')
    assert MCPOAuthConfig().required_scopes == ["flows:read"]


def test_auth_disabled_mounts_unauthenticated(monkeypatch: pytest.MonkeyPatch):
    """DOCPIPE_AUTH_ENABLED=false mounts MCP without OAuth middleware."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    should_mount, provider = resolve_mcp_auth_provider(strict=True)
    assert should_mount is True
    assert provider is None


def test_auth_enabled_without_oidc_skips_mount_or_raises_strict(monkeypatch: pytest.MonkeyPatch):
    """DOCPIPE_AUTH_ENABLED=true without OIDC skips mount in addon mode and raises in strict mode."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_JWKS_URI", raising=False)

    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is False
    assert provider is None

    with pytest.raises(ConfigurationError, match="DOCPIPE_MCP_OAUTH_ISSUER_URL"):
        resolve_mcp_auth_provider(strict=True)


def test_mcp_inherits_ui_oidc_issuer_and_jwks(monkeypatch: pytest.MonkeyPatch):
    """When UI OIDC is enabled, MCP inherits OIDC_ISSUER and OAUTH2_JWKS_URI automatically."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_PROVIDER", "generic")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example.com/realms/docpipe")
    monkeypatch.setenv("OAUTH2_JWKS_URI", "https://idp.example.com/realms/docpipe/certs")
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", raising=False)
    monkeypatch.delenv("DOCPIPE_MCP_OAUTH_JWKS_URI", raising=False)
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "https://mcp.example.com")

    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is True
    assert provider is not None
    assert str(provider.authorization_servers[0]).rstrip("/") == "https://idp.example.com/realms/docpipe"


def test_mcp_rejects_mismatched_ui_oidc_issuer(monkeypatch: pytest.MonkeyPatch):
    """Mismatched Web UI OIDC_ISSUER and DOCPIPE_MCP_OAUTH_ISSUER_URL skip mount or raise in strict mode."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "true")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp-a.example.com/realms/ui")
    monkeypatch.setenv("OAUTH2_JWKS_URI", "https://idp-a.example.com/realms/ui/certs")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "https://idp-b.example.com/realms/mcp")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_JWKS_URI", "https://idp-b.example.com/realms/mcp/certs")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "https://mcp.example.com")

    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is False
    assert provider is None

    with pytest.raises(ConfigurationError, match="does not match Web UI OIDC_ISSUER"):
        resolve_mcp_auth_provider(strict=True)


def test_invalid_mcp_oauth_url_skips_mount_or_raises_strict(monkeypatch: pytest.MonkeyPatch):
    """Malformed DOCPIPE_MCP_OAUTH_* URLs skip mount in addon mode and raise ConfigurationError in strict mode."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "not-a-valid-url")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "https://mcp.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_JWKS_URI", "https://auth.example.com/.well-known/jwks.json")

    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is False
    assert provider is None

    with pytest.raises(ConfigurationError, match="issuer_url"):
        resolve_mcp_auth_provider(strict=True)


@pytest.mark.parametrize("algorithm", ["HS256", "none", "INVALID"])
def test_invalid_mcp_oauth_algorithm_skips_mount_or_raises_strict(
    monkeypatch: pytest.MonkeyPatch,
    algorithm: str,
):
    """Symmetric or unsupported JWT algorithms skip mount in addon mode and raise ConfigurationError in strict mode."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "https://auth.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", "https://mcp.example.com")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_JWKS_URI", "https://auth.example.com/.well-known/jwks.json")
    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ALGORITHM", algorithm)

    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is False
    assert provider is None

    with pytest.raises(ConfigurationError, match="algorithm"):
        resolve_mcp_auth_provider(strict=True)


def test_resolve_actor_unauthenticated_respects_auth_enabled(monkeypatch: pytest.MonkeyPatch):
    """Missing token returns SYSTEM_ACTOR only when DOCPIPE_AUTH_ENABLED is disabled."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    assert resolve_mcp_actor(token=None) is SYSTEM_ACTOR

    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=None)


def test_resolve_actor_maps_canonical_oidc_username_and_groups(monkeypatch: pytest.MonkeyPatch):
    """JWT claims map to canonical oidc:<provider>:<subject> usernames and mapped roles."""
    monkeypatch.setenv("OAUTH2_PROVIDER", "generic")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_ADMIN", "mcp-admins")

    viewer_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "alice", "groups": ["other-group"]},
    )
    viewer_actor = resolve_mcp_actor(token=viewer_token)
    assert viewer_actor.username == "oidc:generic:alice"
    assert viewer_actor.roles == frozenset({Role.VIEWER.value})
    assert not viewer_actor.is_system

    monkeypatch.setenv("OAUTH2_PROVIDER", "azure")
    editor_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "bob", "realm_access": {"roles": ["mcp-editors"]}},
    )
    editor_actor = resolve_mcp_actor(token=editor_token)
    assert editor_actor.username == "oidc:azure:bob"
    assert editor_actor.roles == frozenset({Role.EDITOR.value})

    monkeypatch.setenv("OAUTH2_PROVIDER", "keycloak")
    custom_provider_actor = resolve_mcp_actor(token=viewer_token)
    assert custom_provider_actor.username == "oidc:generic:alice"


def test_explicit_group_claim_does_not_fall_back_to_realm_access(monkeypatch: pytest.MonkeyPatch):
    """When OAUTH2_GROUP_CLAIM is explicitly set, realm_access.roles is not used as a fallback."""
    monkeypatch.setenv("OAUTH2_PROVIDER", "generic")
    monkeypatch.setenv("OAUTH2_GROUP_CLAIM", "custom_groups")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")

    token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "carol", "custom_groups": [], "realm_access": {"roles": ["mcp-editors"]}},
    )
    actor = resolve_mcp_actor(token=token)
    assert actor.username == "oidc:generic:carol"
    assert actor.roles == frozenset({Role.VIEWER.value})


def test_resolve_actor_rejects_missing_subject_and_reserved_username():
    """Tokens without a subject claim (no client_id fallback) or with reserved names are rejected."""
    no_subject_token = AccessToken(
        token="tok",
        client_id="mcp-client",
        scopes=[],
        claims={},
    )
    with pytest.raises(PermissionDeniedException, match="no resolvable subject claim"):
        resolve_mcp_actor(token=no_subject_token)

    reserved_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "<system>", "groups": ["mcp-admins"]},
    )
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=reserved_token)

    padded_reserved_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        claims={"sub": "  <system>  "},
    )
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=padded_reserved_token)

    reserved_subject_attr_token = AccessToken(
        token="tok",
        client_id="client-1",
        scopes=[],
        subject="<system>",
        claims={},
    )
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=reserved_subject_attr_token)


def test_http_oauth_enforces_bearer_scopes_metadata_and_rbac(monkeypatch: pytest.MonkeyPatch):
    """FastMCP HTTP enforces RS256 Bearer auth, scopes, and Viewer vs Editor RBAC."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    auth = build_mcp_auth(config=_oauth_config(required_scopes=["flows:read"]))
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
                "aud": "https://mcp.example.com/mcp",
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


def test_resource_server_url_with_mcp_suffix_avoids_double_mcp_path(monkeypatch: pytest.MonkeyPatch):
    """A resource_server_url ending in /mcp advertises /mcp once and matches audience."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")

    auth = build_mcp_auth(config=_oauth_config(resource_server_url=AnyHttpUrl("https://mcp.example.com/mcp")))
    assert auth is not None
    assert auth.token_verifier.audience == ["https://mcp.example.com/mcp"]  # type: ignore[attr-defined]

    server = FastMCP("docpipe-suffix-test", auth=auth)
    app = server.http_app(path="/mcp", transport="streamable-http", stateless_http=True)
    with TestClient(app, base_url="https://mcp.example.com") as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200
        assert meta.json()["resource"] == "https://mcp.example.com/mcp"
        assert client.get("/.well-known/oauth-protected-resource/mcp/mcp").status_code == 404

    host_named_mcp = build_mcp_auth(config=_oauth_config(resource_server_url=AnyHttpUrl("http://mcp")))
    assert host_named_mcp is not None
    assert host_named_mcp.token_verifier.audience == ["http://mcp", "http://mcp/mcp"]  # type: ignore[attr-defined]
