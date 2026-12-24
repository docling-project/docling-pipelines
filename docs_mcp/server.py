"""
MCP server: tool registration and startup.

Initialises the docs index and operator/guide maps once at startup,
then registers all 5 tools with the MCP SDK.
"""

import logging
from typing import Annotated

from mcp.server import MCPServer
from pydantic import Field

from docs_mcp.indexer import DocsIndex
from docs_mcp.tools.guides import build_guide_map, handle_get_guide, handle_list_guides
from docs_mcp.tools.operators import build_operator_map, handle_get_operator, handle_list_operators
from docs_mcp.tools.search import handle_search_docs
from docs_mcp.utils import resolve_docs_root

logger = logging.getLogger(__name__)


def create_server() -> MCPServer:
    """Build and return a configured MCPServer instance."""
    docs_root = resolve_docs_root()

    # Initialise shared state once at startup
    index = DocsIndex(docs_root=docs_root)
    operator_map = build_operator_map(docs_root)
    guide_map = build_guide_map(docs_root)

    logger.info(
        "MCP server ready: %d operators, %d guides indexed",
        len(operator_map),
        len(guide_map),
    )

    server = MCPServer("docling-pipelines-docs")

    @server.tool(
        description=(
            "Full-text search across all docling-pipelines documentation. "
            "Returns ranked excerpts from operator references, guides, architecture docs, and more."
        )
    )
    def search_docs(
        *,
        query: Annotated[
            str,
            Field(description="Search query (e.g. 'chunker overlap', 'vectordb opensearch config')"),
        ],
        max_results: Annotated[
            int,
            Field(description="Maximum number of results to return (1-20, default 5)"),
        ] = 5,
    ) -> str:
        """Search the indexed documentation corpus."""
        return handle_search_docs(
            query=query,
            index=index,
            max_results=max_results,
        )

    @server.tool(
        description=(
            "Fetch the complete reference documentation for a named operator "
            "(e.g. 'chunker', 'embeddings', 'vectordb', 'lang_detect')."
        )
    )
    def get_operator(
        operator_name: Annotated[
            str,
            Field(description="The operator short_name (e.g. 'chunker', 'sql-filter')"),
        ],
    ) -> str:
        """Fetch reference documentation for a specific operator."""
        return handle_get_operator(
            operator_name=operator_name,
            operator_map=operator_map,
        )

    @server.tool(description="List all available operators with their category and a one-line description.")
    def list_operators(
        category: Annotated[
            str | None,
            Field(
                description=("Filter by category: extract, ingest, functional, quality, vectordb, storage (optional)")
            ),
        ] = None,
    ) -> str:
        """List available operators, optionally filtered by category."""
        return handle_list_operators(
            operator_map=operator_map,
            category=category,
        )

    @server.tool(
        description=(
            "Fetch a complete guide document by slug (e.g. 'flow-authoring-format', 'custom-operators-guide')."
        )
    )
    def get_guide(
        guide_name: Annotated[
            str,
            Field(description="Guide slug (use list_guides to see available slugs)"),
        ],
    ) -> str:
        """Fetch a guide document by slug."""
        return handle_get_guide(
            guide_name=guide_name,
            guide_map=guide_map,
        )

    @server.tool(description="List all available guides with their slugs and titles.")
    def list_guides() -> str:
        """List available guides with their slugs and titles."""
        return handle_list_guides(guide_map=guide_map)

    return server


async def run() -> None:
    """Start the MCP server with stdio transport."""
    server = create_server()
    await server.run_stdio_async()
