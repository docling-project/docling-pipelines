# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OIDC authentication, ``ActorContext`` mapping, and RBAC checks for Flow MCP."""

from collections.abc import Mapping
from typing import Any

from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.utilities.authorization import AuthCheck, AuthContext
from pydantic import AnyHttpUrl, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from docpipe.api.auth.config import get_auth_settings
from docpipe.api.auth.models import is_valid_username
from docpipe.api.auth.oauth2_config import get_oauth2_config
from docpipe.api.auth.oauth2_provider import group_claim_names
from docpipe.api.auth.ports import is_reserved_username
from docpipe.api.auth.role_mapping import resolve_role
from docpipe.api.auth.roles import Role, highest_role, parse_roles
from docpipe.core.models.actor_context import SYSTEM_ACTOR, ActorContext
from docpipe.exceptions.docpipe_exceptions import PermissionDeniedException
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)


class MCPOAuthConfig(BaseSettings):
    """Settings for MCP server OAuth/OIDC authentication (``DOCPIPE_MCP_OAUTH_*``)."""

    enabled: bool = Field(default=False, description="Require OAuth/Bearer auth on MCP HTTP endpoints")
    issuer_url: AnyHttpUrl | None = Field(default=None, description="OAuth/OIDC issuer URL")
    resource_server_url: AnyHttpUrl | None = Field(
        default=None,
        description="Base URL of this MCP server (e.g. 'http://localhost:8080')",
    )
    jwks_uri: AnyHttpUrl | None = Field(default=None, description="JWKS URI for OAuth/OIDC JWT verification")
    audience: str | None = Field(default=None, description="Expected JWT audience (defaults to resource_server_url)")
    algorithm: str = Field(default="RS256", description="JWT signing algorithm")
    required_scopes: list[str] = Field(default_factory=list, description="Scopes required on authenticated requests")

    model_config = SettingsConfigDict(env_prefix="DOCPIPE_MCP_OAUTH_", env_file=".env", extra="ignore")

    @field_validator("*", mode="before")
    @classmethod
    def _empty_to_none(cls, value: Any) -> Any:
        """Convert empty-string env vars from Docker/K8s into None."""
        return None if value == "" else value

    @model_validator(mode="after")
    def _validate_oauth_config(self) -> "MCPOAuthConfig":
        """Require issuer_url, resource_server_url, and jwks_uri when enabled."""
        if self.enabled and (self.issuer_url is None or self.resource_server_url is None or self.jwks_uri is None):
            raise ValueError("issuer_url, resource_server_url, and jwks_uri are required when MCP OAuth is enabled")
        return self


def build_mcp_auth(*, config: MCPOAuthConfig | None = None) -> RemoteAuthProvider | None:
    """Build a FastMCP ``RemoteAuthProvider`` from ``MCPOAuthConfig``, or ``None`` when disabled."""
    cfg = config or MCPOAuthConfig()
    if not cfg.enabled or cfg.issuer_url is None or cfg.resource_server_url is None or cfg.jwks_uri is None:
        return None

    issuer_base = str(cfg.issuer_url).rstrip("/")
    scopes = cfg.required_scopes or None
    verifier = JWTVerifier(
        jwks_uri=str(cfg.jwks_uri),
        issuer=[issuer_base, f"{issuer_base}/"],
        audience=cfg.audience or str(cfg.resource_server_url).rstrip("/"),
        algorithm=cfg.algorithm,
    )
    return RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[cfg.issuer_url],
        base_url=cfg.resource_server_url,
        scopes_supported=scopes,
        required_scopes=scopes,
    )


def _is_unauthenticated_allowed() -> bool:
    """Return True only when both API auth and MCP OAuth are disabled."""
    return not get_auth_settings().enabled and not MCPOAuthConfig().enabled


def _extract_username(*, token: AccessToken) -> str:
    """Extract and validate a non-reserved caller username from a verified MCP access token."""
    claims: Mapping[str, Any] = token.claims or {}
    for claim_key in ("sub", "preferred_username", "email"):
        raw_val = claims.get(claim_key)
        if isinstance(raw_val, str) and is_reserved_username(raw_val):
            logger.warning("Rejected MCP token carrying a reserved username claim")
            raise PermissionDeniedException("Identity provider returned a reserved username", action="mcp.auth")

    sub = str(claims.get("sub") or token.subject or "").strip()
    if sub:
        username = sub
    elif isinstance(claims.get("preferred_username"), str) and claims["preferred_username"].strip():
        username = claims["preferred_username"].strip()
    elif isinstance(claims.get("email"), str) and claims["email"].strip():
        if claims.get("email_verified") is not True:
            raise PermissionDeniedException("OIDC email fallback requires email_verified=true", action="mcp.auth")
        username = claims["email"].strip()
    else:
        username = str(token.client_id or "").strip()

    if not is_valid_username(username) or is_reserved_username(username):
        logger.warning("Rejected MCP token with invalid or reserved username")
        raise PermissionDeniedException("Invalid or reserved MCP caller identity", action="mcp.auth")

    return username


def _extract_groups(*, claims: Mapping[str, Any]) -> list[str]:
    """Extract group/role identifiers from verified JWT claims."""
    for claim_name in group_claim_names(config=get_oauth2_config()):
        value = claims.get(claim_name)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if isinstance(value, list | tuple) and value:
            groups = [item for item in value if isinstance(item, str) and item.strip()]
            if groups:
                return groups

    realm_access = claims.get("realm_access")
    if isinstance(realm_access, Mapping):
        realm_roles = realm_access.get("roles")
        if isinstance(realm_roles, list | tuple):
            return [item for item in realm_roles if isinstance(item, str) and item.strip()]

    return []


def resolve_mcp_actor(*, token: AccessToken | None = None) -> ActorContext:
    """Resolve the current MCP request's verified token into a Docpipe ``ActorContext``.

    Falls back to ``SYSTEM_ACTOR`` only when both ``DOCPIPE_AUTH_ENABLED`` and
    ``DOCPIPE_MCP_OAUTH_ENABLED`` are disabled.
    """
    resolved_token = token if token is not None else get_access_token()
    if resolved_token is None:
        if _is_unauthenticated_allowed():
            return SYSTEM_ACTOR
        raise PermissionDeniedException("Authentication required for MCP access", action="mcp.auth", target="mcp")

    username = _extract_username(token=resolved_token)
    groups = _extract_groups(claims=resolved_token.claims or {})
    settings = get_auth_settings()
    role = resolve_role(
        groups=groups,
        role_mapping=settings.role_mapping,
        default_role=settings.default_role,
    )
    return ActorContext(username=username, roles=frozenset({role.value}))


def require_role(*, minimum_role: Role) -> AuthCheck:
    """Return a FastMCP ``AuthCheck`` enforcing ``minimum_role`` via ``ActorContext``."""

    def _check(ctx: AuthContext) -> bool:
        """Check whether the current caller meets ``minimum_role``."""
        if ctx.token is None:
            return _is_unauthenticated_allowed()
        try:
            actor = resolve_mcp_actor(token=ctx.token)
        except PermissionDeniedException:
            return False
        caller_role = highest_role(parse_roles(actor.roles))
        return caller_role >= minimum_role

    return _check
