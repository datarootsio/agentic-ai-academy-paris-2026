#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "asyncpg>=0.29",
#     "httpx>=0.27",
#     "pydantic-ai-slim[openai]>=1.101",
#     "python-dotenv>=1.0",
#     "tqdm>=4.0",
# ]
# ///
"""Make two Gutenberg books searchable: on your laptop, or in your own database.

The offline half of RAG, one step after the other:

  1. LOAD    download the books (cached in data/raw/), strip the licence text
  2. CHUNK   400-word windows, 50 words of overlap      -> data/chunks.jsonl
  3. EMBED   text-embedding-3-large @ 1536 dims         -> data/embeddings.jsonl
  4. STORE   --local: nothing to do, the two files above are the store
             otherwise: your own database on the shared Azure Postgres server
             (created if missing) + pgvector + the `chunks` table, reloaded
  5. VERIFY  counts, dimensions (and indexes), then one nearest-neighbour query:
             a brute-force cosine search in Python, or SQL with pgvector

Start with --local: it needs only the embedding model. Move to Postgres once it
works; the saved embeddings are re-used, so the move costs nothing.

Embedding is the only step that costs money, so its output is saved and re-used
as long as the chunks don't change; delete data/embeddings.jsonl to embed again.

Usage:
  uv run scripts/prepare_dataset.py --text-only  # load + chunk: no Azure, no DB
  uv run scripts/prepare_dataset.py --local      # + embed, search the local files
  uv run scripts/prepare_dataset.py              # + store in Postgres (PG_URL)
  uv run scripts/prepare_dataset.py --local --question "What were scot-ales?"
"""

from __future__ import annotations

import argparse
import asyncio
import heapq
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass
from itertools import batched
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
from dotenv import load_dotenv
from pydantic_ai import Embedder
from pydantic_ai.embeddings import EmbeddingSettings
from pydantic_ai.embeddings.openai import OpenAIEmbeddingModel
from pydantic_ai.providers.azure import AzureProvider
from tqdm.asyncio import tqdm

ROOT = Path(__file__).parents[1]
RAW_DIR = ROOT / "data" / "raw"
CHUNKS_FILE = ROOT / "data" / "chunks.jsonl"
EMBEDDINGS_FILE = ROOT / "data" / "embeddings.jsonl"

CHUNK_WORDS = 400
OVERLAP_WORDS = 50
EMBED_MODEL = "text-embedding-3-large"  # also the Azure *deployment* name
EMBED_DIM = 1536  # the model returns 3072; pgvector can index at most 2000
BATCH_SIZE = 20  # chunks per embedding call
EMBED_CONCURRENCY = 10  # calls in flight; more hits the TPM quota (HTTP 429)
DEFAULT_QUESTION = "What were scot-ales and why were they forbidden?"
TOP_K = 3

SOURCES = [
    {
        "slug": "curiosities",
        "title": "The Curiosities of Ale & Beer",
        "urls": [
            "https://www.gutenberg.org/files/55602/55602-0.txt",
            "https://gutenberg.pglaf.org/5/5/6/0/55602/55602-0.txt",  # mirror
        ],
    },
    {
        "slug": "beer_history",
        "title": "Beer: Its History and Its Economic Value",
        "urls": [
            "https://www.gutenberg.org/cache/epub/76262/pg76262.txt",
            "https://gutenberg.pglaf.org/cache/epub/76262/pg76262.txt",  # mirror
        ],
    },
]

# Same table and indexes as 2.1, plus `chunk_id` to trace a row back to its book.
# The trainer allow-listed pgvector on the server; each database enables it once.
DB_SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (
    id        SERIAL PRIMARY KEY,
    chunk_id  TEXT UNIQUE,
    source    TEXT NOT NULL,
    content   TEXT NOT NULL,
    embedding vector({EMBED_DIM}) NOT NULL
);
CREATE INDEX IF NOT EXISTS chunks_content_fts_idx
    ON chunks USING GIN (to_tsvector('english', content));
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);
"""

_START_RE = re.compile(
    r"\*{3}\s*START OF TH(?:E|IS) PROJECT GUTENBERG EBOOK[^*]*\*{3}", re.IGNORECASE
)
_END_RE = re.compile(
    r"\*{3}\s*END OF TH(?:E|IS) PROJECT GUTENBERG EBOOK[^*]*\*{3}", re.IGNORECASE
)
_DATABASE_NAME_RE = re.compile(r"[a-z_][a-z0-9_]{0,62}")


@dataclass
class Chunk:
    """One retrievable passage; ``id`` traces it back to its book."""

    id: str
    source: str
    content: str


@dataclass
class EmbeddedChunk(Chunk):
    """A chunk plus its embedding vector."""

    embedding: list[float]


@dataclass
class Hit:
    """One retrieved passage and its cosine similarity to the question."""

    chunk_id: str
    similarity: float
    content: str


# --- 1. LOAD ------------------------------------------------------------------


def strip_gutenberg(text: str) -> str:
    """Keep only the book: drop the licence text around the START/END markers.

    >>> strip_gutenberg("licence *** START OF THE PROJECT GUTENBERG EBOOK X *** "
    ...                 "the book *** END OF THE PROJECT GUTENBERG EBOOK X *** more")
    'the book'
    """
    if start := _START_RE.search(text):
        text = text[start.end() :]
    if end := _END_RE.search(text):
        text = text[: end.start()]
    return text.strip()


def download_book(client: httpx.Client, urls: list[str]) -> str:
    """Download a book, trying each URL in turn (gutenberg.org, then a mirror)."""
    errors = []
    for url in urls:
        print(f"Downloading {url}...")
        try:
            response = client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as error:
            errors.append(f"{url}: {error}")
            continue
        return response.text
    raise RuntimeError("could not download the book:\n  " + "\n  ".join(errors))


def load_book(client: httpx.Client, source: dict) -> str:
    """Return the book's clean text, downloading it only once into ``data/raw/``.

    Gutenberg is often slow or down, and a cached copy makes the step repeatable.
    """
    raw_file = RAW_DIR / f"{source['slug']}.txt"
    try:
        raw = raw_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        raw = download_book(client, source["urls"])
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        raw_file.write_text(raw, encoding="utf-8")
    return strip_gutenberg(raw)


# --- 2. CHUNK -----------------------------------------------------------------


def sliding_window[T](items: list[T], *, size: int, overlap: int) -> list[list[T]]:
    """Return windows of ``size`` items; neighbours share ``overlap`` items.

    The last window may be shorter, but never lies entirely inside the previous one.

    >>> sliding_window([1, 2, 3, 4, 5, 6, 7], size=3, overlap=1)
    [[1, 2, 3], [3, 4, 5], [5, 6, 7]]
    >>> sliding_window([1, 2, 3, 4, 5, 6, 7], size=3, overlap=0)
    [[1, 2, 3], [4, 5, 6], [7]]
    """
    if not 0 <= overlap < size:
        raise ValueError(f"overlap must be in [0, {size}), got {overlap}")
    last_start = max(len(items) - overlap, 1)
    return [items[i : i + size] for i in range(0, last_start, size - overlap)]


def build_chunks() -> list[Chunk]:
    """Load every book and cut it into overlapping word windows."""
    with httpx.Client(follow_redirects=True, timeout=60.0) as client:
        return [
            Chunk(id=f"{src['slug']}_{i:04d}", source=src["title"], content=" ".join(w))
            for src in SOURCES
            for i, w in enumerate(
                sliding_window(
                    load_book(client, src).split(),
                    size=CHUNK_WORDS,
                    overlap=OVERLAP_WORDS,
                )
            )
        ]


# --- 3. EMBED -----------------------------------------------------------------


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


def make_embedder() -> Embedder:
    """Azure OpenAI embedder; the same model must embed the questions later."""
    provider = AzureProvider(
        azure_endpoint=v1_endpoint(os.environ["AZURE_OPENAI_ENDPOINT"]),
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
    )
    return Embedder(
        OpenAIEmbeddingModel(EMBED_MODEL, provider=provider),
        settings=EmbeddingSettings(dimensions=EMBED_DIM),
    )


async def embed_chunks(embedder: Embedder, chunks: list[Chunk]) -> list[EmbeddedChunk]:
    """Embed in batches, at most ``EMBED_CONCURRENCY`` calls at once, keeping order."""
    sem = asyncio.Semaphore(EMBED_CONCURRENCY)

    async def embed_batch(batch: tuple[Chunk, ...]) -> list[EmbeddedChunk]:
        async with sem:
            result = await embedder.embed_documents([c.content for c in batch])
        return [
            EmbeddedChunk(**asdict(c), embedding=list(e))
            for c, e in zip(batch, result.embeddings, strict=True)
        ]

    batches = await tqdm.gather(
        *(embed_batch(b) for b in batched(chunks, BATCH_SIZE, strict=False)),
        desc="Embedding",
    )
    return [chunk for batch in batches for chunk in batch]


# --- 4. STORE -----------------------------------------------------------------
# --local stops before this section: data/embeddings.jsonl is the local store.


def to_pgvector(vector: list[float]) -> str:
    """Format a vector the way pgvector reads it: ``'[0.1,0.2]'``."""
    return "[" + ",".join(map(str, vector)) + "]"


def with_database(url: str, database: str) -> str:
    """Return ``url`` pointing at another database on the same server.

    >>> with_database("postgresql://u:p@h:5432/rag_ana?sslmode=require", "postgres")
    'postgresql://u:p@h:5432/postgres?sslmode=require'
    """
    return urlunsplit(urlsplit(url)._replace(path=f"/{database}"))


def database_name(url: str) -> str:
    """Return the database a ``PG_URL`` points at, checked to be a safe identifier.

    It goes into ``CREATE DATABASE`` as is, so only lowercase letters, digits and _.

    >>> database_name("postgresql://u:p@h:5432/rag_ana?sslmode=require")
    'rag_ana'
    """
    name = urlsplit(url).path.lstrip("/")
    if not _DATABASE_NAME_RE.fullmatch(name):
        raise ValueError(
            "PG_URL must end in /<your database>, lowercase letters, digits and _;"
            f" got {name!r}"
        )
    return name


async def connect(pg_url: str) -> asyncpg.Connection:
    """Connect to your database, creating it first if it doesn't exist yet.

    The class shares one server and one login; everyone has their own database
    on it. Creating a database needs a connection to another one, so this goes
    through the server's default ``postgres`` database.
    """
    try:
        return await asyncpg.connect(pg_url)
    except asyncpg.InvalidCatalogNameError:
        database = database_name(pg_url)
    server = await asyncpg.connect(with_database(pg_url, "postgres"))
    try:
        await server.execute(f'CREATE DATABASE "{database}"')
    finally:
        await server.close()
    print(f"Created database {database}")
    return await asyncpg.connect(pg_url)


async def store(conn: asyncpg.Connection, chunks: list[EmbeddedChunk]) -> None:
    """Enable pgvector and create the table if missing, then replace every row.

    TRUNCATE + INSERT in one transaction: re-running never duplicates rows, and
    anyone querying sees the old rows or the new rows, never half a load.
    """
    await conn.execute(DB_SCHEMA)
    async with conn.transaction():
        await conn.execute("TRUNCATE chunks RESTART IDENTITY")
        await conn.executemany(
            "INSERT INTO chunks (chunk_id, source, content, embedding) "
            "VALUES ($1, $2, $3, $4::vector)",
            [(c.id, c.source, c.content, to_pgvector(c.embedding)) for c in chunks],
        )


# --- 5. VERIFY ----------------------------------------------------------------


def report(checks: dict[str, bool]) -> bool:
    """Print one ``[ok]`` / ``[FAIL]`` line per check; return True if all pass."""
    for label, ok in checks.items():
        print(f"  [{'ok' if ok else 'FAIL'}] {label}")
    return all(checks.values())


def print_hits(question: str, hits: list[Hit]) -> None:
    """Print the passages closest to the question."""
    print(f"\nClosest passages to: {question!r}")
    for hit in hits:
        print(f"  {hit.similarity:.3f}  {hit.chunk_id}  {hit.content[:90]}...")


def search_local(
    chunks: list[EmbeddedChunk], query: list[float], k: int = TOP_K
) -> list[Hit]:
    """Return the ``k`` chunks closest to ``query``, comparing it with every one.

    The vectors are normalised (length 1), so cosine similarity is a dot product.
    A full scan is instant at 663 chunks; at millions you want an index.

    >>> chunks = [EmbeddedChunk("a", "s", "north", [1.0, 0.0]),
    ...           EmbeddedChunk("b", "s", "east", [0.0, 1.0])]
    >>> [hit.chunk_id for hit in search_local(chunks, [0.6, 0.8], k=2)]
    ['b', 'a']
    """
    scored = (Hit(c.id, math.sumprod(c.embedding, query), c.content) for c in chunks)
    return heapq.nlargest(k, scored, key=lambda hit: hit.similarity)


def verify_local(chunks: list[EmbeddedChunk], expected: int) -> bool:
    """Check the saved embeddings: complete, the right size, normalised."""
    return report(
        {
            f"{len(chunks)} embedded chunks (expected {expected})": len(chunks)
            == expected,
            f"every vector has {EMBED_DIM} dims": all(
                len(c.embedding) == EMBED_DIM for c in chunks
            ),
            "every vector has length 1.0": all(
                abs(math.hypot(*c.embedding) - 1) < 1e-3 for c in chunks
            ),
        }
    )


async def verify_db(conn: asyncpg.Connection, expected: int) -> bool:
    """Check the table: rows, dimensions and both indexes."""
    stats = await conn.fetchrow(
        "SELECT current_database() AS database, count(*) AS rows,"
        " min(vector_dims(embedding)) AS min_dims,"
        " max(vector_dims(embedding)) AS max_dims FROM chunks"
    )
    indexes = await conn.fetchval(
        "SELECT count(*) FROM pg_indexes"
        " WHERE schemaname = current_schema() AND tablename = 'chunks'"
        " AND indexname IN ('chunks_content_fts_idx', 'chunks_embedding_hnsw_idx')"
    )
    return report(
        {
            f"table lives in database {stats['database']}": True,
            f"{stats['rows']} rows (expected {expected})": stats["rows"] == expected,
            f"every vector has {EMBED_DIM} dims": stats["min_dims"]
            == stats["max_dims"]
            == EMBED_DIM,
            f"{indexes}/2 indexes (GIN full text, HNSW vectors)": indexes == 2,
        }
    )


async def search_db(
    conn: asyncpg.Connection, query: list[float], k: int = TOP_K
) -> list[Hit]:
    """Return the ``k`` closest rows; ``<=>`` is pgvector's cosine distance."""
    rows = await conn.fetch(
        "SELECT chunk_id, 1 - (embedding <=> $1::vector) AS similarity, content"
        " FROM chunks ORDER BY embedding <=> $1::vector LIMIT $2",
        to_pgvector(query),
        k,
    )
    return [Hit(**row) for row in rows]


# --- main ---------------------------------------------------------------------


def read_jsonl[T](path: Path, cls: type[T]) -> list[T]:
    """Read one dataclass instance per line."""
    with path.open() as f:
        return [cls(**json.loads(line)) for line in f]


def write_jsonl(path: Path, records: list[Chunk]) -> None:
    """Write one dataclass instance per line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.writelines(json.dumps(asdict(r)) + "\n" for r in records)
    print(f"Saved {len(records)} records -> {path.relative_to(ROOT)}")


def require_env(*, local: bool) -> str | None:
    """Return ``PG_URL`` (``None`` with ``--local``); exit if a variable is unset."""
    names = ["AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY"]
    if not local:
        names.append("PG_URL")
    if missing := [name for name in names if not os.environ.get(name)]:
        sys.exit(f"error: {', '.join(missing)} must be set (see .env.example)")
    if local:
        return None
    pg_url = os.environ["PG_URL"]
    try:
        database_name(pg_url)
    except ValueError as e:
        sys.exit(f"error: {e}")
    return pg_url


async def load_or_embed(embedder: Embedder, chunks: list[Chunk]) -> list[EmbeddedChunk]:
    """Re-use the saved vectors while they match the chunks; embed otherwise.

    Change ``CHUNK_WORDS`` and the chunk ids no longer match, so it re-embeds.
    """
    try:
        embedded = read_jsonl(EMBEDDINGS_FILE, EmbeddedChunk)
    except FileNotFoundError:
        embedded = []
    if [c.id for c in embedded] == [c.id for c in chunks]:
        print(f"Re-using {len(embedded)} embeddings from {EMBEDDINGS_FILE.name}")
        return embedded
    embedded = await embed_chunks(embedder, chunks)
    write_jsonl(EMBEDDINGS_FILE, embedded)
    return embedded


async def store_and_verify(
    pg_url: str, embedded: list[EmbeddedChunk], query: list[float]
) -> tuple[bool, list[Hit]]:
    """Run steps 4 + 5 against your own database on the shared server."""
    conn = await connect(pg_url)
    try:
        await store(conn, embedded)
        print(f"Loaded {len(embedded)} chunks into {database_name(pg_url)}\n")
        return await verify_db(conn, len(embedded)), await search_db(conn, query)
    finally:
        await conn.close()


async def main() -> None:
    """Run the steps; --text-only stops after chunking, --local skips Postgres."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--text-only", action="store_true", help="load + chunk only")
    parser.add_argument(
        "--local", action="store_true", help="no Postgres: search the local files"
    )
    parser.add_argument("--question", default=DEFAULT_QUESTION, help="for step 5")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")

    # 1 + 2. Load and chunk: cheap, so always rebuilt.
    chunks = build_chunks()
    write_jsonl(CHUNKS_FILE, chunks)
    if args.text_only:
        return
    pg_url = require_env(local=args.local)

    # 3. Embed: the only paid step, so the saved vectors are re-used.
    embedder = make_embedder()
    embedded = await load_or_embed(embedder, chunks)
    query = list((await embedder.embed_query(args.question)).embeddings[0])

    # 4 + 5. Store (or not), check, and search.
    if pg_url is None:
        print(f"\nLocal store: {EMBEDDINGS_FILE.relative_to(ROOT)}")
        ok, hits = verify_local(embedded, len(chunks)), search_local(embedded, query)
    else:
        ok, hits = await store_and_verify(pg_url, embedded, query)
    print_hits(args.question, hits)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    asyncio.run(main())
