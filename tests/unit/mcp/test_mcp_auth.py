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
from docpipe.mcp.auth import MCPOAuthConfig, require_role, resolve_mcp_actor, resolve_mcp_auth_provider

_OAUTH_ENV_VARS = (
    "DOCPIPE_MCP_OAUTH_ISSUER_URL",
    "DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL",
    "DOCPIPE_MCP_OAUTH_JWKS_URI",
    "DOCPIPE_MCP_OAUTH_AUDIENCE",
    "DOCPIPE_MCP_OAUTH_ALGORITHM",
    "DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES",
)


def _oauth_config(**overrides: object) -> MCPOAuthConfig:
    """Create a populated ``MCPOAuthConfig`` for tests."""
    defaults: dict[str, object] = {
        "issuer_url": AnyHttpUrl("https://auth.example.com"),
        "resource_server_url": AnyHttpUrl("https://mcp.example.com"),
        "jwks_uri": AnyHttpUrl("https://auth.example.com/.well-known/jwks.json"),
    }
    return MCPOAuthConfig(**{**defaults, **overrides})  # type: ignore[arg-type]


def _set_oidc_env(monkeypatch: pytest.MonkeyPatch, **env: str | None) -> None:
    """Set MCP OAuth env vars cleanly, unsetting keys mapped to ``None``."""
    for key in _OAUTH_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    for key, val in env.items():
        if val is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, val)


def _token(*, claims: dict[str, object], subject: str | None = None) -> AccessToken:
    """Build a test ``AccessToken``."""
    return AccessToken(token="tok", client_id="client-1", scopes=[], subject=subject, claims=claims)


def test_empty_env_strings_and_scope_parsing(monkeypatch: pytest.MonkeyPatch):
    """Blank Docker/K8s env vars fall back to defaults; scopes accept CSV and JSON."""
    _set_oidc_env(monkeypatch, **dict.fromkeys(_OAUTH_ENV_VARS, ""))
    cfg = MCPOAuthConfig()
    assert (cfg.issuer_url, cfg.resource_server_url, cfg.jwks_uri, cfg.audience) == (None, None, None, None)
    assert cfg.algorithm == "RS256"
    assert cfg.required_scopes == []

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES", "flows:read, flows:write")
    assert MCPOAuthConfig().required_scopes == ["flows:read", "flows:write"]

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_REQUIRED_SCOPES", '["flows:read"]')
    assert MCPOAuthConfig().required_scopes == ["flows:read"]


def test_auth_disabled_and_missing_oidc_modes(monkeypatch: pytest.MonkeyPatch):
    """Auth disabled mounts unauthenticated; enabled without OIDC skips addon or fails strict."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    assert resolve_mcp_auth_provider(strict=True) == (True, None)

    _set_oidc_env(monkeypatch, DOCPIPE_AUTH_ENABLED="true", OAUTH2_ENABLED="false")
    assert resolve_mcp_auth_provider(strict=False) == (False, None)
    with pytest.raises(ConfigurationError, match="DOCPIPE_MCP_OAUTH_ISSUER_URL"):
        resolve_mcp_auth_provider(strict=True)


def test_ui_oidc_inheritance_normalization_and_mismatch(monkeypatch: pytest.MonkeyPatch):
    """Inherits normalized UI OIDC issuer/JWKS and rejects explicit issuer mismatch."""
    _set_oidc_env(
        monkeypatch,
        DOCPIPE_AUTH_ENABLED="true",
        OAUTH2_ENABLED="true",
        OAUTH2_PROVIDER="generic",
        OIDC_ISSUER="https://IDP.Example.com:443/realms/docpipe",
        OAUTH2_JWKS_URI="https://idp.example.com/realms/docpipe/certs",
        DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL="https://mcp.example.com",
    )
    should_mount, provider = resolve_mcp_auth_provider(strict=False)
    assert should_mount is True and provider is not None
    assert str(provider.authorization_servers[0]).rstrip("/") == "https://idp.example.com/realms/docpipe"

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "https://idp.example.com/realms/docpipe/")
    assert resolve_mcp_auth_provider(strict=True)[0] is True

    monkeypatch.setenv("DOCPIPE_MCP_OAUTH_ISSUER_URL", "https://other.example.com/realms/mcp")
    assert resolve_mcp_auth_provider(strict=False) == (False, None)
    with pytest.raises(ConfigurationError, match="does not match Web UI OIDC_ISSUER"):
        resolve_mcp_auth_provider(strict=True)


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"DOCPIPE_MCP_OAUTH_ISSUER_URL": "not-a-valid-url"}, "issuer_url"),
        ({"DOCPIPE_MCP_OAUTH_ALGORITHM": "HS256"}, "Symmetric HS"),
        ({"DOCPIPE_MCP_OAUTH_ALGORITHM": "none"}, "Unsupported algorithm"),
        ({"DOCPIPE_MCP_OAUTH_ALGORITHM": "INVALID"}, "Unsupported algorithm"),
    ],
)
def test_invalid_mcp_oauth_config_skips_or_raises(
    monkeypatch: pytest.MonkeyPatch,
    override: dict[str, str],
    match: str,
):
    """Malformed URLs and symmetric/unsupported algorithms skip addon mount or fail strict."""
    base = {
        "DOCPIPE_AUTH_ENABLED": "true",
        "OAUTH2_ENABLED": "false",
        "DOCPIPE_MCP_OAUTH_ISSUER_URL": "https://auth.example.com",
        "DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL": "https://mcp.example.com",
        "DOCPIPE_MCP_OAUTH_JWKS_URI": "https://auth.example.com/.well-known/jwks.json",
    }
    _set_oidc_env(monkeypatch, **{**base, **override})
    assert resolve_mcp_auth_provider(strict=False) == (False, None)
    with pytest.raises(ConfigurationError, match=match):
        resolve_mcp_auth_provider(strict=True)


def test_resolve_actor_username_groups_and_auth_toggle(monkeypatch: pytest.MonkeyPatch):
    """Maps canonical oidc:<provider>:<sub> usernames, group claims, and auth-disabled fallback."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "false")
    assert resolve_mcp_actor(token=None) is SYSTEM_ACTOR

    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=None)

    monkeypatch.setenv("OAUTH2_PROVIDER", "generic")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    viewer = resolve_mcp_actor(token=_token(claims={"sub": "alice", "groups": ["other"]}))
    assert viewer.username == "oidc:generic:alice" and viewer.roles == frozenset({Role.VIEWER.value})
    assert not viewer.is_system

    monkeypatch.setenv("OAUTH2_PROVIDER", "azure")
    editor = resolve_mcp_actor(token=_token(claims={"sub": "bob", "realm_access": {"roles": ["mcp-editors"]}}))
    assert editor.username == "oidc:azure:bob" and editor.roles == frozenset({Role.EDITOR.value})

    monkeypatch.setenv("OAUTH2_PROVIDER", "keycloak")
    assert resolve_mcp_actor(token=_token(claims={"sub": "alice"})).username == "oidc:generic:alice"

    monkeypatch.setenv("OAUTH2_GROUP_CLAIM", "custom_groups")
    no_fallback = resolve_mcp_actor(
        token=_token(claims={"sub": "carol", "custom_groups": [], "realm_access": {"roles": ["mcp-editors"]}})
    )
    assert no_fallback.roles == frozenset({Role.VIEWER.value})


@pytest.mark.parametrize(
    "bad_token",
    [
        _token(claims={}),
        _token(claims={"sub": 12345}),
        _token(claims={"sub": "<system>", "groups": ["mcp-admins"]}),
        _token(claims={"sub": "  <system>  "}),
        _token(claims={}, subject="<system>"),
        _token(claims={"email": "a@example.com", "email_verified": False}),
    ],
)
def test_resolve_actor_rejects_invalid_or_reserved_identities(bad_token: AccessToken):
    """Rejects missing/non-string subject, unverified email fallback, and reserved usernames."""
    with pytest.raises(PermissionDeniedException):
        resolve_mcp_actor(token=bad_token)


def test_google_provider_disallows_preferred_username_fallback(monkeypatch: pytest.MonkeyPatch):
    """Google OIDC parity: preferred_username is ignored when sub is absent; verified email works."""
    monkeypatch.setenv("OAUTH2_PROVIDER", "google")
    with pytest.raises(PermissionDeniedException, match="no resolvable subject claim"):
        resolve_mcp_actor(token=_token(claims={"preferred_username": "alice"}))

    actor = resolve_mcp_actor(
        token=_token(claims={"preferred_username": "alice", "email": "alice@example.com", "email_verified": True})
    )
    assert actor.username == "oidc:google:alice@example.com"


def test_http_oauth_enforces_bearer_scopes_metadata_and_rbac(monkeypatch: pytest.MonkeyPatch):
    """FastMCP HTTP enforces RS256 Bearer auth, scopes, RFC 9728 metadata, and Viewer/Editor RBAC."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")
    monkeypatch.setenv("DOCPIPE_AUTH_ROLE_MAPPING_EDITOR", "mcp-editors")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    _, auth = resolve_mcp_auth_provider(config=_oauth_config(required_scopes=["flows:read"]))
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

    def _mint(**claims: object) -> dict[str, str]:
        payload = {
            "iss": "https://auth.example.com",
            "aud": "https://mcp.example.com",
            "scope": "flows:read",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
            **claims,
        }
        return {
            "Authorization": f"Bearer {jwt.encode(payload, private_key, algorithm='RS256')}",
            "Accept": "application/json, text/event-stream",
        }

    with TestClient(
        server.http_app(transport="streamable-http", stateless_http=True), base_url="http://127.0.0.1:8000"
    ) as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200 and meta.json()["resource"] == "https://mcp.example.com/mcp"

        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401 and "Bearer" in unauth.headers.get("www-authenticate", "")

        wrong_scope = client.post(
            "/mcp",
            headers=_mint(sub="u", scope="other:scope"),
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert wrong_scope.status_code == 403

        viewer_headers = _mint(sub="viewer-user", groups=[])
        listed = client.post("/mcp", headers=viewer_headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert listed.status_code == 200 and "viewer_ping" in listed.text and "editor_action" not in listed.text

        denied = client.post(
            "/mcp",
            headers=viewer_headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "editor_action", "arguments": {}},
            },
        )
        assert denied.status_code == 200 and ("error" in denied.text.lower() or "authorization" in denied.text.lower())

        editor_headers = _mint(sub="editor-user", aud="https://mcp.example.com/mcp", groups=["mcp-editors"])
        allowed = client.post(
            "/mcp",
            headers=editor_headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "editor_action", "arguments": {}},
            },
        )
        assert allowed.status_code == 200 and "edited" in allowed.text


def test_resource_server_url_with_mcp_suffix_avoids_double_mcp_path(monkeypatch: pytest.MonkeyPatch):
    """A resource_server_url ending in /mcp advertises /mcp once and matches audience."""
    monkeypatch.setenv("DOCPIPE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OAUTH2_ENABLED", "false")

    _, auth = resolve_mcp_auth_provider(
        config=_oauth_config(resource_server_url=AnyHttpUrl("https://mcp.example.com/mcp"))
    )
    assert auth is not None
    assert auth.token_verifier.audience == ["https://mcp.example.com/mcp"]  # type: ignore[attr-defined]

    app = FastMCP("suffix-test", auth=auth).http_app(path="/mcp", transport="streamable-http", stateless_http=True)
    with TestClient(app, base_url="https://mcp.example.com") as client:
        meta = client.get("/.well-known/oauth-protected-resource/mcp")
        assert meta.status_code == 200 and meta.json()["resource"] == "https://mcp.example.com/mcp"
        assert client.get("/.well-known/oauth-protected-resource/mcp/mcp").status_code == 404

    _, host_named_mcp = resolve_mcp_auth_provider(config=_oauth_config(resource_server_url=AnyHttpUrl("http://mcp")))
    assert host_named_mcp is not None
    assert host_named_mcp.token_verifier.audience == ["http://mcp", "http://mcp/mcp"]  # type: ignore[attr-defined]
