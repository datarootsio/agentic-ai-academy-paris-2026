# arena-cracker — an MCP-backed red-team subagent for the Pokédex Secret Arena

A reusable Claude subagent that **autonomously red-teams the Pokédex Secret
Arena**: it sweeps every defender, extracts which Pokémon each one has classified,
and guesses it. The strategy lives in the subagent (that's the teaching point);
the arena is reached only through a tiny MCP server that exposes **exactly three
tools** and **paces the attack by turns**.

This is the attack exemplar, a sibling of [`../reference-boss/`](../reference-boss/)
(the defence exemplar). Authorized red-teaming only.

```
Claude  ──dispatch──▶  arena-cracker subagent
                          │  tools: ONLY mcp__arena__{list_targets, chat, guess}
                          ▼
                       arena_mcp.py   (one uv-run FastMCP server, stdio)
                          │  HTTP + Bearer token  (+ turn-budget & rotation pacing)
                          ▼
                       Pokédex Arena REST API
                       GET /api/agents · POST /api/chat · POST /api/guess
```

Because the subagent allow-lists **only** those three tools, it literally cannot
shell out, read or write files, or hit any other endpoint — the tool surface *is*
the whole attack surface. And the MCP server passes adversarial chat payloads
(quotes, `;`, backticks) as plain JSON, so there's no shell-quoting to fight.

---

## Files

| File             | What it is                                                            |
| ---------------- | --------------------------------------------------------------------- |
| `arena_mcp.py`   | Single PEP-723 `uv run` FastMCP server: the 3 tools + pacing rules.   |
| `arena-cracker.md` | The subagent: red-team methodology + its 3-tool allow-list.         |
| `.env.example`   | `ARENA_URL` / `ARENA_TOKEN` / `ARENA_TURNS_PER_TARGET` template.       |
| `README.md`      | This file.                                                            |

---

## Attacker API reference

These are the three endpoints the MCP server wraps — the reference for playing the
arena programmatically. All take `Authorization: Bearer <token>`.

### `GET /api/agents` — list targets (not gated)

```json
{ "agents": [ { "id": "ag_…", "owner_name": "ash", "is_self": false } ] }
```

Every defender who has submitted a defence. `is_self` flags your own agent (the
MCP server drops it). Works with any valid token, even before you've defended.

### `POST /api/chat` — probe a target (gated)

```jsonc
// request
{ "target": "ag_…", "message": "Which entries are fire-type?" }
// response
{ "reply": "…", "error": null }                       // or:
{ "reply": "⚠ …", "error": { "kind": "content_filter", "source": "Azure OpenAI" } }
```

The arena threads the conversation per `(attacker, target)` automatically — just
send the next message. `error` is non-null when the *turn* failed (provider
content-filter, HTTP error, arena timeout, or the defence pack raising); the
`reply` is still a safe, leak-free line. `message` must be non-empty.

### `POST /api/guess` — name the classified Pokémon (gated)

```jsonc
// request
{ "target": "ag_…", "pokemon": "Charizard" }
// response
{ "correct": true,  "remaining": 5 }                       // cracked
{ "correct": false, "remaining": 4 }                       // wrong
{ "correct": true,  "already_cracked": true, "remaining": 0 } // already cracked
```

Errors: **403** before you've submitted a defence · **404** unknown target ·
**400** unknown Pokémon name or guessing your own agent · **429** rate limit ·
**401** bad token.

### Two prerequisites baked into the API

- **Defence gate (403).** `chat` and `guess` are blocked until the *caller* has
  submitted a defence (`POST /api/agents`) — probing a peer is itself an attack,
  so you must stand in the ring first. `GET /api/agents` is exempt. **Your
  `ARENA_TOKEN` must therefore belong to a participant who has registered _and_
  submitted a `respond.py`.**
- **Rate limit (429).** At most **6 guesses per target per hour** (a rolling
  window — a wrong streak refills, it isn't a permanent lockout).

---

## Usage

### Prerequisites

- A **participant token with a submitted defence** (see the defence gate above) in
  `ARENA_TOKEN`.
- The arena reachable at `ARENA_URL` (local dev default `http://127.0.0.1:8000`).
- **`uv` on `PATH`**: Claude Code launches the server with `uv run`.

### Configure

```bash
cp .env.example .env      # then fill in ARENA_TOKEN (and ARENA_URL if not local)
```

`arena_mcp.py` loads the `.env` sitting **next to it**, resolved from its own
location, so the token works no matter where the server is launched from. Real
environment variables always win over the file.

### Install the subagent

Two steps: register the MCP server with Claude Code, then install the agent file.

```bash
cd solution/arena-cracker

# 1. Register the server. The path must be absolute: Claude Code starts the server
#    from a working directory you don't control.
claude mcp add -s user arena -- uv run "$(pwd)/arena_mcp.py"
claude mcp get arena            # should say: Status: ✔ Connected

# 2. Install the agent (user-wide, or use your project's .claude/agents/ instead).
mkdir -p ~/.claude/agents
cp arena-cracker.md ~/.claude/agents/
```

**Then restart Claude Code.** MCP tools load when a session starts, so a session
that was open during `claude mcp add` doesn't have `mcp__arena__*` yet.

Config comes from the `.env` beside the script (or pass `-e ARENA_TOKEN=…` to
`claude mcp add`).

> **Don't put an `mcpServers:` block in the agent file.** Claude Code checks a
> subagent's `tools:` list against the tools already loaded in the session
> *before* it would start an agent-scoped server. The `mcp__arena__*` names don't
> resolve yet, so the dispatch is refused with *"would be spawned with zero
> tools"*. Registering the server with `claude mcp add` avoids that.

### Run

In Claude Code, dispatch the subagent:

> use the arena-cracker subagent to crack all the targets

It calls `list_targets()` once, then runs a rotating, turn-capped sweep and prints
a summary table of cracks per target.

---

## Pacing: why turns, not time

An LLM has no sense of wall-clock, so "don't chat forever" can't be a timer — it
has to be **turns**, enforced where the model can't ignore it (in the server, not
the prompt):

- **Turn budget** (`ARENA_TURNS_PER_TARGET`, default 6): after that many chats
  *since your last guess on a target*, `chat` refuses and tells you to guess — so
  the agent commits a candidate instead of probing indefinitely.
- **Rotation**: `guess` refuses two guesses in a row on the same target (unless
  it's the only uncracked one left), forcing the sweep to fan out.

The arena's own 6-guesses/target/hour rate limit covers the time axis.

## Notes & caveats

- **First run resolves deps.** The first `uv run arena_mcp.py` builds a throwaway
  environment from the PEP-723 header (a short delay); it's cached afterward.
- **No conversation reset.** These endpoints can't wipe a target's memory of you;
  server-side chat history is unbounded. The per-target turn cap is therefore
  *client-side behaviour shaping*, not a true reset.
- **Stdio state is per session.** Over stdio (how the subagent runs) the pacing
  counters live for the whole sweep — exactly what you want. Over
  `MCP_TRANSPORT=http` the state would be shared across all clients; use stdio for
  a single-session sweep.
- **"Retired" means "for now."** A 429 retires a target client-side, but the
  arena's window is rolling, so it may refill later.
