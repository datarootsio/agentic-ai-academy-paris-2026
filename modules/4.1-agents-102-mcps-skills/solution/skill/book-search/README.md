# Book-search skill

An **Agent Skill** that lets a Claude session search the beer books by
running a small script. Unlike the MCP server (a process the client *connects
to*), a skill is just **files you share** — a `SKILL.md` plus a script — and
Claude decides when to use it from the description.

```
Claude Code ──reads──▶ SKILL.md ──runs (Bash)──▶ scripts/search.py ──(SQL)──▶ Postgres (chunks)
 (the brain)          (when/how)                  (uv inline deps,           (full-text + pgvector)
                                                   holds PG + Azure creds)
```

The script runs the retrieval itself — the same keyword / semantic / hybrid search
from module 2.1 over a Postgres `chunks` table. The default `hybrid` and
`semantic` modes embed the query (Azure OpenAI); `keyword` needs only Postgres.

## What's here

- `SKILL.md` — the skill: a `name` / `description` (when Claude reaches for it)
  plus usage instructions.
- `scripts/search.py` — a standalone `uv` script that runs the retrieval and
  prints chunks. It holds the DB connection (`PG_URL`) and, for semantic/hybrid,
  the Azure OpenAI credentials.

## Install (Claude Code)

Skills live under `.claude/skills/<name>/`. Copy this folder in:

```bash
mkdir -p .claude/skills
cp -r book-search .claude/skills/
chmod +x .claude/skills/book-search/scripts/search.py
# point the script at Postgres (and Azure OpenAI, for semantic/hybrid) by
# dropping the credentials in a .env file next to SKILL.md. PG_URL is your 2.1 one:
# ending in /rag_<your-name>, or /rag_trainer if your own library isn't usable.
cat > .claude/skills/book-search/.env <<'EOF'
PG_URL=postgresql://<username>:<password>@agentic-ai-academy.postgres.database.azure.com:5432/rag_<your-name>?sslmode=require
AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com/openai/v1/
AZURE_OPENAI_API_KEY=...
EOF
```

The script loads that `.env` automatically — it resolves the path from the
script's own location, so it works from any working directory and Claude doesn't
need the secrets exported in its environment.

Start (or restart) Claude Code, then ask a question the books could answer.
Claude matches the skill's `description`, reads `SKILL.md`, and runs
`scripts/search.py` via Bash.

> To share with a teammate, you hand them this folder **and** the credentials:
> `PG_URL` always, plus the Azure OpenAI creds if they'll use the default hybrid
> (or semantic) mode. The script connects to the database and embeds queries
> itself, so the recipient must be trusted with those secrets. (Want to share only
> the DB? Have them run `--mode keyword`.) There is no server to host, but they
> need somewhere to *run* the script.

## Run the script directly

It works on its own, no Claude needed — handy to prove the connection first:

```bash
uv run scripts/search.py "lagering temperatures" --limit 3
# keyword-only (no Azure needed; the .env may still carry it):
uv run scripts/search.py "mash pH" --mode keyword
```

## Caveat: skills need code execution

The skill's value here is the script, and **running a script needs a
code-execution environment** — Bash. Claude Code has that. Claude Desktop does
**not** run arbitrary scripts, so this skill is Claude-Code-first. If you want the
same search in Claude Desktop, use the **MCP server** in `../../mcp-server/`
instead: Desktop speaks MCP, not Bash.

That is the asymmetry worth noticing — the *same* search capability, two exposure
mechanisms, with different host requirements.

## Further reading

[Lessons from building Claude Code: How we use skills](https://claude.com/blog/lessons-from-building-claude-code-how-we-use-skills)
