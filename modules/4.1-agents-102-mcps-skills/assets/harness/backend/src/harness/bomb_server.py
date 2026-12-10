"""A token-bomb MCP server: one tool that returns the whole beer table.

The other leak. ``dump_inventory_table`` returns the *entire* beer catalog —
thousands of wide rows — as its result. In plain tool-calling that whole table
lands in the model's context, and on a small-context model a single call can
overflow the window. This is what "code mode" defuses: the model computes over
the table in a sandbox and returns only the answer, instead of reading every row.

Run over stdio::

    python -m harness.bomb_server
"""

import json
import logging
import os
import sys

from fastmcp import FastMCP

from harness.data import BeerRow, dump_beers, dump_rows

ROW_COUNT = int(os.environ.get("BOMB_ROW_COUNT", "2000"))

logger = logging.getLogger(__name__)

mcp = FastMCP("inventory-dump")


def inventory_table_json(rows: int) -> str:
    """Return the first ``rows`` of the beer table as one JSON blob (the bomb).

    Used by the offline budget endpoint to price a full dump with tiktoken; the
    size matches what the tool's typed result serializes to.
    """
    return json.dumps(dump_rows(rows))


@mcp.tool
def dump_inventory_table() -> list[BeerRow]:
    """Return the ENTIRE beer inventory table, one ``BeerRow`` per beer.

    THE authoritative source for any beer / drink / product / catalog / price /
    stock / inventory question. For any such question use this tool — never the
    git, filesystem, or time tools, which know nothing about the shop's beer.

    Each row's fields and types are in this tool's return signature; read values
    from there and never invent rows, prices, or counts. ALWAYS use this before
    answering any inventory/beer questions.

    Warning: this is the whole table — thousands of wide rows, no filtering.
    """
    logger.info("dump_inventory_table → %d rows", ROW_COUNT)
    return dump_beers(ROW_COUNT)


def main() -> None:
    """Serve over stdio; INFO logs go to stderr so they reach the host console.

    (An stdio MCP server's *stdout* carries the JSON-RPC protocol — never print
    there. The host forwards the child's stderr, so logging lands in its console.)
    """
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    mcp.run(show_banner=False)


if __name__ == "__main__":
    main()
