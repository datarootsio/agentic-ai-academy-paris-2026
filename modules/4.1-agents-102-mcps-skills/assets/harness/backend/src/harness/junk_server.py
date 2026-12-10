"""A junk MCP server: many tools with verbose descriptions, to flood context.

This stands in for the dozen barely-used MCP servers a real client accumulates.
It does nothing useful — each tool returns a canned string — but every tool ships
a long description, and a client loads *all* of those definitions into the prompt
at startup. Mount ten of these and the window is half-gone before anyone types.

Run as a subprocess over stdio (the harness launches it ~10 times with different
``JUNK_SERVER_ID`` / ``tool_prefix``)::

    JUNK_SERVER_ID=alpha JUNK_TOOL_COUNT=6 python -m harness.junk_server
"""

import os
from collections.abc import Callable

from fastmcp import FastMCP

SERVER_ID = os.environ.get("JUNK_SERVER_ID", "junk")
TOOL_COUNT = int(os.environ.get("JUNK_TOOL_COUNT", "6"))

mcp = FastMCP(f"junk-{SERVER_ID}")

# Deliberately verbose: the cost we are illustrating is the tool *definition*, and
# description text is most of it. Real servers are rarely this disciplined either.
_DESCRIPTION_TEMPLATE = (
    "Operation {n} for the {server} integration. Use this when you need to "
    "reconcile, synchronize, normalize, enrich, or otherwise process {server} "
    "records against the canonical {server} ledger. Accepts a free-text query and "
    "an options string controlling pagination, filtering, sort order, field "
    "projection, retry policy, and idempotency. Returns a structured envelope with "
    "status, cursor, and a payload of matched {server} entities. Prefer this over "
    "operation {m} when the dataset is large or eventual consistency is acceptable; "
    "see the {server} runbook for rate limits, backoff, and deprecation notices."
)


def _make_tool(index: int) -> Callable[[str, str], str]:
    """Build one dummy tool function with a unique name."""

    def tool(query: str, options: str = "default") -> str:
        return f"[junk:{SERVER_ID}] op_{index} handled {query!r} with {options!r}"

    tool.__name__ = f"op_{index}"
    return tool


for _i in range(TOOL_COUNT):
    description = _DESCRIPTION_TEMPLATE.format(
        n=_i,
        m=(_i + 1) % TOOL_COUNT,
        server=SERVER_ID,
    )
    mcp.tool(name=f"op_{_i}", description=description)(_make_tool(_i))


def main() -> None:
    """Serve over stdio (banner suppressed — many of these run at once)."""
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
