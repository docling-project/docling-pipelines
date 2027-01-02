# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OIDC authentication, ``ActorContext`` mapping, and RBAC checks for Flow MCP."""

import json
from collections.abc import Mapping
from typing import Annotated, Any

from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.utilities.authorization import AuthCheck, AuthContext
from pydantic import AnyHttpUrl, Field, TypeAdapter, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from docpipe.api.auth.config import get_auth_settings
from docpipe.api.auth.models import is_valid_username
from docpipe.api.auth.oauth2_config import OAuth2Config, get_oauth2_config
from docpipe.api.auth.oauth2_provider import get_oauth2_provider, group_claim_names
from docpipe.api.auth.ports import is_reserved_username
from docpipe.api.auth.role_mapping import resolve_role
from docpipe.api.auth.roles import Role, highest_role, parse_roles
from docpipe.core.models.actor_context import SYSTEM_ACTOR, ActorContext
from docpipe.exceptions.docpipe_exceptions import ConfigurationError, PermissionDeniedException
from docpipe.utils.infrastructure.logging import get_logger

logger = get_logger(__name__)

_HTTP_URL = TypeAdapter(AnyHttpUrl)


def _parse_url(*, raw: str, name: str) -> AnyHttpUrl | None:
    """Parse an optional HTTP(S) URL, returning ``None`` when blank or invalid."""
    if not (trimmed := raw.strip()):
        return None
    try:
        return _HTTP_URL.validate_python(trimmed)
    except ValidationError:
        logger.warning("Ignoring invalid %s URL while resolving MCP OAuth config", name)
        return None


class MCPOAuthConfig(BaseSettings):
    """Settings for MCP server OAuth/OIDC auth (``DOCPIPE_MCP_OAUTH_*``)."""

    issuer_url: AnyHttpUrl | None = Field(default=None, description="OAuth/OIDC issuer URL")
    resource_server_url: AnyHttpUrl | None = Field(default=None, description="Base URL of this MCP server")
    jwks_uri: AnyHttpUrl | None = Field(default=None, description="JWKS URI for OAuth/OIDC JWT verification")
    audience: str | None = Field(default=None, description="Expected JWT audience (defaults to resource_server_url)")
    algorithm: str = Field(default="RS256", description="JWT signing algorithm")
    required_scopes: Annotated[list[str], NoDecode] = Field(default_factory=list, description="Required OAuth scopes")

    model_config = SettingsConfigDict(env_prefix="DOCPIPE_MCP_OAUTH_", env_file=".env", extra="ignore")

    @field_validator("issuer_url", "resource_server_url", "jwks_uri", "audience", mode="before")
    @classmethod
    def _empty_to_none(cls, value: Any) -> Any:
        """Convert blank Docker/K8s env strings to ``None``."""
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("algorithm", mode="before")
    @classmethod
    def _normalize_algorithm(cls, value: Any) -> Any:
        """Default blank algorithm to RS256; FastMCP JWTVerifier validates supported/asymmetric values."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return "RS256"
        return value.strip() if isinstance(value, str) else value

    @field_validator("required_scopes", mode="before")
    @classmethod
    def _parse_scopes(cls, value: Any) -> Any:
        """Parse JSON array or comma-separated scopes, defaulting blanks to ``[]``."""
        if not value:
            return []
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return []
            items = json.loads(trimmed) if trimmed.startswith("[") else trimmed.split(",")
            if isinstance(items, list):
                return [str(item).strip() for item in items if str(item).strip()]
        return value


def resolve_mcp_auth_provider(
    *,
    config: MCPOAuthConfig | None = None,
    strict: bool = False,
) -> tuple[bool, RemoteAuthProvider | None]:
    """Resolve ``(should_mount, provider)`` for ``/mcp`` under ``DOCPIPE_AUTH_ENABLED``.

    Returns ``(True, None)`` when auth is disabled, ``(False, None)`` when OIDC is
    missing/invalid in addon mode (``strict=False``), or raises ``ConfigurationError``
    in strict mode (``strict=True``).
    """

    def _fail(msg: str, *, cause: Exception | None = None, warn: bool = False) -> tuple[bool, None]:
        """Raise in strict mode or log and skip mounting in addon mode."""
        if strict:
            raise ConfigurationError(msg) from cause
        (logger.warning if warn else logger.error)("%s; skipping /mcp mount.", msg)
        return False, None

    if config is None and not get_auth_settings().enabled:
        return True, None

    if config is not None:
        cfg = config
    else:
        try:
            cfg = MCPOAuthConfig()
        except ValidationError as exc:
            fields = ", ".join(sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})) or "unknown"
            return _fail(f"Invalid MCP OAuth configuration ({fields})", cause=exc)

    issuer_url, jwks_uri = cfg.issuer_url, cfg.jwks_uri
    # shortcut: uncached get_oauth2_config() per call; cache if MCP QPS makes pydantic-settings measurable
    ui_oauth = get_oauth2_config()
    if ui_oauth.oauth2_enabled:
        ui_issuer_url = _parse_url(raw=ui_oauth.oidc_issuer, name="OIDC_ISSUER")
        issuer_url = issuer_url or ui_issuer_url
        jwks_uri = jwks_uri or _parse_url(raw=ui_oauth.oauth2_jwks_uri, name="OAUTH2_JWKS_URI")
        ui_issuer = (
            str(ui_issuer_url).rstrip("/") if ui_issuer_url is not None else ui_oauth.oidc_issuer.strip().rstrip("/")
        )
        if ui_issuer and issuer_url is not None and str(issuer_url).rstrip("/") != ui_issuer:
            return _fail(
                "MCP OAuth issuer URL does not match Web UI OIDC_ISSUER; "
                "use the same issuer or leave DOCPIPE_MCP_OAUTH_ISSUER_URL unset to inherit it"
            )

    missing = [
        name
        for name, val in (
            ("DOCPIPE_MCP_OAUTH_ISSUER_URL", issuer_url),
            ("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL", cfg.resource_server_url),
            ("DOCPIPE_MCP_OAUTH_JWKS_URI", jwks_uri),
        )
        if val is None
    ]
    if missing or issuer_url is None or cfg.resource_server_url is None or jwks_uri is None:
        return _fail(
            f"DOCPIPE_AUTH_ENABLED is true, but required MCP OAuth settings are missing: {', '.join(missing)}",
            warn=True,
        )

    issuer_base = str(issuer_url).rstrip("/")
    resource_base = str(cfg.resource_server_url).rstrip("/")
    resource_path = (cfg.resource_server_url.path or "").rstrip("/")
    if resource_path.endswith("/mcp") and not cfg.resource_server_url.query and not cfg.resource_server_url.fragment:
        base_url = _HTTP_URL.validate_python(resource_base.removesuffix("/mcp"))
        default_audience = [resource_base]
    else:
        base_url = cfg.resource_server_url
        default_audience = [resource_base, f"{resource_base}/mcp"]

    scopes = cfg.required_scopes or None
    try:
        verifier = JWTVerifier(
            jwks_uri=str(jwks_uri),
            issuer=[issuer_base, f"{issuer_base}/"],
            audience=cfg.audience or default_audience,
            algorithm=cfg.algorithm,
        )
    except ValueError as exc:
        return _fail(f"Invalid MCP OAuth JWT verifier configuration: {exc}", cause=exc)

    return True, RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[issuer_url],
        base_url=base_url,
        scopes_supported=scopes,
        required_scopes=scopes,
    )


def _extract_username(*, token: AccessToken, provider: str) -> str:
    """Format a verified MCP token into canonical ``oidc:<provider>:<subject>``."""
    claims: Mapping[str, Any] = token.claims or {}
    candidates = (claims.get("sub"), token.subject, claims.get("preferred_username"), claims.get("email"))
    if any(isinstance(v, str) and is_reserved_username(v.strip()) for v in candidates):
        logger.warning("Rejected MCP token carrying a reserved username claim")
        raise PermissionDeniedException("Identity provider returned a reserved username", action="mcp.auth")

    def _str(val: Any) -> str:
        """Return trimmed string value or empty string."""
        return val.strip() if isinstance(val, str) else ""

    subject = _str(claims.get("sub")) or _str(token.subject)
    if not subject and provider != "google":
        subject = _str(claims.get("preferred_username"))
    if not subject and (email := _str(claims.get("email"))):
        if claims.get("email_verified") is not True:
            raise PermissionDeniedException("OIDC email fallback requires email_verified=true", action="mcp.auth")
        subject = email
    if not subject:
        logger.warning("Rejected MCP token with no resolvable subject claim")
        raise PermissionDeniedException("MCP token has no resolvable subject claim", action="mcp.auth")

    username = f"oidc:{provider}:{subject}"
    if not is_valid_username(username) or is_reserved_username(username):
        logger.warning("Rejected MCP token with invalid or reserved username")
        raise PermissionDeniedException("Invalid or reserved MCP caller identity", action="mcp.auth")
    return username


def _extract_groups(*, claims: Mapping[str, Any], oauth2_config: OAuth2Config) -> list[str]:
    """Extract group/role identifiers from verified JWT claims."""
    for claim_name in group_claim_names(config=oauth2_config):
        value = claims.get(claim_name)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if isinstance(value, list | tuple):
            if groups := [item for item in value if isinstance(item, str) and item.strip()]:
                return groups

    if not oauth2_config.oauth2_group_claim.strip():
        realm_access = claims.get("realm_access")
        if isinstance(realm_access, Mapping) and isinstance(roles := realm_access.get("roles"), list | tuple):
            return [item for item in roles if isinstance(item, str) and item.strip()]
    return []


def resolve_mcp_actor(*, token: AccessToken | None = None) -> ActorContext:
    """Resolve the verified MCP token to an ``ActorContext`` (``SYSTEM_ACTOR`` only when auth is off)."""
    resolved_token = token if token is not None else get_access_token()
    settings = get_auth_settings()
    if resolved_token is None:
        if not settings.enabled:
            return SYSTEM_ACTOR
        raise PermissionDeniedException("Authentication required for MCP access", action="mcp.auth", target="mcp")

    oauth2_config = get_oauth2_config()
    provider = get_oauth2_provider(oauth2_config).get_provider_name()
    username = _extract_username(token=resolved_token, provider=provider)
    groups = _extract_groups(claims=resolved_token.claims or {}, oauth2_config=oauth2_config)
    role = resolve_role(groups=groups, role_mapping=settings.role_mapping, default_role=settings.default_role)
    return ActorContext(username=username, roles=frozenset({role.value}))


def require_role(*, minimum_role: Role) -> AuthCheck:
    """Return a FastMCP ``AuthCheck`` enforcing ``minimum_role`` via ``ActorContext``."""

    def _check(ctx: AuthContext) -> bool:
        """Check whether the current caller meets ``minimum_role``."""
        if ctx.token is None:
            return not get_auth_settings().enabled
        try:
            actor = resolve_mcp_actor(token=ctx.token)
        except PermissionDeniedException:
            return False
        return highest_role(parse_roles(actor.roles)) >= minimum_role

    return _check
