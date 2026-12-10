"""Generate deterministic price/stock for every candy_embeddings row.

Reads all product codes from ``public.candy_embeddings`` and writes synthesized
commercial attributes (price, stock, pickup availability, aisle) into
``public.candy_inventory``. Values come from
``app.services.inventory.synthesize_inventory`` so they are stable across runs
and identical to what the backend recomputes as a fallback.

Run via uv with the database driver, e.g.::

    uv run --no-project --python 3.10 --with "psycopg[binary]" \
        python scripts/generate_candy_inventory.py
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import psycopg


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = REPO_ROOT / "backend" / ".env"
DEFAULT_SQL_DIR = REPO_ROOT / "db" / "sql"
AZURE_POSTGRES_TOKEN_RESOURCE = "https://ossrdbms-aad.database.windows.net"


def _load_synthesize_inventory():
    """Load synthesize_inventory directly from its module file.

    Importing ``app.services.inventory`` normally would execute the
    ``app.services`` package __init__, which pulls in pydantic-ai and other
    backend-only deps that aren't present in this script's ephemeral env. The
    module is self-contained (stdlib only), so we load it by path instead.
    """

    import sys

    module_path = REPO_ROOT / "backend" / "app" / "services" / "inventory.py"
    spec = importlib.util.spec_from_file_location("candy_inventory_synth", module_path)
    module = importlib.util.module_from_spec(spec)
    # Register before exec so @dataclass can resolve cls.__module__.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.synthesize_inventory


synthesize_inventory = _load_synthesize_inventory()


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


def setup_schema(conn: psycopg.Connection, sql_dir: Path) -> None:
    sql = (sql_dir / "008_create_candy_inventory.sql").read_text(encoding="utf-8")
    with conn.cursor() as cursor:
        cursor.execute(sql)
    conn.commit()


def generate(
    *,
    conn: psycopg.Connection,
    limit: int | None,
) -> int:
    written = 0
    started_at = time.time()

    # Read all codes up front (~226k short strings is a few MB), then COPY.
    # A COPY puts the connection in COPY mode, so we cannot stream a SELECT on
    # the same connection while the COPY is open.
    with conn.cursor() as reader:
        reader.execute("select code from public.candy_embeddings where code is not null")
        codes = [row[0] for row in reader.fetchall()]

    if limit is not None:
        codes = codes[:limit]

    with conn.cursor() as cursor:
        cursor.execute(
            """
            create temporary table candy_inventory_stage (
                code text primary key,
                price_cents integer not null,
                stock_quantity integer not null,
                pickup_available boolean not null,
                aisle text
            ) on commit drop;
            """
        )

        copy_sql = (
            "copy candy_inventory_stage "
            "(code, price_cents, stock_quantity, pickup_available, aisle) from stdin"
        )
        with cursor.copy(copy_sql) as copy:
            for code in codes:
                inv = synthesize_inventory(code)
                copy.write_row(
                    (
                        inv.code,
                        inv.price_cents,
                        inv.stock_quantity,
                        inv.pickup_available,
                        inv.aisle,
                    )
                )
                written += 1
                if written % 50000 == 0:
                    print(
                        json.dumps(
                            {
                                "staged": written,
                                "elapsed_seconds": round(time.time() - started_at, 2),
                            }
                        ),
                        flush=True,
                    )

        cursor.execute(
            """
            insert into public.candy_inventory
                (code, price_cents, stock_quantity, pickup_available, aisle)
            select code, price_cents, stock_quantity, pickup_available, aisle
            from candy_inventory_stage
            on conflict (code) do update set
                price_cents = excluded.price_cents,
                stock_quantity = excluded.stock_quantity,
                pickup_available = excluded.pickup_available,
                aisle = excluded.aisle,
                generated_at = now();
            """
        )

    conn.commit()
    return written


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate deterministic candy_inventory rows from candy_embeddings.",
    )
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--sql-dir", type=Path, default=DEFAULT_SQL_DIR)
    parser.add_argument("--limit", type=int, default=None, help="Cap rows (for testing).")
    parser.add_argument(
        "--skip-schema",
        action="store_true",
        help="Skip executing db/sql/008_create_candy_inventory.sql.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_pg_config(args.env_file)

    with connect(config) as conn:
        if not args.skip_schema:
            setup_schema(conn, args.sql_dir)

        written = generate(conn=conn, limit=args.limit)

        with conn.cursor() as cursor:
            cursor.execute("select count(*) from public.candy_inventory;")
            total = cursor.fetchone()[0]

    print(
        json.dumps({"completed": True, "rows_written": written, "table_total": total}),
        flush=True,
    )


if __name__ == "__main__":
    main()
