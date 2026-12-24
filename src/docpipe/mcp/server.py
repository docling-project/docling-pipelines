# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""FastMCP server assembly and FastAPI mounting for the Docpipe Flow MCP server."""

import os
from collections.abc import Sequence

from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.http import StarletteWithLifespan
from starlette.routing import BaseRoute, Route

from docpipe.api.auth.roles import Role
from docpipe.mcp.auth import build_mcp_auth, require_role, resolve_mcp_auth_provider
from docpipe.mcp.tools.greeting import handle_greeting

_UNSET = object()
MCP_PATH = "/mcp"


def _parse_csv_env(*, name: str) -> list[str] | None:
    """Parse a comma-separated env var into a trimmed list, or ``None`` when unset/empty."""
    raw = os.getenv(name, "")
    values = [item.strip() for item in raw.split(",") if item.strip()]
    return values or None


def get_mcp_transport_security() -> tuple[list[str] | None, list[str] | None]:
    """Read optional ``DOCPIPE_MCP_ALLOWED_HOSTS`` and ``DOCPIPE_MCP_ALLOWED_ORIGINS`` allowlists."""
    return (
        _parse_csv_env(name="DOCPIPE_MCP_ALLOWED_HOSTS"),
        _parse_csv_env(name="DOCPIPE_MCP_ALLOWED_ORIGINS"),
    )


def create_server(*, auth: RemoteAuthProvider | object | None = _UNSET) -> FastMCP:
    """Build and return the configured Flow ``FastMCP`` server instance."""
    resolved_auth = build_mcp_auth(strict=True) if auth is _UNSET else auth
    mcp = FastMCP("docling-pipelines-mcp", auth=resolved_auth)  # type: ignore[arg-type]

    @mcp.tool(auth=require_role(minimum_role=Role.VIEWER))
    def greeting() -> str:
        """Return hello world with the current UTC date and time."""
        return handle_greeting()

    return mcp


def mount_mcp_routes(
    *,
    target_app: FastAPI,
    mcp_server: FastMCP | None = None,
    allowed_hosts: list[str] | None = None,
    allowed_origins: list[str] | None = None,
) -> tuple[StarletteWithLifespan, list[BaseRoute]] | None:
    """Mount the Flow MCP Streamable HTTP app at ``/mcp`` on ``target_app``.

    When ``mcp_server`` is omitted and ``DOCPIPE_AUTH_ENABLED=true`` without valid OIDC
    configuration, logs a warning and returns ``None`` without modifying ``target_app``.
    Otherwise registers ``/mcp`` and any OAuth protected-resource metadata routes
    (``/.well-known/*``) and returns ``(mcp_app, added_routes)`` for lifespan and
    shutdown cleanup management.
    """
    if mcp_server is None:
        should_mount, resolved_auth = resolve_mcp_auth_provider(strict=False)
        if not should_mount:
            return None
        server = create_server(auth=resolved_auth)
    else:
        server = mcp_server

    env_hosts, env_origins = get_mcp_transport_security()
    effective_hosts = allowed_hosts if allowed_hosts is not None else env_hosts
    effective_origins = allowed_origins if allowed_origins is not None else env_origins

    mcp_app = server.http_app(
        path=MCP_PATH,
        json_response=False,
        host_origin_protection="auto",
        allowed_hosts=effective_hosts,
        allowed_origins=effective_origins,
    )

    added_routes: list[BaseRoute] = [
        Route(MCP_PATH, endpoint=mcp_app, methods=["GET", "POST", "DELETE"], include_in_schema=False)
    ]
    for route in mcp_app.routes:
        route_path = getattr(route, "path", "")
        if route_path.startswith("/.well-known/"):
            route_methods = sorted(getattr(route, "methods", None) or {"GET"})
            added_routes.append(Route(route_path, endpoint=mcp_app, methods=route_methods, include_in_schema=False))

    target_app.router.routes.extend(added_routes)
    return mcp_app, added_routes


def unmount_mcp_routes(*, target_app: FastAPI, routes: Sequence[BaseRoute]) -> None:
    """Remove previously mounted MCP routes from ``target_app`` during lifespan shutdown."""
    route_ids = {id(route) for route in routes}
    target_app.router.routes[:] = [route for route in target_app.router.routes if id(route) not in route_ids]
