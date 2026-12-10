# Book-search MCP server

A **thin MCP server** that exposes beer-book retrieval as a single tool,
`search_books`. The brain stays in your Claude client; this server owns the
**retrieval** — the same keyword / semantic / hybrid search you built in module
2.1, run **itself** against a Postgres `chunks` table — and returns the top
matches.

```
Claude client ──(MCP)──▶ beer-search server ──(SQL)──▶ Postgres (chunks)
   (the brain)             (this, ~70 lines,            (full-text + pgvector)
                            holds PG + Azure creds)            │
                                  └──(embed query)──▶ Azure OpenAI  (semantic/hybrid only)
```

It reuses module 2.1's retrieval over a `chunks(id, source, content, embedding)`
table. The default mode is **hybrid** (Reciprocal Rank Fusion of full-text +
pgvector), with `semantic` and `keyword` reachable via the `mode` argument.

One tool:

| Tool | Signature | Returns |
|------|-----------|---------|
| `search_books` | `(query: str, limit: int = 5, mode: str = "hybrid")` | `list[QueryResult]` — `id`, `source`, `content`, `similarity` |

## Configure

You need [`uv`](https://docs.astral.sh/uv/) and Python 3.13+. The server connects
directly to Postgres and (for embeddings) to Azure OpenAI, so it holds those
credentials. **What it needs depends on the mode:**

| Mode | Postgres (`PG_URL`) | Azure OpenAI |
|------|:---:|:---:|
| `keyword` | ✅ | — |
| `semantic` | ✅ | ✅ |
| `hybrid` *(default)* | ✅ | ✅ |

`PG_URL` is the one you used in module 2.1: the shared `agentic-ai-academy` server,
ending in **your own** database (`/rag_<your-name>`, built in 1.2) or, if yours
isn't usable, the trainer's read-only copy (`/rag_trainer`).

Put the values in a `.env` in this folder:

```bash
cp .env.example .env       # then fill in PG_URL, AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY
uv sync                    # install deps (optional: `uv run` does it on first launch)
uv run pytest -q           # offline tests, no DB or Azure needed
```

The server loads that `.env` **from its own folder**, wherever it is launched
from, so the Claude Code and Claude Desktop setups below don't need the
credentials repeated. Real environment variables (`--env`, `"env": {...}`, `-e`)
take precedence over the file.

`AZURE_OPENAI_ENDPOINT` accepts either form the Azure portal shows,
`https://<resource>.openai.azure.com/` or `https://<resource>.openai.azure.com/openai/v1/`;
the server normalizes it to the v1 API, which needs no `api_version`.

The Azure embedder is built **lazily**, on the first `semantic`/`hybrid` call —
so `mode="keyword"` works with `PG_URL` alone, and the server imports with no
credentials at all.

## Run it locally (stdio)

A local client launches the server as a subprocess and talks to it over stdio.

### Claude Code

From this directory:

```bash
claude mcp add beer-search -- uv run --directory "$(pwd)" book-search-mcp
claude mcp list            # beer-search: ... - ✔ Connected
```

`--directory` makes `uv` resolve this project's dependencies, whatever folder
Claude Code is started from. No `.env` (or you want different values)? Pass the
variables explicitly; they are stored in Claude Code's config:

```bash
claude mcp add beer-search \
  --env PG_URL='postgresql://<username>:<password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<your-name>?sslmode=require' \
  --env AZURE_OPENAI_ENDPOINT=https://<your-resource>.openai.azure.com/openai/v1/ \
  --env AZURE_OPENAI_API_KEY=... \
  -- uv run --directory "$(pwd)" book-search-mcp
```

The default scope is `local`: the server is available in Claude Code sessions
started in **this project** (the git repo you ran the command in). Add
`--scope user` to have it in every project.

Then start a new session (`claude`) and ask *"what does the corpus say about
lagering temperatures?"* → Claude calls `search_books` and cites real chunks.
`/mcp` in a session shows the server and its tool; remove it with
`claude mcp remove beer-search`.

### Claude Desktop

Find the absolute paths you need first:

```bash
which uv    # e.g. /Users/<you>/.local/bin/uv
pwd         # this folder
```

Edit `claude_desktop_config.json` (Settings → Developer → Edit Config; on macOS
it is `~/Library/Application Support/Claude/claude_desktop_config.json`, on
Windows `%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "beer-search": {
      "command": "/ABSOLUTE/PATH/TO/uv",
      "args": ["run", "--directory", "/ABSOLUTE/PATH/TO/mcp-server", "book-search-mcp"]
    }
  }
}
```

Fully quit and reopen Claude Desktop. Settings → Developer should show
`beer-search` as running, and its `search_books` tool appears in the chat's tools
menu.

> Use **absolute** paths for both `command` and `--directory`. Claude Desktop
> does not run from this folder, and on macOS it does not see your shell's
> `PATH`: a bare `"command": "uv"` fails with `spawn uv ENOENT` when `uv` is in
> `~/.local/bin` or Homebrew.

The credentials come from the `.env` in this folder. Without one, add an `env`
block next to `args`:

```json
      "env": {
        "PG_URL": "postgresql://<username>:<password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<your-name>?sslmode=require",
        "AZURE_OPENAI_ENDPOINT": "https://<your-resource>.openai.azure.com/openai/v1/",
        "AZURE_OPENAI_API_KEY": "..."
      }
```

If it doesn't start, check the log at `~/Library/Logs/Claude/mcp-server-beer-search.log`
(macOS) or `%APPDATA%\Claude\logs\` (Windows).

## Run it remotely (HTTP)

For someone else (the trainer) to use your server, serve it over HTTP and share
the URL — no files to copy, no local Python, and they never see your DB or Azure
credentials (the server holds them).

Locally, over HTTP, for a quick check (reads `.env` like the stdio setup):

```bash
MCP_TRANSPORT=http uv run book-search-mcp
# serves at http://0.0.0.0:8000/mcp  (PORT=... to change the port)
```

Containerized (the `Dockerfile` defaults to HTTP transport; the `.env` is **not**
baked into the image, you pass it at run time):

```bash
docker build -t book-search-mcp .
docker run --rm -p 8000:8000 --env-file .env book-search-mcp
# or: -e PG_URL=... -e AZURE_OPENAI_ENDPOINT=... -e AZURE_OPENAI_API_KEY=...
```

Add it to Claude Code by URL:

```bash
claude mcp add --transport http beer-search http://localhost:8000/mcp   # local check
claude mcp add --transport http beer-search https://your-host/mcp       # deployed
```

To use it from **Claude Desktop** (or claude.ai), add it as a custom connector
(Settings → Connectors → Add custom connector) with the `https://your-host/mcp`
URL. Connectors are reached from Anthropic's cloud, not from your laptop, so the
URL must be publicly reachable over HTTPS; `localhost` does not work there.

> The HTTP endpoint has **no authentication**: anyone with the URL can query
> your corpus (read-only, but on your Azure bill for `semantic`/`hybrid`). Fine
> for a short demo; put it behind auth or tear it down afterwards.

## Environment

| Variable | Default | Meaning |
|----------|---------|---------|
| `PG_URL` | — | Your 2.1 connection string, ending in `/rag_<your-name>` or `/rag_trainer` (the database with the `chunks` table) |
| `AZURE_OPENAI_ENDPOINT` | — | Azure OpenAI resource endpoint, either portal form (semantic/hybrid only) |
| `AZURE_OPENAI_API_KEY` | — | Azure OpenAI key (semantic/hybrid only) |
| `MCP_TRANSPORT` | `stdio` | `http` to serve over a URL |
| `MCP_HOST` / `PORT` | `0.0.0.0` / `8000` | HTTP bind address (when `MCP_TRANSPORT=http`) |

## Notes

- **The secrets model.** Unlike a thin client, this door does the search itself,
  so it holds the credentials. For the default `hybrid` (and `semantic`) mode that
  means **Postgres *and* Azure OpenAI**. Switch to `mode="keyword"` for a
  full-text-only door that needs Postgres alone — handy when you don't want to
  hand over Azure creds. Mounted locally with `--env` or an `env` block, the
  credentials also land in the client's config file; "keys stay with you" only
  holds when you host it.
- **`fastmcp` vs `mcp.server.fastmcp`.** This uses the standalone
  [`fastmcp`](https://gofastmcp.com) package (`from fastmcp import FastMCP`).
  Module 5.1's server uses the *bundled* `mcp.server.fastmcp` shipped inside the
  `mcp` SDK. Same `FastMCP` API and decorator; two different packages. The
  standalone one ships extras (`fastmcp run`, `fastmcp install`, HTTP transport
  ergonomics) the bundled copy lacks.
- **The pool lives in a `lifespan`.** The server opens one async Postgres pool
  for its lifetime (a FastMCP `lifespan` context manager) and every `search_books`
  call borrows a connection from it.
- A `list[QueryResult]` return is serialized by FastMCP as
  `{"result": [ ... ]}` in `structuredContent` (only object-typed returns map
  1:1). The client still sees a clean list.
