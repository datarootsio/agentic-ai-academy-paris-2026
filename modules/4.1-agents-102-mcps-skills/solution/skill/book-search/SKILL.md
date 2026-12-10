---
name: book-search
description: Search the beer books with hybrid (keyword + semantic) retrieval over a Postgres `chunks` table. Use when the user asks something the beer books could answer, or wants to find or look up a passage — by topic, keyword, or natural-language question.
---

# Book search

Find passages in the beer books. Behind this skill is the same retrieval you
built in module 2.1 — keyword (Postgres full-text), semantic (pgvector), or
**hybrid** (Reciprocal Rank Fusion of both, the default) — over a Postgres
`chunks(id, source, content, embedding)` table, exposed as a small script you run.
It connects to the database directly; there is no separate API to start.

## When to use

Reach for this whenever a question could be answered from the indexed books,
or the user wants to find or compare passages. Search **before** answering from
memory — don't guess at what the books say; retrieve and cite.

## How to run it

Run the bundled script via `uv`. The script **loads the `.env` sitting next to
it automatically** — resolved from the script's own location, not your shell's
working directory — so it works from anywhere with no `--env-file` flag. It
connects straight to Postgres, so it needs `PG_URL` (the module 2.1 connection
string, ending in the database that holds the `chunks` table). The default `hybrid` (and
`semantic`) modes also embed the query, so they need Azure OpenAI credentials
(`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`); `keyword` mode needs only
`PG_URL`.

```bash
uv run scripts/search.py "what affects lager fermentation temperature?"
```

Keyword-only (no Azure needed, though the `.env` may still carry it):

```bash
uv run scripts/search.py "mash pH" --mode keyword
```

The paths above are relative to this skill's base directory (shown at the top of
this skill). If your shell is elsewhere, use the absolute path to the script —
the `.env` is still found automatically, since it's resolved from the script's
own location:

```bash
uv run /path/to/book-search/scripts/search.py "mash pH" --mode keyword
```

Options the script takes (after the script path):

- `--mode {keyword,semantic,hybrid}` — retrieval strategy (default `hybrid`).
- `--limit N` — how many to return (default 5).
- `--json` — raw JSON instead of formatted lines (use when you need exact fields).

If the credentials are already exported in your environment, they take
precedence and the `.env` is simply skipped for them; the script runs the same.

The script is self-contained: `uv` reads its inline dependencies and runs it, so
there is nothing to install first.

## Reading the results

Each line is one chunk: `- [source] (score X.XXX) <full content> (id)`. The
content is printed in full (whitespace collapsed to keep one chunk per line), so
there is nothing to truncate or look up separately. Cite real results — quote or
paraphrase the returned `content` and attribute it to its `source`; never invent a
passage the search didn't return. If nothing matches, say so and offer to rephrase
rather than fabricating an answer.

## Tips

- **Hybrid is the default** and usually best: it blends keyword overlap with
  semantic similarity, so it catches both exact terms and paraphrases.
- Use `--mode keyword` when you want exact-term matching only (and no Azure
  dependency); use `--mode semantic` for pure meaning-based recall.
- If the first results miss, rephrase the question or raise `--limit` to widen the
  net, then read the returned chunks to find the relevant one.
