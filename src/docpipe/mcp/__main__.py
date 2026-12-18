# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""Standalone entry point: ``docling-pipelines-mcp`` or ``python -m docpipe.mcp``."""

import os

from docpipe.mcp.server import create_server
from docpipe.utils.infrastructure.logging import get_logger, setup_logging

logger = get_logger(__name__)


def main() -> None:
    """Start the Flow MCP server over Streamable HTTP."""
    setup_logging()
    server = create_server()
    host = os.getenv("DOCPIPE_MCP_HOST", "127.0.0.1")
    port = int(os.getenv("DOCPIPE_MCP_PORT", "8001"))
    logger.info("Starting Flow MCP server on %s:%d/mcp", host, port)
    server.run(
        transport="streamable-http",
        host=host,
        port=port,
        json_response=False,
    )


if __name__ == "__main__":
    main()
