"""Beer-book search MCP server — a thin FastMCP wrapper over a Postgres search.

The brain stays in the connected client (Claude Code / Claude Desktop). This
server owns the retrieval: it runs keyword / semantic / hybrid search over a
Postgres ``chunks`` table — the same retrieval you built in module 2.1 — and
hands the top matches back as a structured tool result.

What it needs depends on the mode (see ``book_search_mcp.search``):

* ``keyword`` — the Postgres connection (``PG_URL``) only.
* ``semantic`` / ``hybrid`` (the default) — ``PG_URL`` **and** Azure OpenAI
  credentials, to embed the query.

Run it two ways (the entry point picks based on ``MCP_TRANSPORT``):

* **stdio** (default) — the client launches it as a subprocess. Local dev.
* **http** (``MCP_TRANSPORT=http``) — a long-running server the client reaches
  over a URL. How you deploy it for someone else to add.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from fastmcp import Context, FastMCP
from psycopg_pool import AsyncConnectionPool

from book_search_mcp.search import QueryResult, search

load_dotenv(Path(__file__).parents[2] / ".env")  # only needed if running directly


@dataclass
class AppContext:
    """Server-lifetime state shared with every tool call."""

    pool: AsyncConnectionPool


@asynccontextmanager
async def lifespan(_server: FastMCP) -> AsyncIterator[AppContext]:
    """Open one async Postgres pool for the server's lifetime."""
    async with AsyncConnectionPool(os.environ["PG_URL"]) as pool:
        yield AppContext(pool=pool)


mcp = FastMCP("beer-search", lifespan=lifespan)


@mcp.tool
async def search_books(
    query: str, ctx: Context, limit: int = 5, mode: str = "hybrid"
) -> list[QueryResult]:
    """Search the beer books for chunks matching a natural-language query.

    Use this whenever the user asks anything about:
        - "The Curiosities of Ale & Beer" — John Bickerdyke, 1889
        - "Beer: Its History and Its Economic Value" — F.W. Salem, 1880
    """
    app: AppContext = ctx.lifespan_context
    return await search(query, app.pool, mode=mode, limit=limit)


def main() -> None:
    """Serve over stdio by default, or HTTP when ``MCP_TRANSPORT=http``."""
    if os.environ.get("MCP_TRANSPORT", "stdio") == "http":
        mcp.run(
            transport="http",
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("PORT", "8000")),
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
