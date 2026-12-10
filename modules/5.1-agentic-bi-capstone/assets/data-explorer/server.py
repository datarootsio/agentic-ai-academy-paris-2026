#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = ["fastapi>=0.115", "uvicorn>=0.30", "duckdb>=1.1", "python-dotenv>=1.0", "pyyaml>=6"]
# ///
"""Standalone "data explorer" for the capstone's Azure parquet datasets.

A tiny dev tool: browse the ``health-open-data`` tables, peek at their schema and
sample rows, eyeball per-column stats, and run ad-hoc read-only SQL — all against
DuckDB querying the parquet *in place* on Azure Blob. The account/container are
hardcoded so you never have to remember the ``az://...`` paths, and the table list
is auto-discovered at startup so it always reflects what's actually in the bucket.

This file is deliberately self-contained: it copies (does **not** import) the
proven DuckDB↔Azure wiring, read-only guard, and column-stats query from the
``agentic_bi`` solution so it can run on its own via::

    uv run --script modules/5.1-agentic-bi-capstone/assets/data-explorer/server.py

It binds ``127.0.0.1:8001`` (the solution's dev API uses 8000). The Azure account
key is read from ``assets/.env`` and never leaves the server. The SQL endpoint is
read-only-guarded because that key is write-capable — a stray ``COPY ... TO
'az://...'`` could overwrite blobs.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import os
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import uvicorn
import yaml
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

logger = logging.getLogger("data_explorer")

# --- Hardcoded config (account/container match assets/load_s3_to_azure.py) ------
ACCOUNT = "dragenticaiacademy"
CONTAINER = "health-open-data"
PORT = 8001  # the solution's dev API uses 8000

SAMPLE_ROWS = 50  # rows shown in the table-detail preview
DEFAULT_MAX_ROWS = 1000  # cap for an ad-hoc query when the client doesn't ask
MAX_ROWS = 5000  # hard ceiling for any ad-hoc query
STATS_SAMPLE = 100_000  # rows scanned for the (approximate) per-column stats
DESCRIBE_MAX = 10_000  # plenty for any table's column count

# Read from assets/.env by explicit path so the launch CWD doesn't matter.
_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
_WEB_DIR = Path(__file__).resolve().parent  # serve only data-explorer/, never assets/
# Hand-authored catalog (sibling of data-explorer/): catalog.yaml + *.guide.md.
# Read live and degraded-gracefully, like the Azure wiring — never imports agentic_bi.
_CATALOG_DIR = Path(__file__).resolve().parents[1] / "catalog"

# Statement keywords we allow on the /api/query path. Everything else
# (INSERT/UPDATE/DELETE/COPY/ATTACH/CREATE/DROP/INSTALL/LOAD/...) is rejected so an
# arbitrary-SQL tool can neither mutate nor exfiltrate via the write-capable key.
_READ_ONLY_PREFIXES = frozenset(
    {
        "select",
        "with",
        "describe",
        "explain",
        "show",
        "pragma",
        "values",
        "table",
        "summarize",
    }
)


class QueryError(RuntimeError):
    """A SQL statement was rejected or failed to execute."""


def _connection_string() -> str | None:
    """Build the DuckDB ``azure`` connection string from the account key, or None."""
    account_key = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
    if not account_key:
        return None
    return (
        f"DefaultEndpointsProtocol=https;AccountName={ACCOUNT};"
        f"AccountKey={account_key};EndpointSuffix=core.windows.net"
    )


def _is_scalar(duck_type: str) -> bool:
    """Return True for scalar (aggregatable) types, False for nested ones."""
    upper = duck_type.upper()
    return not any(tok in upper for tok in ("STRUCT", "MAP", "JSON", "UNION", "[]"))


def _json_safe(value: Any) -> Any:
    """Coerce a DuckDB cell value to something strict-JSON serialisable.

    Extends the solution's coercion with ``NaN``/``Inf`` → ``None``: those occur in
    the measurement data and would otherwise produce invalid JSON.
    """
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (dt.date, dt.datetime, dt.time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    return value


@dataclass(frozen=True)
class QueryResult:
    """The outcome of a successful read-only query."""

    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool = False

    @property
    def row_count(self) -> int:
        """Number of rows returned (after any truncation)."""
        return len(self.rows)

    def to_payload(self) -> dict[str, Any]:
        """Render as the JSON-safe ``{columns, rows, row_count, truncated}`` the UI eats."""
        return {
            "columns": self.columns,
            "rows": [[_json_safe(v) for v in row] for row in self.rows],
            "row_count": self.row_count,
            "truncated": self.truncated,
        }


@dataclass
class Explorer:
    """A DuckDB connection scoped to the capstone's Azure container.

    Mirrors the solution's ``Database``: an in-memory connection plus an instance
    lock taken around every execute+fetch, so the FastAPI threadpool can call the
    sync endpoints concurrently while DuckDB sees one statement at a time.
    """

    connection: duckdb.DuckDBPyConnection
    container: str = CONTAINER
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def connect_azure(cls) -> Explorer:
        """Open an in-memory DuckDB, load ``azure``, and create the storage secret."""
        conn_str = _connection_string()
        if conn_str is None:
            raise QueryError("set AZURE_STORAGE_ACCOUNT_KEY in assets/.env")
        con = duckdb.connect()
        con.execute("INSTALL azure; LOAD azure;")
        escaped = conn_str.replace("'", "''")
        con.execute(
            f"CREATE OR REPLACE SECRET az (TYPE azure, CONNECTION_STRING '{escaped}');"
        )
        return cls(connection=con)

    def table_uri(self, dataset: str, table: str) -> str:
        """Return the ``az://`` glob for one dataset table's parquet files."""
        return f"az://{self.container}/{dataset}/{table}/*.parquet"

    def discover(self) -> dict[str, list[str]]:
        """Glob the container once and return ``{dataset: [table, ...]}`` (sorted)."""
        sql = f"""
            SELECT DISTINCT
              split_part(replace(file, 'az://{self.container}/', ''), '/', 1) AS dataset,
              split_part(replace(file, 'az://{self.container}/', ''), '/', 2) AS tbl
            FROM glob('az://{self.container}/**/*.parquet')
            ORDER BY 1, 2
        """
        tables: dict[str, list[str]] = {}
        for dataset, tbl in self.run_sql(sql, max_rows=DESCRIBE_MAX).rows:
            tables.setdefault(dataset, []).append(tbl)
        return tables

    def register_views(self, tables: dict[str, list[str]]) -> None:
        """Create one schema per dataset and a view per ``(dataset, table)``.

        After this the UI (and the user) can query ``"<dataset>"."<table>"`` instead
        of spelling out ``read_parquet('az://...')``. This is trusted startup DDL, so
        it bypasses the read-only guard that protects the ``/api/query`` path.
        """
        for dataset in sorted(tables):
            self.connection.execute(f'CREATE SCHEMA IF NOT EXISTS "{dataset}";')
            for table in tables[dataset]:
                uri = self.table_uri(dataset, table)
                self.connection.execute(
                    f'CREATE OR REPLACE VIEW "{dataset}"."{table}" AS '
                    f"SELECT * FROM read_parquet('{uri}');"
                )

    def run_sql(self, sql: str, *, max_rows: int = DEFAULT_MAX_ROWS) -> QueryResult:
        """Execute a single read-only statement and return a :class:`QueryResult`.

        Raises :class:`QueryError` for empty input, non-read-only or multi-statement
        SQL, and any DuckDB execution error (surfaced, never swallowed) so typos come
        back to the client as a 400 rather than a 500.
        """
        statement = sql.strip().rstrip(";").strip()
        if not statement:
            raise QueryError("Empty SQL statement.")
        if ";" in statement:
            raise QueryError("Only a single statement is allowed (no ';').")
        keyword = statement.split(None, 1)[0].lower()
        if keyword not in _READ_ONLY_PREFIXES:
            raise QueryError(
                f"Only read-only queries are allowed; '{keyword}' is not permitted."
            )
        with self._lock:
            try:
                cursor = self.connection.execute(statement)
                columns = (
                    [d[0] for d in cursor.description] if cursor.description else []
                )
                fetched = cursor.fetchmany(max_rows + 1)
            except duckdb.Error as exc:
                raise QueryError(str(exc)) from exc
        truncated = len(fetched) > max_rows
        rows = [tuple(row) for row in fetched[:max_rows]]
        return QueryResult(columns=columns, rows=rows, truncated=truncated)

    def column_stats(self, dataset: str, table: str) -> dict[str, Any]:
        """Approximate per-column stats over the first ``STATS_SAMPLE`` rows.

        One sampled aggregate pass (count / approx-distinct / min / max), mirroring
        the catalog profiler, so this stays fast even on huge tables like
        ``measurement``. Nested columns are listed with ``None`` stats.
        """
        described = self.run_sql(
            f'DESCRIBE "{dataset}"."{table}"', max_rows=DESCRIBE_MAX
        )
        schema = [(name, dtype) for name, dtype, *_ in described.rows]
        scalar = [(name, dtype) for name, dtype in schema if _is_scalar(dtype)]

        cte = f'(SELECT * FROM "{dataset}"."{table}" LIMIT {STATS_SAMPLE})'
        selects = ["count(*) AS _n"]
        for name, _ in scalar:
            col = name.replace('"', '""')
            selects += [
                f'count("{col}") AS "nn::{name}"',
                f'approx_count_distinct("{col}") AS "d::{name}"',
                f'min("{col}")::VARCHAR AS "mn::{name}"',
                f'max("{col}")::VARCHAR AS "mx::{name}"',
            ]
        agg = self.run_sql(f"SELECT {', '.join(selects)} FROM {cte} s")
        row = dict(zip(agg.columns, agg.rows[0], strict=True))
        sampled = int(row["_n"] or 0)

        stats = {
            name: {
                "nulls": sampled - int(row[f"nn::{name}"] or 0),
                "distinct": int(d) if (d := row[f"d::{name}"]) is not None else None,
                "min": row[f"mn::{name}"],
                "max": row[f"mx::{name}"],
            }
            for name, _ in scalar
        }
        columns = [
            {
                "name": name,
                "type": dtype,
                **stats.get(
                    name, {"nulls": None, "distinct": None, "min": None, "max": None}
                ),
            }
            for name, dtype in schema
        ]
        return {
            "sampled_rows": sampled,
            "note": "approximate (sampled)",
            "columns": columns,
        }

    def close(self) -> None:
        """Close the underlying connection."""
        self.connection.close()


class QueryRequest(BaseModel):
    """An ad-hoc SQL statement to run read-only against the registered views."""

    sql: str = Field(min_length=1)
    max_rows: int | None = None


# Key into the per-(dataset, table) catalog lookups precomputed at startup.
type TableKey = tuple[str, str]


@dataclass
class CatalogState:
    """Everything the dashboard surfaces from the hand-authored ``catalog.yaml``.

    Precomputed once at startup (the file is ~150 KB) so request handlers read from
    memory — mirroring how the discovered table map is served. All fields are derived
    purely from the catalog data files; nothing here is hard-coded prose.

    - ``meta`` — the ``/api/catalog`` overview payload (or ``None`` if unavailable).
    - ``cols`` — ``{(dataset, table): {column: {description, references}}}`` for O(1)
      merge into the table-detail schema.
    - ``joins`` — ``{(dataset, table): {"outgoing": [...], "incoming": [...]}}`` FK graph.
    - ``error`` — set (with the rest left empty) when the catalog can't be read.
    """

    meta: dict[str, Any] | None = None
    cols: dict[TableKey, dict[str, dict[str, str | None]]] = field(default_factory=dict)
    joins: dict[TableKey, dict[str, list[dict[str, str]]]] = field(default_factory=dict)
    error: str | None = None


def _load_catalog(catalog_dir: Path) -> CatalogState:
    """Parse ``catalog.yaml`` and precompute the overview, per-column meta, and FK graph.

    Foreign keys are derived from each column's ``references`` (``"<table>.<column>"``,
    always within the same dataset): an *outgoing* edge on the source table and a mirror
    *incoming* edge on the target. Tables with neither keep empty lists; malformed refs
    (no ``.``) are skipped. Each dataset's ``er`` is the Mermaid ``erDiagram`` source
    built from those edges (``None`` when the dataset has no foreign keys — the landing
    page then lists its columns as ``tables`` instead). Raises on a missing/unparseable
    file — the caller degrades.
    """
    data = yaml.safe_load((catalog_dir / "catalog.yaml").read_text(encoding="utf-8"))

    cols: dict[TableKey, dict[str, dict[str, str | None]]] = {}
    joins: dict[TableKey, dict[str, list[dict[str, str]]]] = {}
    datasets_meta: list[dict[str, Any]] = []

    for ds in data.get("datasets", []):
        name = ds["name"]
        tables = ds.get("tables", [])
        n_columns = 0
        total_rows = 0
        for table in tables:
            key = (name, table["name"])
            columns = table.get("columns", [])
            n_columns += len(columns)
            total_rows += table.get("row_count") or 0
            cols[key] = {
                col["name"]: {
                    "description": col.get("description"),
                    "references": col.get("references"),
                }
                for col in columns
            }
            joins.setdefault(key, {"outgoing": [], "incoming": []})
        # Second pass (target tables now keyed) so incoming edges always land. The
        # same edges drive the Mermaid ER diagram, so build its relation lines here.
        er_relations: list[str] = []
        for table in tables:
            src = (name, table["name"])
            for col in table.get("columns", []):
                ref = col.get("references")
                if not ref or "." not in ref:
                    continue
                to_table, to_column = ref.rsplit(".", 1)
                joins[src]["outgoing"].append(
                    {
                        "from_column": col["name"],
                        "to_table": to_table,
                        "to_column": to_column,
                    }
                )
                # one-to-many: target (the "one") ||--o{ source (the "many") : fk
                er_relations.append(
                    f'    {to_table} ||--o{{ {table["name"]} : "{col["name"]}"'
                )
                tgt = (name, to_table)
                joins.setdefault(tgt, {"outgoing": [], "incoming": []})
                joins[tgt]["incoming"].append(
                    {
                        "from_table": table["name"],
                        "from_column": col["name"],
                        "to_column": to_column,
                    }
                )
        er = "erDiagram\n" + "\n".join(er_relations) if er_relations else None
        # A dataset with no foreign keys (e.g. cord19) has no real diagram — its ER
        # would be a single column box. The landing page lists its columns as a table
        # instead, so surface the tables + columns when there's no ``er``.
        dataset_tables = (
            None
            if er
            else [
                {
                    "name": table["name"],
                    "columns": [
                        {
                            "name": col["name"],
                            "type": col.get("type"),
                            "description": col.get("description"),
                        }
                        for col in table.get("columns", [])
                    ],
                }
                for table in tables
            ]
        )
        datasets_meta.append(
            {
                "name": name,
                "description": ds.get("description"),
                "n_tables": len(tables),
                "n_columns": n_columns,
                "total_rows": total_rows,
                "has_guide": (catalog_dir / f"{name}.guide.md").exists(),
                "er": er,
                "tables": dataset_tables,
            }
        )

    meta = {
        "available": True,
        "error": None,
        "container": data.get("container", CONTAINER),
        "generated_at": data.get("generated_at"),
        "profiled_from_first_n": data.get("profiled_from_first_n"),
        "stats_note": data.get("stats_note"),
        "datasets": datasets_meta,
    }
    return CatalogState(meta=meta, cols=cols, joins=joins)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Wire up Azure and discover the tables once; degrade (don't crash) on failure."""
    load_dotenv(_ENV_PATH)
    app.state.explorer = None
    app.state.tables = {}
    app.state.error = None
    try:
        explorer = Explorer.connect_azure()
        tables = explorer.discover()
        explorer.register_views(tables)
        app.state.explorer = explorer
        app.state.tables = tables
        logger.info(
            "Data explorer ready: %d datasets, %d tables.",
            len(tables),
            sum(len(t) for t in tables.values()),
        )
    except Exception as exc:  # report, don't crash before uvicorn binds
        app.state.error = str(exc)
        logger.warning("Data explorer not configured: %s", exc)

    # Catalog metadata loads independently of Azure: either can fail on its own.
    app.state.catalog = CatalogState()
    try:
        app.state.catalog = _load_catalog(_CATALOG_DIR)
        logger.info(
            "Catalog loaded: %d datasets.", len(app.state.catalog.meta["datasets"])
        )
    except Exception as exc:  # report, don't crash before uvicorn binds
        app.state.catalog = CatalogState(error=str(exc))
        logger.warning("Catalog not loaded: %s", exc)

    yield
    if app.state.explorer is not None:
        app.state.explorer.close()


app = FastAPI(title="Data explorer — health-open-data", lifespan=lifespan)


@app.exception_handler(QueryError)
async def _query_error_handler(_: Any, exc: QueryError) -> JSONResponse:
    """Turn a rejected/failed query into a 400 with the message inline (never a 500)."""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def _require_explorer() -> Explorer:
    """Return the live explorer or 400 with the precise startup error."""
    explorer = app.state.explorer
    if explorer is None:
        raise HTTPException(
            status_code=400, detail=app.state.error or "Not configured."
        )
    return explorer


def _require_table(dataset: str, table: str) -> Explorer:
    """Validate ``(dataset, table)`` against the discovered map, else 404."""
    explorer = _require_explorer()
    if table not in app.state.tables.get(dataset, []):
        raise HTTPException(status_code=404, detail=f"Unknown table: {dataset}.{table}")
    return explorer


@app.get("/api/tables")
def list_tables() -> dict[str, Any]:
    """The discovered ``{dataset: [tables]}`` map (served from memory; no DuckDB hit)."""
    return {
        "ready": app.state.error is None,
        "error": app.state.error,
        "container": CONTAINER,
        "datasets": [
            {"name": name, "tables": tables}
            for name, tables in app.state.tables.items()
        ],
    }


@app.get("/api/catalog")
def catalog_overview() -> dict[str, Any]:
    """The hand-authored catalog overview (descriptions, counts, doc/ER availability).

    Served straight from ``app.state`` (no DuckDB hit). ``available: false`` with an
    ``error`` when the catalog failed to load — the landing page degrades gracefully.
    """
    catalog: CatalogState = app.state.catalog
    if catalog.meta is None:
        return {"available": False, "error": catalog.error, "datasets": []}
    return catalog.meta


@app.get("/api/tables/{dataset}/{table}")
def table_detail(dataset: str, table: str) -> dict[str, Any]:
    """Schema, a 50-row sample, exact row count, and a starter query for one table.

    Each schema entry is augmented with the catalog's ``description`` and FK
    ``references`` (both ``None`` when absent), and the table's foreign-key ``joins``
    are attached — all additive, so the response stays backward compatible.
    """
    explorer = _require_table(dataset, table)
    described = explorer.run_sql(
        f'DESCRIBE "{dataset}"."{table}"', max_rows=DESCRIBE_MAX
    )
    catalog: CatalogState = app.state.catalog
    col_meta = catalog.cols.get((dataset, table), {})
    schema = [
        {
            "name": name,
            "type": dtype,
            "description": col_meta.get(name, {}).get("description"),
            "references": col_meta.get(name, {}).get("references"),
        }
        for name, dtype, *_ in described.rows
    ]
    sample = explorer.run_sql(
        f'SELECT * FROM "{dataset}"."{table}" LIMIT {SAMPLE_ROWS}', max_rows=SAMPLE_ROWS
    )
    row_count = explorer.run_sql(f'SELECT count(*) FROM "{dataset}"."{table}"').rows[0][
        0
    ]
    return {
        "dataset": dataset,
        "table": table,
        "row_count": int(row_count),
        "schema": schema,
        "joins": catalog.joins.get((dataset, table), {"outgoing": [], "incoming": []}),
        "sample": sample.to_payload(),
        "starter_query": f'SELECT * FROM "{dataset}"."{table}" LIMIT {SAMPLE_ROWS}',
    }


@app.get("/api/tables/{dataset}/{table}/stats")
def table_stats(dataset: str, table: str) -> dict[str, Any]:
    """On-demand approximate per-column stats over the first ``STATS_SAMPLE`` rows."""
    explorer = _require_table(dataset, table)
    return explorer.column_stats(dataset, table)


@app.post("/api/query")
def run_query(request: QueryRequest) -> dict[str, Any]:
    """Run a single read-only statement; ``QueryError`` surfaces as a 400."""
    explorer = _require_explorer()
    max_rows = min(request.max_rows or DEFAULT_MAX_ROWS, MAX_ROWS)
    return explorer.run_sql(request.sql, max_rows=max_rows).to_payload()


# Serve the catalog's data files (the *.guide.md + catalog.yaml) so the landing page
# can fetch the guides. ER diagrams are generated from catalog.yaml (in /api/catalog)
# and rendered client-side, so nothing binary is served here. Mount the specific
# assets/catalog/ subdir ONLY — never assets/ itself, which holds the .env.
if _CATALOG_DIR.exists():
    app.mount("/catalog", StaticFiles(directory=_CATALOG_DIR), name="catalog")

# Mount the static client LAST and only on data-explorer/ — never on assets/, which
# holds the .env. The /api/* routes above are matched first.
app.mount("/", StaticFiles(directory=_WEB_DIR, html=True), name="web")


def main() -> None:
    """Launch the dev server on a single uvicorn worker."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    uvicorn.run(app, host="127.0.0.1", port=PORT)


if __name__ == "__main__":
    main()
