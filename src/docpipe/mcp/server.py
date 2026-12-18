# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""FastMCP server assembly and FastAPI mounting for the Docpipe Flow MCP server."""

from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.http import StarletteWithLifespan
from starlette.routing import Route

from docpipe.api.auth.roles import Role
from docpipe.mcp.auth import build_mcp_auth, require_role
from docpipe.mcp.tools.greating import handle_greating

_UNSET = object()
MCP_PATH = "/mcp"


def create_server(*, auth: RemoteAuthProvider | object | None = _UNSET) -> FastMCP:
    """Build and return the configured Flow ``FastMCP`` server instance."""
    resolved_auth = build_mcp_auth() if auth is _UNSET else auth
    mcp = FastMCP("docling-pipelines-mcp", auth=resolved_auth)  # type: ignore[arg-type]

    @mcp.tool(auth=require_role(minimum_role=Role.VIEWER))
    def greating() -> str:
        """Return hello world with the current UTC date and time."""
        return handle_greating()

    return mcp


def mount_mcp_routes(*, target_app: FastAPI, mcp_server: FastMCP | None = None) -> StarletteWithLifespan:
    """Mount the Flow MCP Streamable HTTP app at ``/mcp`` on ``target_app``.

    Registers ``/mcp`` and any OAuth protected-resource metadata routes
    (``/.well-known/*``) through the FastMCP Starlette app so FastMCP's auth
    middleware and exact ``/mcp`` path matching stay intact without catching
    unrelated FastAPI routes.
    """
    server = mcp_server or create_server()
    mcp_app = server.http_app(path=MCP_PATH, json_response=False)

    target_app.router.routes.append(
        Route(MCP_PATH, endpoint=mcp_app, methods=["GET", "POST", "DELETE"], include_in_schema=False)
    )
    for route in mcp_app.routes:
        route_path = getattr(route, "path", "")
        if route_path.startswith("/.well-known/"):
            target_app.router.routes.append(
                Route(route_path, endpoint=mcp_app, methods=["GET"], include_in_schema=False)
            )
    return mcp_app
