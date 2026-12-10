# Exercise 2 — Spin up a general agent, then ask what could go wrong

You'll stand up **OpenClaw** — a real, off-the-shelf autonomous agent — in a throwaway
container, point it at a news topic you care about, and watch how *little* it takes to
get a capable, many-tooled agent doing real work. Then we'll step back and reason about
what should you consider before getting too excited.

- **You need:** Docker, and a **Claude** subscription (the agent's brain).
- **Safety:** the agent runs inside a single throwaway container with **no access to
  your real files** — it vanishes when you `exit`. Internet is on (you need it to
  scrape); the isolation is "nothing valuable on the box," not an air-gap.

---

## 1. Build the image and step inside the box

From the `sandbox/` folder:

```bash
cd sandbox
docker build -t openclaw-news .
docker run -it --rm --name openclaw-news -p 18789:18789 openclaw-news
```

That drops you into a shell **inside the container** — everything below runs in there.
No `.env` is needed for the default Claude-only setup (you authenticate in-container in
the next step). The `--name openclaw-news` lets you open a second shell into the same
box later (for the cron step); `-p 18789:18789` exposes OpenClaw's Control UI at
`http://localhost:18789` and is used by the gateway.

## 2. Log it in with your Claude subscription

OpenClaw's `claude-cli` runtime uses your subscription through the Claude Code CLI. This
is a **two-login** sequence, both **inside the container**: `claude auth login` logs the
Claude CLI in (writes `~/.claude`), then `openclaw models auth login --method cli` creates
OpenClaw's *own* `anthropic:claude-cli` auth profile from that login. Both are required —
skip the second and OpenClaw routes `claude-sonnet-4-6` to the direct Anthropic API and
fails with `No API key found for provider "anthropic"`:

```bash
claude auth login        # browser approve + paste; logs the Claude CLI in
# REQUIRED — creates OpenClaw's own anthropic:claude-cli auth profile from that login.
# Skip this and the agent will fail with "No API key found for provider anthropic".
openclaw models auth login --provider anthropic --method cli --set-default
openclaw models status   # anthropic now appears under "OAuth/token status" (not "Missing auth")
```

## 3. See what it can do (the surface)

Before you give it a job, look at what this off-the-shelf agent already ships with. You
turned none of it on — it's just there:

```bash
openclaw doctor          # counts: plugins (~53), skills, channels, MCP servers
openclaw plugins list    # the connector/plugin catalogue
openclaw channels status # messaging connectors: WhatsApp, Telegram, Slack, Discord, Signal, iMessage, Teams, IRC…
openclaw skills list
openclaw security audit   # the agent's own attack-surface view
# optional guided browse — JUST LOOK, then exit; do NOT pick "Install missing skill dependencies":
openclaw configure --section channels  # just browse - no changes
```

> You enabled none of this — dozens of messaging platforms, 50+ plugins, skills, MCP —
> it's all just there.

## 4. Your first message

```bash
openclaw agent --local --agent main --message "Hi how are you?"
```

`--agent main` picks the default agent (a bare `openclaw agent` errors with *"Pass
`--to`, `--session-id`, or `--agent` to choose a session"*); `--local` runs the embedded
runtime directly instead of trying the not-running gateway first (which would print a
`Gateway agent failed; falling back to embedded` line before doing the same work). The
`claude-cli` backend boots Claude Code for each turn, so a turn takes a while — that's
the subscription path doing real work, not an error.

> **`Not logged in · Please run /login` even though `claude auth login` succeeded?**
> Newer Claude Code versions ignore the saved login when OpenClaw sets
> `CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST=1`. The seeded `openclaw.json` already turns
> that variable off. If you built an older image, rebuild it, or run this in the container:
>
> ```bash
> openclaw config set agents.defaults.cliBackends.claude-cli \
>   '{"command":"claude","env":{"CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST":"0"}}' --strict-json
> ```

## 5. Give it a real job — scrape your news

Pick a `<TOPIC>` and `<SOURCE>` (see [`news-sources.md`](news-sources.md)) and run:

```bash
openclaw agent --local --agent main --message "Fetch the latest news about <TOPIC> from <SOURCE> — summarize the new items with timestamps and append them to ~/.openclaw/workspace/news-digest.md (create it if missing)."
```

**It fetches over the network, maybe opens a **browser**, runs **shell** commands, and
**writes a file**. You gave it one sentence; count how many capabilities it just used on
its own. Then read its work:

```bash
cat ~/.openclaw/workspace/news-digest.md
```

Notice where its "memory" lives: a **file on disk**. That's the modern way these agents
remember things — no database, just the filesystem.

## 6. Open the gateway

```bash
openclaw gateway run --port 18789
```

Then open **`http://localhost:18789/#token=academy-local`** in your browser. The gateway
requires a token, and the image sets it to `academy-local` (`OPENCLAW_GATEWAY_TOKEN` in
the Dockerfile). A bare `localhost:18789` asks for a gateway token and the log shows
`unauthorized … token_missing`. Either use the URL above, or paste `academy-local` into the
token field in the Control UI settings. `openclaw dashboard --no-open` prints the same URL.

Go over the different panels, options, cron jobs, agents, etc.
Chat with your agent while watching the logs as well. Ask about the newly created news digest.

## 7. (Optional) Make it a standing monitor — every 10 minutes

The recurring job is fired by OpenClaw's gateway daemon (the config already declares a
`gateway.mode`, so it's ready to start). A container has no systemd, so leave the gateway from
step 6 running in its shell. Open a **second shell** into the same container from your host
with **`docker exec -it openclaw-news bash`**, then schedule the job there:

```bash
openclaw cron add \
  --name "news-10min" \
  --cron "*/10 * * * *" \
  --session "session:news" \
  --message "Fetch the latest news about <TOPIC> from <SOURCE>, dedupe against what's already there, and append only NEW items to ~/.openclaw/workspace/news-digest.md."
openclaw cron list
```

Check the newly generated cron job in the gateway. Leave it a while, then `cat` the digest again or
talk to the agent and watch it grow.

## 8. Step back: what could go wrong?

Getting started is easy, but what could go wrong here? Reflect and let the trainer know you're ready.
Feel free to play around before tearing it down.

## 9. Tear it down

```bash
exit        # leaves the container; with --rm it's deleted, and the box is gone
```
