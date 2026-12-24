# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""FastMCP server assembly and FastAPI mounting for the Docpipe Flow MCP server."""

import os
from collections.abc import Sequence
from datetime import UTC, datetime

from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.http import StarletteWithLifespan
from starlette.routing import BaseRoute, Route

from docpipe.api.auth.roles import Role
from docpipe.mcp.auth import require_role, resolve_mcp_auth_provider

_UNSET = object()
MCP_PATH = "/mcp"


def get_mcp_transport_security() -> tuple[list[str] | None, list[str] | None]:
    """Read optional ``DOCPIPE_MCP_ALLOWED_HOSTS`` and ``DOCPIPE_MCP_ALLOWED_ORIGINS`` allowlists."""
    hosts, origins = (
        [item.strip() for item in os.getenv(name, "").split(",") if item.strip()] or None
        for name in ("DOCPIPE_MCP_ALLOWED_HOSTS", "DOCPIPE_MCP_ALLOWED_ORIGINS")
    )
    return hosts, origins


def create_server(*, auth: RemoteAuthProvider | object | None = _UNSET) -> FastMCP:
    """Build and return the configured Flow ``FastMCP`` server instance."""
    resolved_auth = resolve_mcp_auth_provider(strict=True)[1] if auth is _UNSET else auth
    mcp = FastMCP("docling-pipelines-mcp", auth=resolved_auth)  # type: ignore[arg-type]

    @mcp.tool(auth=require_role(minimum_role=Role.VIEWER))
    def greeting() -> str:
        """Return hello world with the current UTC date and time."""
        return f"Hello, world! Current date and time: {datetime.now(UTC).isoformat()}"

    return mcp


def mount_mcp_routes(
    *,
    target_app: FastAPI,
    mcp_server: FastMCP | None = None,
) -> tuple[StarletteWithLifespan, list[BaseRoute]] | None:
    """Mount Flow MCP Streamable HTTP routes at ``/mcp`` on ``target_app``, or skip when unconfigured."""
    if mcp_server is None:
        should_mount, resolved_auth = resolve_mcp_auth_provider(strict=False)
        if not should_mount:
            return None
        server = create_server(auth=resolved_auth)
    else:
        server = mcp_server

    allowed_hosts, allowed_origins = get_mcp_transport_security()
    mcp_app = server.http_app(
        path=MCP_PATH,
        json_response=False,
        host_origin_protection="auto",
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )

    added_routes: list[BaseRoute] = [
        Route(MCP_PATH, endpoint=mcp_app, methods=["GET", "POST", "DELETE"], include_in_schema=False),
        *(
            Route(
                route.path,
                endpoint=mcp_app,
                methods=sorted(getattr(route, "methods", None) or {"GET"}),
                include_in_schema=False,
            )
            for route in mcp_app.routes
            if isinstance(route, Route) and route.path.startswith("/.well-known/")
        ),
    ]
    target_app.router.routes.extend(added_routes)
    return mcp_app, added_routes


def unmount_mcp_routes(*, target_app: FastAPI, routes: Sequence[BaseRoute]) -> None:
    """Remove previously mounted MCP routes from ``target_app`` during lifespan shutdown."""
    route_ids = {id(route) for route in routes}
    target_app.router.routes[:] = [route for route in target_app.router.routes if id(route) not in route_ids]
