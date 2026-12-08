# RAG hybrid search: reference solution

A FastAPI app that answers questions about the two beer books from the library
built in module 1.2. It serves `GET /ask?query=...`, retrieves the most relevant
passages from the `chunks` table, and lets `gpt-6-luna` answer from just
those.

```
 question ──► embed it ──► retrieve top 5 ──► LLM ──► {"answer": ..., "sources": [...]}
              (same model    keyword, semantic     gpt-6-luna,
               as 1.2)       or hybrid (RRF)       context only
                                  │
                       your rag_<name> database
                     (or rag_trainer), from 1.2
```

Nothing is loaded or embedded here: 1.2 did that once. Per question, the app
embeds one short string and runs one SQL query.

## Files

| File | What it does |
|------|--------------|
| `src/app.py` | FastAPI app: reads `PG_URL`, checks the table at startup, opens one connection pool, picks the search function from `MODE`, and runs the LLM over the retrieved chunks |
| `src/retrieval.py` | The three searches (`keyword_search`, `semantic_search`, `hybrid_search`), the query embedder and `table_stats` |
| `.env.example` | The three variables the app needs |
| `pyproject.toml`, `uv.lock` | Dependencies (`uv sync` installs them) |

## Configure

```bash
cp .env.example .env
```

| Variable | Value |
|----------|-------|
| `AZURE_OPENAI_ENDPOINT` | Your Azure AI Foundry resource, `https://<resource>.openai.azure.com` or the portal's `.../openai/v1` form. The app always uses the v1 API, so no API version is needed. |
| `AZURE_OPENAI_API_KEY` | Its key. The resource needs deployments named `text-embedding-3-large` and `gpt-6-luna`. |
| `PG_URL` | The same URL as in 1.2: the shared login, ending in the database that holds your `chunks` table, e.g. `postgresql://<username>:<password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<your-name>?sslmode=require` |

Your 1.2 run didn't finish? End `PG_URL` in `/rag_trainer` instead: the
trainer's copy of the 1.2 reference output. Everyone shares it, so read from it
and never write to it.

## Run it

```bash
cd src
MODE=hybrid uv run uvicorn app:app
# Retrieving from rag_<your-name>: 663 chunks
```

Then ask a question at <http://localhost:8000/docs>, or:

```bash
curl "http://localhost:8000/ask?query=Who%20made%20porter%20popular%20in%20London%3F"
```

`MODE` picks the retrieval strategy, without changing code:

| `MODE` | How it ranks | Good at | Misses |
|--------|--------------|---------|--------|
| `keyword` | Postgres full text: `plainto_tsquery` + `ts_rank` (GIN index) | exact names, places, years | paraphrases; every word must match, so long questions often return nothing |
| `semantic` | cosine distance `<=>` to the question's embedding (HNSW index) | paraphrases, vague questions | rare proper nouns and exact dates |
| `hybrid` (default) | Reciprocal Rank Fusion of the top 50 of both, in one SQL CTE | both | |

An unknown `MODE` silently falls back to `hybrid`.

## How it works

**Startup check.** Before serving, `check_library()` opens one connection to
`PG_URL`'s database and checks that `chunks` exists, has rows, and has 1536-dim
vectors. If not, the app refuses to start with Postgres' own error plus the way
out ("end PG_URL in /rag_trainer"). A bot that fails at startup is easier to fix
than one that answers "I don't know" to everything.

**Embedding the question.** `text-embedding-3-large` with `dimensions=1536`,
exactly what 1.2 used for the passages. A different model or size makes the
distances meaningless, or fails on mismatched dimensions.

**Hybrid search (RRF).** Two candidate lists of up to 50 chunks each, one by
vector distance and one by keyword rank. Each chunk scores
`1 / (60 + rank)` per list it appears in, and the top 5 by total score win.
Ranks, not raw scores, are combined, so the two scales never need to be
comparable. It's plain SQL on stock Postgres + pgvector (no BM25 extension), so
it runs on Azure Database for PostgreSQL.

**Generation.** The five passages go into the prompt as context; the system
prompt tells the model to answer only from them and to say so when they're not
enough. `gpt-6-luna` is a reasoning model, called through the Responses API
with reasoning off: the answer is in the context, not a puzzle, and the model
only accepts `temperature` that way. `temperature=0` keeps answers close to
repeatable for the benchmark (the Responses API has no `seed`), and requests
are not stored. The response lists the ids and sources of the chunks used.

Tunables are constants at the top of `src/retrieval.py`: `TOP_K = 5`,
`CANDIDATE_POOL = 50`, `RRF_K = 60`. The models are `EMBED_MODEL` / `EMBED_DIM`
there and `GEN_MODEL` in `src/app.py`.

## Benchmark

With the app running, from the module folder:

```bash
uv run assets/bench.py http://localhost:8000 -v
```

It asks the 10 questions in `assets/questions.yaml` and has an LLM judge the
answers. Run it once per `MODE` to compare the strategies; hybrid should score
highest (typically 7 to 9 out of 10).

## Checks

```bash
uvx ruff check src && uvx ruff format --check src
```
