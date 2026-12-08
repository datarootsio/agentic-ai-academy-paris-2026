from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from pydantic_ai import Embedder
from pydantic_ai.embeddings import EmbeddingSettings
from pydantic_ai.embeddings.openai import OpenAIEmbeddingModel
from pydantic_ai.providers.azure import AzureProvider

if TYPE_CHECKING:
    from psycopg import AsyncConnection, AsyncCursor
    from psycopg_pool import AsyncConnectionPool

load_dotenv(Path(__file__).parents[1] / ".env")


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


AZURE_OPENAI_ENDPOINT = v1_endpoint(os.environ["AZURE_OPENAI_ENDPOINT"])
AZURE_OPENAI_API_KEY = os.environ["AZURE_OPENAI_API_KEY"]
EMBED_MODEL = "text-embedding-3-large"
EMBED_DIM = 1536  # native dim of text-embedding-3-large; matches the pgvector schema
TOP_K = 5
CANDIDATE_POOL = 50
RRF_K = 60


embedder = Embedder(
    OpenAIEmbeddingModel(
        EMBED_MODEL,
        provider=AzureProvider(
            azure_endpoint=AZURE_OPENAI_ENDPOINT, api_key=AZURE_OPENAI_API_KEY
        ),
    ),
    settings=EmbeddingSettings(dimensions=EMBED_DIM),
)


# What the 1.2 pipeline left in this database: how many rows, how wide the vectors.
TABLE_STATS_SQL = """
    SELECT count(*) AS rows, min(vector_dims(embedding)) AS dims FROM chunks
"""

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


@dataclass
class QueryResult:
    """A retrieved chunk with its rank/distance score."""

    id: int
    source: str
    content: str
    similarity: float


@dataclass
class TableStats:
    """Shape of the `chunks` table in the database `PG_URL` points at."""

    rows: int
    dims: int | None

    @property
    def usable(self) -> bool:
        """True if there are rows and every vector matches the query embeddings."""
        return self.rows > 0 and self.dims == EMBED_DIM


async def table_stats(conn: AsyncConnection) -> TableStats:
    """Count the rows of `chunks` and read its vector width.

    Raises `psycopg.errors.UndefinedTable` when the database has no `chunks` table.
    """
    async with conn.cursor() as cur:
        await cur.execute(TABLE_STATS_SQL)
        rows, dims = await cur.fetchone() or (0, None)
        return TableStats(rows=rows, dims=dims)


async def _embed(query: str) -> str:
    """
    Embed `query` and return the pgvector text literal (`[x, y, ...]`).

    `pgvector` accepts the "[x, y, ...]" text format that str(list) produces;
     the ::vector cast in each SQL template parses it.
    """
    result = await embedder.embed_query(query)
    return str(list(result.embeddings[0]))


async def _psql2queryresult(cur: AsyncCursor) -> list[QueryResult]:
    """Convert cursor result to QueryResult."""
    if cur.description is None:
        raise RuntimeError(
            "Cursor has no description — was a row-returning query executed?"
        )
    cols = [d[0] for d in cur.description]
    rows = await cur.fetchall()
    return [QueryResult(**dict(zip(cols, row, strict=True))) for row in rows]


async def semantic_search(query: str, pool: AsyncConnectionPool) -> list[QueryResult]:
    """Top-K chunks by cosine distance over the query embedding."""
    embedding = await _embed(query)
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            SEMANTIC_SEARCH_SQL.format(top_k=TOP_K),
            {"embedding": embedding},
        )
        return await _psql2queryresult(cur)


async def keyword_search(query: str, pool: AsyncConnectionPool) -> list[QueryResult]:
    """Top-K chunks by `ts_rank` over Postgres full-text search."""
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(KEYWORD_SEARCH_SQL.format(top_k=TOP_K), {"query": query})
        return await _psql2queryresult(cur)


async def hybrid_search(query: str, pool: AsyncConnectionPool) -> list[QueryResult]:
    """Reciprocal Rank Fusion over semantic + keyword candidates, in one SQL CTE."""
    embedding = await _embed(query)
    async with pool.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            HYBRID_SEARCH_SQL.format(pool=CANDIDATE_POOL, rrf_k=RRF_K, top_k=TOP_K),
            {"embedding": embedding, "query": query},
        )
        return await _psql2queryresult(cur)
