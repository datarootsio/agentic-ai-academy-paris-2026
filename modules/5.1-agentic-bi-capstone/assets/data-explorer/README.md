# Data explorer

A tiny, standalone dev tool for poking at the capstone's five health datasets
(48 tables, ~5.5 GB) that live as parquet in the Azure Blob container
`health-open-data`. Browse the tables, peek at their schema + sample rows,
eyeball per-column stats, and run ad-hoc **read-only** SQL — all backed by DuckDB
querying the parquet *in place* on Azure (`az://...`), with the paths hardcoded so
you never have to remember them.

It is independent of the `agentic_bi` package / `solution/` — a single PEP 723
script plus two static files, run with `uv`.

```
data-explorer/
├── server.py     # PEP 723 single-file FastAPI app (the only .py)
├── index.html    # two-pane shell
├── app.js        # vanilla JS: fetch + render
└── README.md
```

## Prerequisites

- [`uv`](https://docs.astral.sh/uv/) (resolves the PEP 723 deps on first run).
- The Azure account key in **`assets/.env`** (the parent dir), as
  `AZURE_STORAGE_ACCOUNT_KEY=...`. That file is already git-ignored. The key never
  leaves the server. Without it the app still boots and the page shows a banner
  telling you what's missing.

> The account key is **write-capable**, so the SQL endpoint is read-only-guarded
> (only `SELECT`/`WITH`/`DESCRIBE`/… single statements). This blocks an accidental
> `COPY ... TO 'az://...'` from overwriting blobs.

## Launch

From anywhere in the repo (the `.env` is loaded by absolute path):

```bash
uv run --script modules/5.1-agentic-bi-capstone/assets/data-explorer/server.py
```

It globs the container once (~1s) and binds **`127.0.0.1:8001`** (the solution's
dev API uses 8000). Open <http://127.0.0.1:8001/>.

> Run a **single worker**. The DuckDB connection is process-local and serialized by
> an in-process lock, so do **not** pass `--workers N` or `reload=True` — each would
> get its own connection / re-glob and the lock would no longer serialize access.

## Verify

```bash
# 1. discovery: ready:true, 5 datasets, ~48 tables
curl -s localhost:8001/api/tables | python -m json.tool

# 2. one table: schema, a 50-row sample, exact row_count, starter_query
curl -s localhost:8001/api/tables/synthea/person | python -m json.tool

# 3. on-demand per-column stats (distinct / nulls / min / max over the sample)
curl -s localhost:8001/api/tables/coherent/conditions/stats | python -m json.tool

# 4. happy query
curl -s -X POST localhost:8001/api/query \
  -H 'content-type: application/json' \
  -d '{"sql":"SELECT count(*) AS n FROM \"coherent\".\"patients\""}'

# 5. read-only guard -> 400 (write is rejected, not executed)
curl -s -X POST localhost:8001/api/query \
  -H 'content-type: application/json' \
  -d '{"sql":"DROP TABLE synthea.person"}'

# 6. the secret is never served (StaticFiles is mounted on data-explorer/, not assets/)
curl -s -o /dev/null -w '%{http_code}\n' localhost:8001/.env   # -> 404
```

In the browser: click a table on the left → its schema + 50-row sample render and
the SQL editor is prefilled with the starter query. **Run** executes it, **Column
stats** computes the sampled stats, and **Download CSV** saves the current result
client-side.

## Endpoints

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/api/tables` | `{ready, error, container, datasets:[{name, tables}]}` |
| `GET` | `/api/tables/{dataset}/{table}` | schema, 50-row sample, `row_count`, `starter_query` |
| `GET` | `/api/tables/{dataset}/{table}/stats` | approximate per-column `distinct/nulls/min/max` |
| `POST` | `/api/query` `{sql, max_rows?}` | `{columns, rows, row_count, truncated}`; rejected/failed SQL → **400** |

## Scope

Deliberately minimal: no charts, no auth, no write/DDL SQL, no packaging, no tests,
no dependency on `solution/`. Column stats are **sampled** (first 100k rows) so they
stay fast on big tables like `measurement`; `row_count` is exact.
