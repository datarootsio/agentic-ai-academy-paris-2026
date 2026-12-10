#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "psycopg[binary]>=3.2",
#     "psycopg-pool>=3.2",
#     "openai>=1.0",
#     "pydantic>=2",
#     "pydantic-ai>=1.101",
#     "python-dotenv>=1.0",
# ]
# ///
"""Search the beer books from the command line, straight against Postgres.

A standalone, dependency-isolated script: ``uv`` reads the inline metadata above,
builds a throwaway environment, and runs it — nothing to install. The script runs
the retrieval *itself* (the same keyword / semantic / hybrid search you built in
module 2.1) over a Postgres ``chunks`` table; there is no separate API to start.

Credentials by mode: ``keyword`` needs only ``PG_URL``; ``semantic`` and
``hybrid`` (the default) also need Azure OpenAI to embed the query. Provide them
via the environment, or drop them in the ``.env`` next to this skill: the script
loads that file automatically, resolved from its own location, so it works from
any working directory with no ``--env-file`` flag.

Claude (in Claude Code) calls this via Bash when a beer-book question comes up;
you can also run it yourself.

    uv run scripts/search.py "lagering temperatures"
    uv run scripts/search.py "mash pH" --mode keyword --limit 3
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
from dotenv import load_dotenv
from openai import OpenAIError
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel
from pydantic_ai import Embedder
from pydantic_ai.embeddings import EmbeddingSettings
from pydantic_ai.embeddings.openai import OpenAIEmbeddingModel
from pydantic_ai.providers.azure import AzureProvider

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from psycopg import AsyncCursor

# Credentials live in the .env beside this skill (one directory up from this
# script). Load it from the script's own location — not the caller's working
# directory — so the search runs from anywhere; real env vars still win.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

EMBED_MODEL = "text-embedding-3-large"
EMBED_DIM = 1536  # native dim of text-embedding-3-large; matches the pgvector schema
TOP_K = 5
CANDIDATE_POOL = 50
RRF_K = 60


def v1_endpoint(endpoint: str) -> str:
    """Return the Azure OpenAI v1 API base URL (no ``api_version`` needed)."""
    endpoint = endpoint.rstrip("/")
    return endpoint if endpoint.endswith("/v1") else f"{endpoint}/openai/v1"


@functools.cache
def _get_embedder() -> Embedder:
    """Build (once, memoized) the Azure OpenAI embedder; keyword mode needs no Azure."""
    return Embedder(
        OpenAIEmbeddingModel(
            EMBED_MODEL,
            provider=AzureProvider(
                azure_endpoint=v1_endpoint(os.environ["AZURE_OPENAI_ENDPOINT"]),
                api_key=os.environ["AZURE_OPENAI_API_KEY"],
            ),
        ),
        settings=EmbeddingSettings(dimensions=EMBED_DIM),
    )


SEMANTIC_SEARCH_SQL = """
    SELECT id, source, content,
           1 - (embedding <=> %(embedding)s::vector) AS similarity
    FROM chunks
    ORDER BY embedding <=> %(embedding)s::vector
    LIMIT {top_k}
"""

KEYWORD_SEARCH_SQL = """
    SELECT id, source, content, NULL::float AS similarity
    FROM chunks
    WHERE to_tsvector('english', content) @@ plainto_tsquery('english', %(query)s)
    ORDER BY ts_rank(to_tsvector('english', content),
                     plainto_tsquery('english', %(query)s)) DESC
    LIMIT {top_k}
"""

HYBRID_SEARCH_SQL = """
    WITH semantic AS (
        SELECT id,
               ROW_NUMBER() OVER (
                   ORDER BY embedding <=> %(embedding)s::vector
               ) AS rank_v
        FROM chunks
        ORDER BY embedding <=> %(embedding)s::vector
        LIMIT {pool}
    ),
    keyword AS (
        SELECT id,
               ROW_NUMBER() OVER (
                   ORDER BY ts_rank(to_tsvector('english', content),
                                    plainto_tsquery('english', %(query)s)) DESC
               ) AS rank_k
        FROM chunks
        WHERE to_tsvector('english', content) @@ plainto_tsquery('english', %(query)s)
        LIMIT {pool}
    ),
    rrf AS (
        SELECT
            COALESCE(s.id, k.id) AS id,
            COALESCE(1.0 / ({rrf_k} + s.rank_v), 0) +
            COALESCE(1.0 / ({rrf_k} + k.rank_k), 0) AS score
        FROM semantic s
        FULL OUTER JOIN keyword k ON s.id = k.id
    )
    SELECT c.id, c.source, c.content, rrf.score AS similarity
    FROM rrf
    JOIN chunks c ON c.id = rrf.id
    ORDER BY rrf.score DESC
    LIMIT {top_k}
"""


class QueryResult(BaseModel):
    """A retrieved chunk with its rank/distance score.

    Built straight from psycopg rows, so it doubles as the IO-boundary validator.
    Postgres returns the hybrid RRF score as a ``Decimal`` (``numeric``) and ``id``
    as an ``int``; pydantic coerces them to the declared ``float`` / ``int`` on
    construction, so the values that serialize to JSON match the tool's output
    schema. A raw ``Decimal`` would serialize as a JSON *string* and fail the
    client's output-schema validation — the bug this guards against.
    """

    id: int
    source: str
    content: str
    similarity: float | None


async def _embed(query: str) -> str:
    """Embed `query` and return the pgvector text literal (`[x, y, ...]`)."""
    result = await _get_embedder().embed_query(query)
    return str(list(result.embeddings[0]))


async def _psql2queryresult(cur: AsyncCursor) -> list[QueryResult]:
    """Convert a cursor's result set to QueryResults, keyed by column name."""
    if cur.description is None:
        raise RuntimeError(
            "Cursor has no description — was a row-returning query executed?"
        )
    cols = [d[0] for d in cur.description]
    rows = await cur.fetchall()
    return [QueryResult(**dict(zip(cols, row, strict=True))) for row in rows]


async def semantic_search(
    query: str, pool: AsyncConnectionPool, limit: int = TOP_K
) -> list[QueryResult]:
    """Top-K chunks by cosine distance over the query embedding."""
    embedding = await _embed(query)
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            SEMANTIC_SEARCH_SQL.format(top_k=limit), {"embedding": embedding}
        )
        return await _psql2queryresult(cur)


async def keyword_search(
    query: str, pool: AsyncConnectionPool, limit: int = TOP_K
) -> list[QueryResult]:
    """Top-K chunks by `ts_rank` over Postgres full-text search."""
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(KEYWORD_SEARCH_SQL.format(top_k=limit), {"query": query})
        return await _psql2queryresult(cur)


async def hybrid_search(
    query: str, pool: AsyncConnectionPool, limit: int = TOP_K
) -> list[QueryResult]:
    """Reciprocal Rank Fusion over semantic + keyword pools, in one SQL CTE."""
    embedding = await _embed(query)
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            HYBRID_SEARCH_SQL.format(
                pool=max(CANDIDATE_POOL, limit), rrf_k=RRF_K, top_k=limit
            ),
            {"embedding": embedding, "query": query},
        )
        return await _psql2queryresult(cur)


MODES: dict[str, Callable[..., Awaitable[list[QueryResult]]]] = {
    "keyword": keyword_search,
    "semantic": semantic_search,
    "hybrid": hybrid_search,
}


async def search(
    query: str,
    pool: AsyncConnectionPool,
    *,
    mode: str = "hybrid",
    limit: int = TOP_K,
) -> list[QueryResult]:
    """Retrieve chunks for `query` using `mode`; `limit` floored at 1; [] if blank."""
    query = query.strip()
    limit = max(1, limit)
    if not query:
        return []
    search_fn = MODES.get(mode, MODES["hybrid"])
    return await search_fn(query, pool, limit=limit)


def format_hit(hit: QueryResult) -> str:
    """Render one hit as `- [source] (score X.XXX) content (id)`, content in full.

    Whitespace is collapsed to single spaces so each hit stays on one line, but the
    content itself is never truncated — the full chunk is printed.
    """
    content = " ".join(hit.content.split())
    score = "n/a" if hit.similarity is None else f"{hit.similarity:.3f}"
    return f"- [{hit.source}] (score {score}) {content} ({hit.id})"


async def _run(query: str, limit: int, mode: str) -> list[QueryResult]:
    """Open a short-lived pool and run one search."""
    async with AsyncConnectionPool(os.environ["PG_URL"]) as pool:
        return await search(query, pool, mode=mode, limit=limit)


def main() -> int:
    """Parse args, run the search, and print results (one chunk per line, or JSON).

    Credentials come from the environment; load a ``.env`` with ``uv``'s native
    ``--env-file`` flag (``uv run --env-file .env scripts/search.py ...``).
    """
    parser = argparse.ArgumentParser(description="Search the beer books.")
    parser.add_argument("query", help="What to search for, in natural language.")
    parser.add_argument(
        "--limit", type=int, default=5, help="Number of results to return (>=1)."
    )
    parser.add_argument(
        "--mode",
        choices=["keyword", "semantic", "hybrid"],
        default="hybrid",
        help="Retrieval strategy (default: hybrid).",
    )
    parser.add_argument("--json", action="store_true", help="Print raw JSON.")
    args = parser.parse_args()

    try:
        hits = asyncio.run(_run(args.query, args.limit, args.mode))
    except (psycopg.Error, OSError, OpenAIError) as exc:
        print(f"Book search failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps([hit.model_dump() for hit in hits], indent=2))
        return 0

    if not hits:
        print(f"No books matched {args.query!r}.")
        return 0

    print(f"Top {len(hits)} chunks for {args.query!r} ({args.mode}):")
    for hit in hits:
        print(format_hit(hit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
