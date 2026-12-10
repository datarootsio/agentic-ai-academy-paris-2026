# Exercise 2 — OpenClaw news-agent sandbox image.
#
# Off-the-shelf OpenClaw + Claude Code CLI (for the Claude-subscription
# "claude-cli" backend) + a baked Playwright Chromium (so the browser tool can
# scrape news). Built to run as a single throwaway container you work inside:
#
#   docker build -t openclaw-news .
#   docker run -it --rm --name openclaw-news -p 18789:18789 openclaw-news
#
# No host bind-mounts — the blast radius is the container, and it vanishes on exit.
# Auth happens INSIDE the box (`claude auth login` + `openclaw models auth login`), so no
# .env is needed by default.
#
# Pin the version deliberately; bump OPENCLAW_VERSION when you mean to.
ARG OPENCLAW_VERSION=2026.4.9
FROM ghcr.io/openclaw/openclaw:${OPENCLAW_VERSION}

# Pin Claude Code too: OpenClaw shells out to it, and a new CLI release changed how it
# treats OpenClaw's spawn env (see openclaw.json `cliBackends`). Verified with 2.1.333.
ARG CLAUDE_CODE_VERSION=2.1.333

# Installs need root; the base image runs as the unprivileged `node` user.
USER root

# Claude Code CLI. OpenClaw's `claude-cli` agent runtime shells out to `claude -p`.
# Auth is a TWO-login sequence INSIDE the container: `claude auth login` logs the Claude
# CLI in (writes ~/.claude), then `openclaw models auth login --method cli` creates
# OpenClaw's own anthropic:claude-cli auth profile from it — that profile (not any config
# key; there is no valid one on 2026.4.9) is what selects the claude-cli runtime.
# (Container installs do not read a host ~/.claude, and `--method cli` does not read
# CLAUDE_CODE_OAUTH_TOKEN — see README.)
RUN npm install -g @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}

# Bake the Playwright-managed Chromium + its OS deps so the browser tool works
# without a per-run download. OpenClaw auto-detects this Chromium on Linux.
# (Phase-0 check: the playwright-core path can shift between base-image versions.)
RUN node /app/node_modules/playwright-core/cli.js install-deps chromium \
 && node /app/node_modules/playwright-core/cli.js install chromium

# Seeded, NON-SECRET config: Claude (claude-cli) primary + the deliberately-permissive
# default tool posture. The optional MiniMax backup is opt-in (see README); nothing
# sensitive is committed or baked.
COPY openclaw.json /home/node/.openclaw/openclaw.json
RUN chown -R node:node /home/node/.openclaw

# Startup optimization for repeated runs in a container (recommended by `openclaw
# doctor`): a persistent JS compile cache, and no self-respawn under a container.
ENV NODE_COMPILE_CACHE=/var/tmp/openclaw-compile-cache \
    OPENCLAW_NO_RESPAWN=1
RUN mkdir -p /var/tmp/openclaw-compile-cache \
 && chown node:node /var/tmp/openclaw-compile-cache

# Operational defaults so the gateway behaves inside a single local container
# (only relevant when you start `openclaw gateway` for the 10-minute cron).
ENV OPENCLAW_GATEWAY_TOKEN=academy-local \
    OPENCLAW_DISABLE_BONJOUR=1

USER node

# Drop into a shell by default so you can drive `openclaw` interactively. The base
# image's entrypoint is reset so `docker run -it ... openclaw-news` lands in bash.
ENTRYPOINT []
CMD ["bash"]
