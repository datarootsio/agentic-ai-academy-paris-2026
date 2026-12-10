# The flooded room — Part 2 harness

A prebuilt, deliberately-broken setup for the advanced segment: a small-context
model (**gpt-4o-mini**, 128K window) with **too many MCP servers** mounted,
instrumented so the context flood is visible live — then fixed with **tool
search** and **code mode**.

```
harness/
├── backend/    pydantic-ai client mounting ~14 MCP servers + a live SSE trace
└── frontend/   React/Vite UI: a chat box, a "behind the scenes" log, a budget bar
```

Mounted servers: ~10 junk (verbose dummy tools), three **real, credential-free**
reference servers (git / filesystem / time, via `uvx`/`npx`), and one **token
bomb** that dumps a whole table. The bomb reads a local **DuckDB** beer catalog —
**no secrets** except the Azure model that drives the agent.

## Run order

1. **Generate the catalog** (once) — a local, gitignored `beers.duckdb`. No
   Postgres, no `PG*` env, no secrets:

   ```bash
   uv run modules/4.1-agents-102-mcps-skills/assets/generate_beers.py
   # …or, from solution/harness/backend:  uv run ../../../assets/generate_beers.py
   ```

2. **Backend** — see [`backend/README.md`](backend/README.md). Start with the
   broken baseline, then flip `HARNESS_TOOL_SEARCH=true` (fix A) and
   `HARNESS_CODE_MODE=true` (fix B, after `uv sync --extra code-mode`).

   ```bash
   cd backend && uv sync && cp .env.example .env
   uv run uvicorn harness.main:app      # serves :8000; MCP servers start once
   ```

3. **Frontend** — point it at the backend and watch the log + budget bar:

   ```bash
   cd frontend && npm install
   VITE_API_URL=http://127.0.0.1:8000 npm run dev   # opens :5173
   ```

## What to show

- **Servers start once**: the "behind the scenes" log lists each MCP server coming
  up at boot — junk, the real git/fs/time servers, and the bomb — not per question.
- **The budget is the model's own**: ask the agent to find a beer; the log shows
  the inventory tool call and its result size, and the bar fills to the model's
  reported `input_tokens` — growing as the conversation does. **Reset** empties it.
- **The bomb**: ask it to summarize the whole inventory; the dump (~300K tokens)
  blows past gpt-4o-mini's 128K window — a real model overflow, caught and shown
  in red (never a raw 500).
- **Fix A** (tool search): restart with `HARNESS_TOOL_SEARCH=true`; the log shows a
  `search_tools` discovery call before the real one, and the startup flood collapses
  to a single meta-tool.
- **Fix B** (code mode): with `HARNESS_CODE_MODE=true` the log shows one `run_code`
  call instead of a table dump — the model computes in a sandbox and returns only
  the answer, so the budget stays low.

No Azure? The flood is still measurable without an LLM:
`HARNESS_REFERENCE_SERVERS=false python -m harness.measure` is **fully offline** — a
`TestModel` records the tool *definitions* the prompt would carry. `GET /api/budget`
and `GET /api/events` also work without it; only `POST /api/chat` needs the Azure
deployment.


## Inspect the catalog (ground truth)

The bomb's `dump_inventory_table` just serves this local DuckDB table, so you can
open it directly and check the agent against it — the quickest way to catch a
hallucinated answer is to compare the model's numbers to a real query.

**With the DuckDB CLI** (`brew install duckdb` if you don't have it). Paths are
from `solution/harness/`:

```bash
duckdb backend/assets/beers.duckdb        # interactive REPL; Ctrl-D to quit
```

```sql
DESCRIBE beers;                            -- 14 columns: code, name, style, price_cents, …
SELECT count(*) FROM beers;                -- 5000 rows
-- a real aggregation to ask the agent for, then verify here:
SELECT style, round(avg(price_cents) / 100, 2) AS avg_price
FROM beers GROUP BY style ORDER BY avg_price DESC LIMIT 5;
```

Or one-shot, without the REPL:

```bash
duckdb backend/assets/beers.duckdb "SELECT style, count(*) AS n FROM beers GROUP BY style;"
```

**With Python (no CLI needed)** — the same data through the harness, i.e. exactly
what the tool hands the model:

```bash
cd backend
# the typed rows the bomb returns:
uv run python -c "from harness.data import dump_beers; r = dump_beers(2000); print(len(r), 'rows; first:', r[0].name, '·', r[0].style, '·', r[0].price_cents)"
```

Ask the agent the same question ("average price by style, top 5") and compare:
under code mode it should match these numbers exactly — a fabricated answer won't.
