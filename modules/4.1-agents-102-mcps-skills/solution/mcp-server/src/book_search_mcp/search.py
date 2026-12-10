"""Beer-book corpus retrieval, run straight against Postgres.

This is the self-contained search core both doors share: the same keyword /
semantic / hybrid retrieval you built in module 2.1, over a Postgres
``chunks(id, source, content, embedding)`` table. The reference door defaults to
**hybrid** (Reciprocal Rank Fusion of full-text + pgvector), but ``search``
takes a swappable ``mode`` so ``keyword`` (DB-only, no Azure) and ``semantic``
stay reachable.

Credentials by mode:

* ``keyword`` — Postgres only (full-text search; no embeddings).
* ``semantic`` / ``hybrid`` — Postgres **and** Azure OpenAI (to embed the query).

The Azure embedder is built lazily on the first semantic/hybrid call, so a bare
``import`` — and keyword-only use — needs no Azure credentials.
"""

from __future__ import annotations

import functools
import os
from typing import TYPE_CHECKING

from pydantic import BaseModel
from pydantic_ai import Embedder
from pydantic_ai.embeddings import EmbeddingSettings
from pydantic_ai.embeddings.openai import OpenAIEmbeddingModel
from pydantic_ai.providers.azure import AzureProvider

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from psycopg import AsyncCursor
    from psycopg_pool import AsyncConnectionPool


EMBED_MODEL = "text-embedding-3-large"
EMBED_DIM = 1536  # native dim of text-embedding-3-large; matches the pgvector schema
TOP_K = 5
CANDIDATE_POOL = 50
RRF_K = 60


def v1_endpoint(endpoint: str) -> str:
    """Return the Azure OpenAI v1 API base URL for a resource endpoint.

    Accepts both forms the Azure portal shows. The v1 API needs no
    ``api_version``; passing one to a ``/openai/v1`` endpoint is an error.

    >>> v1_endpoint("https://res.openai.azure.com/")
    'https://res.openai.azure.com/openai/v1'
    >>> v1_endpoint("https://res.openai.azure.com/openai/v1/")
    'https://res.openai.azure.com/openai/v1'
    """
    endpoint = endpoint.rstrip("/")
    return endpoint if endpoint.endswith("/v1") else f"{endpoint}/openai/v1"


@functools.cache
def _get_embedder() -> Embedder:
    """Build (once) and return the Azure OpenAI embedder.

    Lazy on purpose: reading ``AZURE_OPENAI_*`` here — not at import time — keeps
    a bare ``import`` and keyword-only search free of Azure credentials.
    ``functools.cache`` memoizes the single instance across calls.
    """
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
    """Embed `query` and return the pgvector text literal (`[x, y, ...]`).

    `pgvector` accepts the "[x, y, ...]" text format that str(list) produces;
    the ::vector cast in each SQL template parses it.
    """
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
    """Retrieve chunks for `query` using `mode` (keyword/semantic/hybrid).

    `limit` is clamped to 1..40; a blank query short-circuits to `[]`; an
    unknown `mode` falls back to hybrid.
    """
    query = query.strip()
    limit = max(1, min(limit, 40))
    if not query:
        return []
    search_fn = MODES.get(mode, MODES["hybrid"])
    return await search_fn(query, pool, limit=limit)
