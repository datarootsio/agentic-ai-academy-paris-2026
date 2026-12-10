# Scenarios & checks

Lightweight prompt suites and the token-budget check for this module.

## Part 1 — does the door work?

Setup: the door connects **straight to Postgres** (`PG_URL`, the same one as in
2.1, ending in `/rag_<your-name>` or `/rag_trainer`) and runs the retrieval
itself — there is no separate search API to start. The default `hybrid` (and
`semantic`) modes also embed the query via Azure OpenAI; `keyword` mode needs only
`PG_URL`.

Ask these in your Claude session (with the MCP server or skill installed) and
confirm Claude calls your search and answers with **real** passages from the corpus
(cited to their `source`, not invented):

| Prompt | What "good" looks like |
|--------|------------------------|
| `what does the corpus say about how ale was taxed?` | Calls search; returns passages on ale/beer taxation, cited to their `source` |
| `why was beer important in everyday English life?` | Hybrid retrieval surfaces relevant passages; Claude paraphrases and attributes them |
| `where do hops come into the history of brewing?` | Returns passages mentioning hops; no invented history |
| `summarize what the books say about the origins of ale` | Pulls from both books; cites a `source` per claim |
| `does it mention excise duties?` (after a result) | Reasons over the returned `content`, doesn't guess |

Try the same question with `--mode keyword` (skill) or `mode="keyword"` (tool):
keyword needs only `PG_URL`, so it works with **no Azure** — handy to prove the DB
path alone. Failure signals: Claude answers *without* calling the search, invents a
passage, or cites a `source`/`id` that isn't in the results.

## Part 2 — the token-budget check (no Azure needed)

The deterministic check behind the flooded-context demo:

```bash
cd ../solution/harness/backend
uv run python -m harness.measure     # startup tool-def tokens: broken vs tool search
curl -s localhost:8000/api/budget    # startup flood + a full-dump's cost vs the budget
```

Expected with defaults (10 junk servers × 6 tools + beer + bomb):

| Check | Broken | Fixed |
|-------|--------|-------|
| Startup tool-def tokens | ~10,800 (62 tools) | ~174 (1 `search_tools`) |
| One `dump_inventory_table` result | ~113,000 tk (overflows a 16K budget) | only the computed answer returns (code mode) |

Trigger the bomb in chat with: `summarize the inventory by aisle`.
