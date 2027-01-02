# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Standalone entry point: ``docling-pipelines-mcp`` or ``python -m docpipe.mcp``."""

import os

from docpipe.mcp.server import MCP_PATH, create_server, get_mcp_transport_security
from docpipe.utils.infrastructure.logging import get_logger, setup_logging

logger = get_logger(__name__)


def main() -> None:
    """Start the Flow MCP server over Streamable HTTP."""
    setup_logging()
    server = create_server()
    host = (os.getenv("DOCPIPE_MCP_HOST") or "").strip() or "127.0.0.1"
    port = int((os.getenv("DOCPIPE_MCP_PORT") or "").strip() or "8001")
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
