from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pyarrow.parquet as pq
import psycopg


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EMBEDDING_DIR = REPO_ROOT / "data" / "candy_embeddings"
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
        for name, value in {
            "PGHOST": host,
            "PGUSER": user,
        }.items()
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


def read_sql(sql_dir: Path, filename: str) -> str:
    return (sql_dir / filename).read_text(encoding="utf-8")


def setup_schema(conn: psycopg.Connection, sql_dir: Path) -> None:
    with conn.cursor() as cursor:
        cursor.execute(read_sql(sql_dir, "001_create_candy_embeddings.sql"))
    conn.commit()


def create_indexes(conn: psycopg.Connection, sql_dir: Path) -> None:
    with conn.cursor() as cursor:
        cursor.execute(read_sql(sql_dir, "004_create_candy_embedding_indexes.sql"))
    conn.commit()


def ingest_summary(conn: psycopg.Connection, sql_dir: Path) -> dict[str, Any]:
    with conn.cursor() as cursor:
        cursor.execute(read_sql(sql_dir, "005_candy_embeddings_ingest_summary.sql"))
        row = cursor.fetchone()
        columns = [description.name for description in cursor.description]

    return dict(zip(columns, row or ()))


def embedding_part_paths(embedding_dir: Path) -> list[Path]:
    return sorted(embedding_dir.glob("part-*.parquet"))


def vector_literal(values: Iterable[float]) -> str:
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def json_or_none(value: Any) -> str | None:
    if value is None:
        return None

    return json.dumps(clean_value(value), sort_keys=True)


def clean_string(value: str) -> str:
    return value.replace("\x00", "")


def clean_value(value: Any) -> Any:
    if isinstance(value, str):
        return clean_string(value)

    if isinstance(value, list):
        return [clean_value(item) for item in value]

    if isinstance(value, dict):
        return {key: clean_value(item) for key, item in value.items()}

    return value


def row_params(row: dict[str, Any], expected_dimensions: int) -> tuple[Any, ...]:
    embedding = row.get("embedding") or []
    dimensions = len(embedding)
    if dimensions != expected_dimensions:
        code = row.get("code") or "<missing-code>"
        raise RuntimeError(
            f"Row {code} has {dimensions} dimensions; expected {expected_dimensions}."
        )

    return (
        clean_value(row.get("code")),
        clean_value(row.get("product_name")),
        clean_value(row.get("brands")),
        clean_value(row.get("categories")),
        clean_value(row.get("categories_tags")),
        clean_value(row.get("food_groups_tags")),
        clean_value(row.get("allergens_tags")),
        clean_value(row.get("traces_tags")),
        clean_value(row.get("nutriscore_grade")),
        json_or_none(row.get("availability")),
        clean_value(row.get("embedding_text")),
        row.get("embedding_token_count"),
        row.get("embedding_was_truncated"),
        clean_value(row.get("embedding_model")),
        clean_value(row.get("embedding_deployment")),
        row.get("embedding_dimensions"),
        vector_literal(embedding),
    )


def iter_parquet_rows(
    paths: list[Path],
    batch_size: int,
    skip_source_rows: int,
) -> Iterable[list[dict[str, Any]]]:
    skipped = 0
    for path in paths:
        parquet_file = pq.ParquetFile(path)
        for record_batch in parquet_file.iter_batches(batch_size=batch_size):
            rows = record_batch.to_pylist()
            if skipped < skip_source_rows:
                remaining_skip = skip_source_rows - skipped
                skipped += min(remaining_skip, len(rows))
                rows = rows[remaining_skip:]

            if rows:
                yield rows


def load_embeddings(
    *,
    conn: psycopg.Connection,
    sql_dir: Path,
    embedding_dir: Path,
    batch_size: int,
    expected_dimensions: int,
    limit: int | None,
    skip_source_rows: int,
) -> int:
    upsert_sql = read_sql(sql_dir, "002_upsert_candy_embedding.sql")
    paths = embedding_part_paths(embedding_dir)
    if not paths:
        raise RuntimeError(f"No embedding parquet parts found in {embedding_dir}.")

    loaded = 0
    started_at = time.time()
    with conn.cursor() as cursor:
        for rows in iter_parquet_rows(paths, batch_size, skip_source_rows):
            if limit is not None:
                rows = rows[: max(limit - loaded, 0)]
            if not rows:
                break

            cursor.executemany(
                upsert_sql,
                [row_params(row, expected_dimensions) for row in rows],
            )
            conn.commit()
            loaded += len(rows)
            print(
                json.dumps(
                    {
                        "rows_loaded": loaded,
                        "source_rows_seen": skip_source_rows + loaded,
                        "elapsed_seconds": round(time.time() - started_at, 2),
                    }
                ),
                flush=True,
            )

            if limit is not None and loaded >= limit:
                break

    return loaded


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load candy embedding parquet parts into Azure Postgres pgvector.",
    )
    parser.add_argument("--embedding-dir", type=Path, default=DEFAULT_EMBEDDING_DIR)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--sql-dir", type=Path, default=DEFAULT_SQL_DIR)
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--dimensions", type=int, default=DEFAULT_DIMENSIONS)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--skip-source-rows", type=int, default=0)
    parser.add_argument(
        "--skip-schema",
        action="store_true",
        help="Skip executing db/sql/001_create_candy_embeddings.sql.",
    )
    parser.add_argument(
        "--skip-indexes",
        action="store_true",
        help="Skip executing db/sql/004_create_candy_embedding_indexes.sql after load.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.dimensions <= 0:
        raise RuntimeError("--dimensions must be positive.")
    if args.skip_source_rows < 0:
        raise RuntimeError("--skip-source-rows must be zero or positive.")

    config = load_pg_config(args.env_file)
    with connect(config) as conn:
        if not args.skip_schema:
            setup_schema(conn, args.sql_dir)

        loaded = load_embeddings(
            conn=conn,
            sql_dir=args.sql_dir,
            embedding_dir=args.embedding_dir,
            batch_size=args.batch_size,
            expected_dimensions=args.dimensions,
            limit=args.limit,
            skip_source_rows=args.skip_source_rows,
        )

        if not args.skip_indexes:
            create_indexes(conn, args.sql_dir)

        summary = ingest_summary(conn, args.sql_dir)

    print(
        json.dumps(
            {
                "completed": True,
                "rows_loaded": loaded,
                "source_rows_skipped": args.skip_source_rows,
                "summary": summary,
            },
            default=str,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
