"""FastMCP server exposing the marketplace API as read-only MCP tools."""

import asyncio
from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette

from mcp_server.client import ApiClient
from mcp_server.config import McpSettings

client = ApiClient(McpSettings())


def build_server() -> tuple[FastMCP, Starlette]:
    """Create a FastMCP instance and its streamable HTTP ASGI app.

    A fresh instance must be created per application instance: the session
    manager can only be started once, so the caller owns its lifecycle via
    ``mcp.session_manager.run()``.
    """
    mcp = FastMCP(
        "marketplace",
        streamable_http_path="/",
    )

    @mcp.tool()
    async def health() -> dict[str, Any]:
        """Check whether the marketplace API is healthy.

        Returns the API health check result, e.g. {"status": "healthy", ...}.
        """
        return await asyncio.to_thread(client.health)

    @mcp.tool()
    async def get_table_schema(table_name: str) -> dict[str, Any]:
        """Return the column metadata of an Oracle table or view.

        Args:
            table_name: The name of the table or view to inspect (case-insensitive).
        """
        return await asyncio.to_thread(client.schema, table_name)

    @mcp.tool()
    async def execute_query(sql: str) -> dict[str, Any]:
        """Execute a read-only SQL query against the marketplace database and return the rows.

        Use get_table_schema to inspect the available columns before writing the query. Only a
        single read-only SELECT statement (or WITH ... SELECT) is allowed; the database account
        has no write access.

        Args:
            sql: A single read-only SELECT statement to execute.
        """
        return await asyncio.to_thread(client.query, sql)

    return mcp, mcp.streamable_http_app()


mcp_app = build_server()[1]
