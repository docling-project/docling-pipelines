# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Standalone entry point: ``docling-pipelines-mcp`` or ``python -m docpipe.mcp``."""

import os

from docpipe.mcp.auth import resolve_mcp_auth_provider
from docpipe.mcp.server import MCP_PATH, create_server, get_mcp_transport_security
from docpipe.utils.infrastructure.logging import get_logger, setup_logging

logger = get_logger(__name__)


def main() -> None:
    """Start the Flow MCP server over Streamable HTTP."""
    setup_logging()
    _, resolved_auth = resolve_mcp_auth_provider(strict=True)
    server = create_server(auth=resolved_auth)
    host = os.getenv("DOCPIPE_MCP_HOST") or "127.0.0.1"
    port = int(os.getenv("DOCPIPE_MCP_PORT") or "8001")
    allowed_hosts, allowed_origins = get_mcp_transport_security()
    logger.info("Starting Flow MCP server on %s:%d%s", host, port, MCP_PATH)
    server.run(
        transport="streamable-http",
        path=MCP_PATH,
        host=host,
        port=port,
        json_response=False,
        host_origin_protection="auto",
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
    )


if __name__ == "__main__":
    main()
