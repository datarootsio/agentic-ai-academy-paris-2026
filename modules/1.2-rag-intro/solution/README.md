# RAG intro: reference solution

One script, `scripts/prepare_dataset.py`, in the same style as 2.1's: it turns two
public-domain books into something you can search by meaning. First **locally**
(the chunks and their embeddings in files on your laptop), then in **your own
database** on the shared Azure Postgres server.

```
 1. LOAD          2. CHUNK          3. EMBED              4. STORE                     5. VERIFY
 Gutenberg  --->  400 words,  --->  text-embedding-  ---> --local: the files below ---> counts, dims,
 - licence        50 overlap        3-large @ 1536d       Postgres: CREATE DATABASE     (indexes), one
                                                          <yours> + pgvector +          semantic query
                                                          chunks (TRUNCATE + INSERT)
   |                 |                  |
 data/raw/       data/chunks       data/embeddings
                   .jsonl            .jsonl
```

Each step is a numbered section of the script. Embedding is the only step that
costs money, so its output is saved and re-used while the chunks stay the same:
moving from local to Postgres doesn't embed anything again.

## Run it

```bash
cp .env.example .env      # Azure endpoint + key; PG_URL only for the Postgres run
uv run scripts/prepare_dataset.py --text-only   # load + chunk: no Azure, no DB
uv run scripts/prepare_dataset.py --local       # + embed, search the local files
uv run scripts/prepare_dataset.py               # + store in your database
uv run scripts/prepare_dataset.py --local --question "Who made porter popular in London?"
```

`uv run` installs the dependencies listed at the top of the script (PEP 723); no
`uv sync` needed. It exits with 1 if a verify check fails.

## Local first

With `--local` the two JSONL files *are* the store. Step 5 checks them (663
vectors, 1,536 dimensions each, all of length 1.0) and answers a question with a
brute-force search in Python: one dot product per chunk, highest first
(`search_local`). The vectors are normalised, so the dot product is the cosine
similarity. At 663 chunks that is instant; at millions you need an index, which
is what Postgres adds.

## Then the shared Postgres server

The class shares one Azure Postgres server, `agentic-ai-academy`, and one login.
Everyone creates **their own database** on it (`rag_<yourname>`): put its name at
the end of `PG_URL`. The script:

1. connects to it, and if it doesn't exist yet, connects to the server's
   `postgres` database and runs `CREATE DATABASE` first (`connect`);
2. runs `CREATE EXTENSION IF NOT EXISTS vector` (the trainer allow-listed
   pgvector on the server; each database still enables it once), creates the
   `chunks` table and its two indexes, and replaces the rows in one transaction
   (`store`);
3. checks rows, dimensions and indexes, and answers the question with pgvector's
   `<=>` (`verify_db`, `search_db`).

Re-running is safe: everything is created only if missing, and the rows are
replaced atomically. In `psql`:

```bash
psql "$PG_URL" -c "SELECT source, count(*) FROM chunks GROUP BY source"
```

Everyone uses the same login, so nothing stops you from connecting to someone
else's database. Stay in yours.

## Checks

```bash
uvx ruff check . && uvx ruff format --check .
uv run --with pytest --with asyncpg --with httpx --with "pydantic-ai-slim[openai]" \
    --with python-dotenv --with tqdm pytest --doctest-modules scripts/
```
