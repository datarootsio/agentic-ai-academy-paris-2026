# Flooded-context harness — backend

A deliberately over-mounted MCP client: ~10 junk servers (verbose dummy tools),
three **real, credential-free** reference servers (git / filesystem / time), and
one **token-bomb** server that dumps a whole table. A small-context Azure model
(**gpt-4o-mini**, 128K window) drives it, called through the OpenAI **Responses
API** on Azure's `/openai/v1/` endpoint (no `api_version`). Two leaks, two fixes —
and it narrates itself live over Server-Sent Events.

```
                 ┌─ junk0..junk9   (≈60 verbose dummy tools — flood the prompt)
   gpt-4o-mini ──┼─ time/git/fs    (real reference servers, via uvx/npx)
   (128K window) └─ inventory      (dump_inventory_table → whole table, one blob)
```

The bomb reads a local **DuckDB** catalog (`harness.data` →
`backend/assets/beers.duckdb`) — no Postgres, no secrets. Beer/inventory
questions route only to the bomb's inventory tool (steered by the system prompt
and that tool's description), never to git/fs/time.

## What's instrumented

- **`GET /api/events`** — the live "behind the scenes" SSE stream. Replays each
  server's startup (`server_ready` / `server_failed`), then for every turn:
  `tool_call` (name + truncated args; `search_tools` tagged as tool discovery),
  `tool_result` (its size in chars), `overflowed`, and the running `budget`.
- **`POST /api/chat`** — runs one turn against the shared agent (started once, at
  boot) and returns the reply plus a **model-sourced** budget: `used` is the
  model's own peak `input_tokens` for the turn; on an overflow, `used`/`limit`
  are parsed from the context-length 400 body when it states them. The
  Responses API's overflow body gives no token counts, so the bar then pins just
  past `HARNESS_CONTEXT_WINDOW` (shown as limit + 1). No tiktoken tally.
- **`POST /api/reset`** — clears the conversation history and empties the bar.
- **`GET /api/budget`** — offline-safe: with no Azure it prices the startup flood
  + a full dump with tiktoken; once a turn has run it surfaces the model's number.

## Run it

```bash
# 1. Build the local beer catalog once (gitignored; no Postgres, no secrets):
uv run ../../../assets/generate_beers.py     # → backend/assets/beers.duckdb

# 2. Install + configure, then serve:
uv sync
cp .env.example .env     # set AZURE_OPENAI_* (for the chat path only)
uv run harness
```

The MCP servers start **once** at boot and are reused across turns. Watch them
come up:

```bash
curl -N localhost:8000/api/events     # server_ready for junk + time + git + fs + bomb
```

### 1. Broken baseline

Ask the agent to summarize the whole inventory; `dump_inventory_table` fires,
returns a ~300K-token blob, and the next model request **overflows** gpt-4o-mini's
128K window — caught and shown as `overflowed` (HTTP 200, never a raw 500).

### 2. Fix A — tool search

```bash
HARNESS_TOOL_SEARCH=true uv run harness
```

`defer_loading()` withholds every server's tool defs; the model discovers tools on
demand (pydantic-ai's local `search_tools` fallback; pydantic-ai only enables
native tool search for gpt-5.4+). The startup flood collapses — the log shows the
discovery call, then the real call. `harness.agent.AzureResponsesModel` strips the
wire-level `defer_loading` flag pydantic-ai would otherwise send on discovered
tools, which Azure rejects without native tool search (`Deferred tools require
tools.tool_search`).

### 3. Fix B — code mode

```bash
uv sync --extra code-mode
HARNESS_TOOL_SEARCH=true HARNESS_CODE_MODE=true uv run harness
```

`CodeMode` (pydantic-ai-harness, Monty sandbox) lets the model write Python that
calls tools, filters, and aggregates — only the **answer** returns, so the table
never enters context. The log shows a single `run_code` call instead of a dump,
and the budget stays low.

## Measure it offline (no Azure, no network)

The startup flood is verifiable without any LLM — a `TestModel` records the exact
tool defs the prompt would carry (no tool calls). Reference servers are off here so
it stays offline:

```bash
HARNESS_REFERENCE_SERVERS=false uv run python -m harness.measure
```

```
Startup tool definitions (what the prompt pays before any message):
  broken (all mounted):    61 tools,  10685 tk
  tool search (deferred):   1 tools,    174 tk
  → 98% fewer startup tokens
```

Your exact tokens vary with `HARNESS_JUNK_*`. This mirrors Anthropic's tool-search
figure (≈55K → ≈8.7K) at small scale — here the deferred set is a single
`search_tools` meta-tool, so the cut is even steeper. The bomb is starker still:
one `dump_inventory_table` is ≈300K tokens — well past the 128K window.

## Environment

| Variable | Default | Meaning |
|----------|---------|---------|
| `HARNESS_DUCKDB_PATH` | `backend/assets/beers.duckdb` | Local beer catalog (built by `assets/generate_beers.py`) |
| `AZURE_OPENAI_ENDPOINT` / `_API_KEY` / `_DEPLOYMENT` | — | Small-context model (chat path only) |
| `HARNESS_TEMPERATURE` / `HARNESS_MAX_TOKENS` | `0.0` / `1024` | Close-to-repeatable, capped turns (no seed on the Responses API). Leave `HARNESS_TEMPERATURE` blank for reasoning deployments (e.g. gpt-6-luna), which reject `temperature` |
| `HARNESS_JUNK_SERVERS` / `HARNESS_JUNK_TOOLS` | `10` / `6` | Size of the flood |
| `HARNESS_BOMB_ROWS` | `2000` | Rows in the dumped table (≈300K tokens) |
| `HARNESS_REFERENCE_SERVERS` | `true` | Mount the real git/fs/time servers |
| `HARNESS_TOOL_SEARCH` | `false` | Fix A |
| `HARNESS_CODE_MODE` | `false` | Fix B (needs `--extra code-mode`) |
| `HARNESS_CONTEXT_WINDOW` | `128000` | The model's window — the bar's limit |

## Tests

```bash
uv run pytest            # offline: model builder + overflow parsing, no network
uv run ruff check
uv run ruff format --check
```
