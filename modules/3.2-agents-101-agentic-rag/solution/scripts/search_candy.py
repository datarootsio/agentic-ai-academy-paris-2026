from __future__ import annotations

import argparse
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import psycopg
from openai import AzureOpenAI


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = REPO_ROOT / "backend" / ".env"
DEFAULT_SQL_DIR = REPO_ROOT / "db" / "sql"
DEFAULT_DIMENSIONS = 1536
AZURE_POSTGRES_TOKEN_RESOURCE = "https://ossrdbms-aad.database.windows.net"


@dataclass(frozen=True)
class PgConfig:
    host: str
    port: int
    database: str
    user: str
    password: str


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def azure_postgres_token() -> str:
    return subprocess.check_output(
        [
            "az",
            "account",
            "get-access-token",
            "--resource",
            AZURE_POSTGRES_TOKEN_RESOURCE,
            "--query",
            "accessToken",
            "--output",
            "tsv",
        ],
        text=True,
    ).strip()


def load_pg_config(env_file: Path) -> PgConfig:
    load_dotenv(env_file)
    host = os.environ.get("PGHOST")
    port = int(os.environ.get("PGPORT", "5432"))
    database = os.environ.get("PGDATABASE", "postgres")
    user = os.environ.get("PGUSER")
    password = os.environ.get("PGPASSWORD") or azure_postgres_token()

    missing = [
        name
        for name, value in {"PGHOST": host, "PGUSER": user}.items()
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required Postgres env values: {', '.join(missing)}")

    return PgConfig(
        host=host or "",
        port=port,
        database=database,
        user=user or "",
        password=password,
    )


def connect(config: PgConfig) -> psycopg.Connection:
    return psycopg.connect(
        host=config.host,
        port=config.port,
        dbname=config.database,
        user=config.user,
        password=config.password,
        sslmode="require",
        connect_timeout=20,
    )


def create_embedding_client() -> tuple[AzureOpenAI, str, int]:
    endpoint = os.environ.get("AZURE_OPENAI_EMBEDDING_ENDPOINT") or os.environ.get(
        "AZURE_OPENAI_ENDPOINT"
    )
    deployment = os.environ.get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")
    api_key = os.environ.get("AZURE_OPENAI_API_KEY")
    api_version = (
        os.environ.get("AZURE_OPENAI_EMBEDDING_API_VERSION") or "2024-12-01-preview"
    )
    dimensions = int(os.environ.get("AZURE_OPENAI_EMBEDDING_DIMENSIONS", DEFAULT_DIMENSIONS))

    missing = [
        name
        for name, value in {
            "AZURE_OPENAI_EMBEDDING_ENDPOINT": endpoint,
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": deployment,
            "AZURE_OPENAI_API_KEY": api_key,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required Azure embedding env values: {', '.join(missing)}")

    client = AzureOpenAI(
        api_key=api_key,
        azure_endpoint=endpoint or "",
        api_version=api_version,
        timeout=60,
    )
    return client, deployment or "", dimensions


def embed_query(client: AzureOpenAI, deployment: str, dimensions: int, query: str) -> list[float]:
    response = client.embeddings.create(
        model=deployment,
        input=[query],
        encoding_format="float",
        dimensions=dimensions,
    )
    return response.data[0].embedding


def vector_literal(values: Iterable[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def search(conn: psycopg.Connection, sql_dir: Path, query_vector: list[float], limit: int) -> list[dict[str, Any]]:
    sql = (sql_dir / "003_semantic_search_candy_embeddings.sql").read_text(encoding="utf-8")
    literal = vector_literal(query_vector)
    with conn.cursor() as cursor:
        cursor.execute(sql, (literal, literal, limit))
        columns = [description.name for description in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def hybrid_search(
    conn: psycopg.Connection,
    sql_dir: Path,
    query_vector: list[float],
    query_text: str,
    limit: int,
    *,
    w_semantic: float,
    w_lexical: float,
    rrf_k: int,
    arm_limit: int,
) -> list[dict[str, Any]]:
    """Weighted RRF fusion of the semantic + lexical arms (no rerank)."""

    sql = (sql_dir / "010_hybrid_search_candy.sql").read_text(encoding="utf-8")
    params = {
        "qvec": vector_literal(query_vector),
        "qtext": query_text,
        "w_semantic": w_semantic,
        "w_lexical": w_lexical,
        "rrf_k": rrf_k,
        "arm_limit": arm_limit,
        "candidate_count": limit,
    }
    with conn.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [description.name for description in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Semantic search over candy_embeddings (pgvector).")
    parser.add_argument("query", help="Natural-language search query.")
    parser.add_argument("--limit", type=int, default=5, help="Number of results (default 5).")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--sql-dir", type=Path, default=DEFAULT_SQL_DIR)
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Use weighted RRF hybrid search (semantic + lexical) instead of pure vector.",
    )
    parser.add_argument("--w-semantic", type=float, default=0.4)
    parser.add_argument("--w-lexical", type=float, default=0.6)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument("--arm-limit", type=int, default=50)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_pg_config(args.env_file)
    client, deployment, dimensions = create_embedding_client()

    query_vector = embed_query(client, deployment, dimensions, args.query)

    with connect(config) as conn:
        if args.hybrid:
            results = hybrid_search(
                conn,
                args.sql_dir,
                query_vector,
                args.query,
                args.limit,
                w_semantic=args.w_semantic,
                w_lexical=args.w_lexical,
                rrf_k=args.rrf_k,
                arm_limit=args.arm_limit,
            )
        else:
            results = search(conn, args.sql_dir, query_vector, args.limit)

    mode = "hybrid RRF" if args.hybrid else "semantic"
    print(f'\nQuery: "{args.query}"  ({mode}, top {len(results)} of {args.limit})\n')
    for rank, row in enumerate(results, start=1):
        if args.hybrid:
            score = row.get("rrf_score") or 0.0
            price = row.get("price_cents")
            stock = row.get("stock_quantity")
            price_str = f"${price / 100:.2f}" if price is not None else "n/a"
            header = f"{rank:>2}. [rrf={score:.5f}] {row.get('product_name') or '(no name)'}"
            print(header)
            print(
                f"      price: {price_str}  stock: {stock}  "
                f"sem_rank: {row.get('semantic_rank')}  lex_rank: {row.get('lexical_rank')}"
            )
        else:
            sim = row.get("similarity")
            print(f"{rank:>2}. [{sim:.4f}] {row.get('product_name') or '(no name)'}")
        brands = row.get("brands")
        cats = row.get("categories")
        if brands:
            print(f"      brand:      {brands}")
        if cats:
            print(f"      categories: {cats}")
        print(f"      code:       {row.get('code')}")
    print()


if __name__ == "__main__":
    main()
