# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""OIDC authentication, ``ActorContext`` mapping, and RBAC checks for Flow MCP."""

import json
import os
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

_HTTP_URL_ADAPTER = TypeAdapter(AnyHttpUrl)

# Asymmetric algorithms accepted by FastMCP JWTVerifier with a remote jwks_uri.
_JWKS_ALLOWED_ALGORITHMS: frozenset[str] = frozenset(
    {
        "RS256",
        "RS384",
        "RS512",
        "ES256",
        "ES384",
        "ES512",
        "PS256",
        "PS384",
        "PS512",
        "EdDSA",
        "Ed25519",
        "Ed448",
    }
)

_OAUTH2_ENV_KEYS: tuple[str, ...] = (
    "OAUTH2_ENABLED",
    "OAUTH2_PROVIDER",
    "OIDC_ISSUER",
    "OAUTH2_JWKS_URI",
    "OAUTH2_GROUP_CLAIM",
    "AZURE_TENANT_ID",
)
_cached_oauth2_config: tuple[tuple[str | None, ...], OAuth2Config] | None = None


def _get_cached_oauth2_config() -> OAuth2Config:
    """Return a cached ``OAuth2Config`` snapshot, refreshing when OAuth2 env vars change."""
    global _cached_oauth2_config
    sig = tuple(os.environ.get(key) for key in _OAUTH2_ENV_KEYS)
    if _cached_oauth2_config is not None and _cached_oauth2_config[0] == sig:
        return _cached_oauth2_config[1]
    config = get_oauth2_config()
    _cached_oauth2_config = (sig, config)
    return config


def _parse_optional_http_url(*, raw: str, setting_name: str) -> AnyHttpUrl | None:
    """Parse an optional HTTP(S) URL string, returning ``None`` when blank or invalid."""
    trimmed = raw.strip()
    if not trimmed:
        return None
    try:
        return _HTTP_URL_ADAPTER.validate_python(trimmed)
    except ValidationError:
        logger.warning("Ignoring invalid %s URL while resolving MCP OAuth config", setting_name)
        return None


class MCPOAuthConfig(BaseSettings):
    """Settings for MCP server OAuth/OIDC authentication (``DOCPIPE_MCP_OAUTH_*``).

    Authentication on/off is governed by ``DOCPIPE_AUTH_ENABLED`` (default ``true``).
    When Web UI OIDC (``OAUTH2_ENABLED=true``) is configured, ``issuer_url`` and
    ``jwks_uri`` default to ``OIDC_ISSUER`` and ``OAUTH2_JWKS_URI``.
    """

    issuer_url: AnyHttpUrl | None = Field(default=None, description="OAuth/OIDC issuer URL")
    resource_server_url: AnyHttpUrl | None = Field(
        default=None,
        description="Base URL of this MCP server (e.g. 'http://localhost:8080')",
    )
    jwks_uri: AnyHttpUrl | None = Field(default=None, description="JWKS URI for OAuth/OIDC JWT verification")
    audience: str | None = Field(default=None, description="Expected JWT audience (defaults to resource_server_url)")
    algorithm: str = Field(default="RS256", description="JWT signing algorithm")
    required_scopes: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        description="Scopes required on authenticated requests",
    )

    model_config = SettingsConfigDict(env_prefix="DOCPIPE_MCP_OAUTH_", env_file=".env", extra="ignore")

    @field_validator("issuer_url", "resource_server_url", "jwks_uri", "audience", mode="before")
    @classmethod
    def _empty_optional_to_none(cls, value: Any) -> Any:
        """Convert empty-string optional env vars from Docker/K8s into None."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("algorithm", mode="before")
    @classmethod
    def _validate_algorithm(cls, value: Any) -> Any:
        """Fall back to RS256 on empty strings and reject unsupported/symmetric JWKS algorithms."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return "RS256"
        if isinstance(value, str):
            normalized = value.strip()
            if normalized not in _JWKS_ALLOWED_ALGORITHMS:
                raise ValueError(f"Unsupported or symmetric JWKS algorithm: {normalized}")
            return normalized
        return value

    @field_validator("required_scopes", mode="before")
    @classmethod
    def _empty_scopes_to_default(cls, value: Any) -> Any:
        """Parse JSON array or comma-separated scopes, defaulting empty strings to ``[]``."""
        if value is None:
            return []
        if isinstance(value, str):
            trimmed = value.strip()
            if not trimmed:
                return []
            if trimmed.startswith("["):
                parsed = json.loads(trimmed)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            return [item.strip() for item in trimmed.split(",") if item.strip()]
        return value


def resolve_mcp_auth_provider(
    *,
    config: MCPOAuthConfig | None = None,
    strict: bool = False,
) -> tuple[bool, RemoteAuthProvider | None]:
    """Resolve whether ``/mcp`` should mount and its FastMCP ``RemoteAuthProvider``.

    Rules:
        - When ``DOCPIPE_AUTH_ENABLED=false`` (and no explicit ``config`` is passed),
          returns ``(True, None)`` so ``/mcp`` runs unauthenticated as ``SYSTEM_ACTOR``.
        - When ``DOCPIPE_AUTH_ENABLED=true`` (default), OIDC settings are required. If
          Web UI OIDC (``OAUTH2_ENABLED=true``) is active, ``OIDC_ISSUER`` and
          ``OAUTH2_JWKS_URI`` are inherited when MCP-specific overrides are unset, and
          explicitly mismatched issuers are rejected.
        - If required OIDC settings are missing or mismatched, ``strict=False`` (FastAPI
          addon mount) logs a warning/error and returns ``(False, None)`` so existing
          REST/UI/LDAP/bootstrap routes stay unaffected, while ``strict=True`` (standalone
          ``docling-pipelines-mcp``) raises ``ConfigurationError``.
    """
    if config is None and not get_auth_settings().enabled:
        return True, None

    if config is not None:
        cfg = config
    else:
        try:
            cfg = MCPOAuthConfig()
        except ValidationError as exc:
            failing_fields = sorted({str(err["loc"][0]) for err in exc.errors() if err["loc"]})
            fields_str = ", ".join(failing_fields) or "unknown"
            msg = f"Invalid MCP OAuth configuration ({fields_str})"
            if strict:
                raise ConfigurationError(msg) from exc
            logger.error("%s; skipping /mcp mount. Existing API and UI routes remain unaffected.", msg)
            return False, None
    issuer_url = cfg.issuer_url
    jwks_uri = cfg.jwks_uri

    ui_oauth = _get_cached_oauth2_config()
    if ui_oauth.oauth2_enabled:
        if issuer_url is None:
            issuer_url = _parse_optional_http_url(raw=ui_oauth.oidc_issuer, setting_name="OIDC_ISSUER")
        if jwks_uri is None:
            jwks_uri = _parse_optional_http_url(raw=ui_oauth.oauth2_jwks_uri, setting_name="OAUTH2_JWKS_URI")

        ui_issuer = ui_oauth.oidc_issuer.strip().rstrip("/")
        if ui_issuer and issuer_url is not None and str(issuer_url).rstrip("/") != ui_issuer:
            msg = (
                "MCP OAuth issuer URL does not match Web UI OIDC_ISSUER; "
                "configure both to use the same OIDC issuer or leave DOCPIPE_MCP_OAUTH_ISSUER_URL unset to inherit it."
            )
            if strict:
                raise ConfigurationError(msg)
            logger.error("%s Skipping /mcp mount.", msg)
            return False, None

    missing: list[str] = []
    if issuer_url is None:
        missing.append("DOCPIPE_MCP_OAUTH_ISSUER_URL")
    if cfg.resource_server_url is None:
        missing.append("DOCPIPE_MCP_OAUTH_RESOURCE_SERVER_URL")
    if jwks_uri is None:
        missing.append("DOCPIPE_MCP_OAUTH_JWKS_URI")

    if missing:
        missing_str = ", ".join(missing)
        if strict:
            raise ConfigurationError(
                f"DOCPIPE_AUTH_ENABLED is true, but required MCP OAuth settings are missing: {missing_str}. "
                "Configure them or set DOCPIPE_AUTH_ENABLED=false for local development."
            )
        logger.warning(
            "DOCPIPE_AUTH_ENABLED is true, but MCP OAuth settings are not configured (%s); "
            "skipping /mcp mount. Existing API and UI routes remain unaffected.",
            missing_str,
        )
        return False, None

    if issuer_url is None or cfg.resource_server_url is None or jwks_uri is None:
        return False, None

    issuer_base = str(issuer_url).rstrip("/")
    resource_base = str(cfg.resource_server_url).rstrip("/")
    resource_path = (cfg.resource_server_url.path or "").rstrip("/")
    if resource_path.endswith("/mcp"):
        provider_base_url = _HTTP_URL_ADAPTER.validate_python(resource_base.removesuffix("/mcp"))
        default_audience = [resource_base]
    else:
        provider_base_url = cfg.resource_server_url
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
        msg = f"Invalid MCP OAuth JWT verifier configuration: {exc}"
        if strict:
            raise ConfigurationError(msg) from exc
        logger.error("%s; skipping /mcp mount. Existing API and UI routes remain unaffected.", msg)
        return False, None
    provider = RemoteAuthProvider(
        token_verifier=verifier,
        authorization_servers=[issuer_url],
        base_url=provider_base_url,
        scopes_supported=scopes,
        required_scopes=scopes,
    )
    return True, provider


def build_mcp_auth(*, config: MCPOAuthConfig | None = None, strict: bool = False) -> RemoteAuthProvider | None:
    """Build a FastMCP ``RemoteAuthProvider`` from ``MCPOAuthConfig``, or ``None`` when unauthenticated/unconfigured."""
    _, provider = resolve_mcp_auth_provider(config=config, strict=strict)
    return provider


def _is_unauthenticated_allowed() -> bool:
    """Return True only when ``DOCPIPE_AUTH_ENABLED`` is disabled."""
    return not get_auth_settings().enabled


def _extract_username(*, token: AccessToken) -> str:
    """Extract and format a canonical ``oidc:<provider>:<subject>`` username from a verified MCP token."""
    claims: Mapping[str, Any] = token.claims or {}
    for claim_key in ("sub", "preferred_username", "email"):
        raw_val = claims.get(claim_key)
        if isinstance(raw_val, str) and is_reserved_username(raw_val.strip()):
            logger.warning("Rejected MCP token carrying a reserved username claim")
            raise PermissionDeniedException("Identity provider returned a reserved username", action="mcp.auth")

    sub = str(claims.get("sub") or token.subject or "").strip()
    if sub:
        subject = sub
    elif isinstance(claims.get("preferred_username"), str) and claims["preferred_username"].strip():
        subject = claims["preferred_username"].strip()
    elif isinstance(claims.get("email"), str) and claims["email"].strip():
        if claims.get("email_verified") is not True:
            raise PermissionDeniedException("OIDC email fallback requires email_verified=true", action="mcp.auth")
        subject = claims["email"].strip()
    else:
        logger.warning("Rejected MCP token with no resolvable subject claim")
        raise PermissionDeniedException("MCP token has no resolvable subject claim", action="mcp.auth")

    if is_reserved_username(subject):
        logger.warning("Rejected MCP token carrying a reserved subject")
        raise PermissionDeniedException("Identity provider returned a reserved username", action="mcp.auth")

    provider = get_oauth2_provider(_get_cached_oauth2_config()).get_provider_name()
    username = f"oidc:{provider}:{subject}"

    if not is_valid_username(username) or is_reserved_username(username):
        logger.warning("Rejected MCP token with invalid or reserved username")
        raise PermissionDeniedException("Invalid or reserved MCP caller identity", action="mcp.auth")

    return username


def _extract_groups(*, claims: Mapping[str, Any]) -> list[str]:
    """Extract group/role identifiers from verified JWT claims."""
    oauth2_config = _get_cached_oauth2_config()
    for claim_name in group_claim_names(config=oauth2_config):
        value = claims.get(claim_name)
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if isinstance(value, list | tuple) and value:
            groups = [item for item in value if isinstance(item, str) and item.strip()]
            if groups:
                return groups

    if not oauth2_config.oauth2_group_claim.strip():
        realm_access = claims.get("realm_access")
        if isinstance(realm_access, Mapping):
            realm_roles = realm_access.get("roles")
            if isinstance(realm_roles, list | tuple):
                return [item for item in realm_roles if isinstance(item, str) and item.strip()]

    return []


def resolve_mcp_actor(*, token: AccessToken | None = None) -> ActorContext:
    """Resolve the current MCP request's verified token into a Docpipe ``ActorContext``.

    Falls back to ``SYSTEM_ACTOR`` only when ``DOCPIPE_AUTH_ENABLED`` is disabled.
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
