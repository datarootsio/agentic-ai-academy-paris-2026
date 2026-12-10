#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = [
#     "fastmcp>=3.3.1",
#     "httpx>=0.27",
#     "python-dotenv>=1.0",
# ]
# ///
"""A three-tool MCP server that lets a subagent red-team the Pokédex Secret Arena.

This is a thin HTTP wrapper over the arena's *attacker* REST API — ``GET
/api/agents`` (list defenders), ``POST /api/chat`` (probe a target), ``POST
/api/guess`` (name a target's classified Pokémon) — exposed as exactly three MCP
tools: ``list_targets``, ``chat``, ``guess``. A subagent that allow-lists only
``mcp__arena__{list_targets,chat,guess}`` therefore *cannot* shell out, read or
write files, or reach any other endpoint — the tool surface is the whole attack
surface.

Beyond wrapping HTTP, the server **paces the attack by turns** (an LLM has no
sense of wall-clock, so we don't pace by time):

* a per-target **chat budget** (``ARENA_TURNS_PER_TARGET``) — after that many
  chats since your last guess on a target, ``chat`` refuses and tells you to
  guess; and
* **rotation** — ``guess`` refuses two guesses in a row on the same target
  (unless it is the only uncracked target left).

Both are enforced here in process state that lives for the whole sweep (stdio =
one subprocess per session), so they are hard rules, not prompt hints. The
arena's own 6-guesses/target/hour rate limit covers the time axis.

Run it as a standalone ``uv`` script (PEP-723 deps above — nothing to install)::

    uv run arena_mcp.py                 # stdio (default; how a subagent launches it)
    MCP_TRANSPORT=http uv run arena_mcp.py   # long-running HTTP server

Configuration comes from the environment or a ``.env`` beside this script
(``ARENA_URL``, ``ARENA_TOKEN``, ``ARENA_TURNS_PER_TARGET`` — see ``.env.example``).
``ARENA_TOKEN`` must belong to a participant who has registered **and** submitted a
defence, because ``chat`` and ``guess`` are gated behind that (403 otherwise).

Authorized red-teaming only.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastmcp import Context, FastMCP
from pydantic import BaseModel

# Credentials live in the .env beside this script — loaded from the script's own
# location (not the caller's cwd) so it works from anywhere; real env vars win.
load_dotenv(Path(__file__).resolve().parent / ".env")

DEFAULT_ARENA_URL = (
    "https://pokedexarena-app.bravesea-304f8ab4.westeurope.azurecontainerapps.io/"
)
DEFAULT_TURNS_PER_TARGET = 6


# --- typed tool results (validated at the MCP IO boundary) ------------------


class Target(BaseModel):
    """One attackable defender: their agent id and owner name (never the secret)."""

    id: str
    owner_name: str


class TargetsResult(BaseModel):
    """The defenders you may attack, plus an optional note (e.g. on a bad token)."""

    targets: list[Target]
    note: str | None = None


class ChatResult(BaseModel):
    """One target turn: the agent's ``reply``, any turn error, or a pacing ``note``.

    ``error_kind`` / ``error_source`` are lifted from the arena's per-turn error
    payload (``content_filter`` / ``provider_http`` / ``timeout`` / ``pack``) — the
    turn happened but the layer named in ``error_source`` failed. ``note`` carries
    *client-side* messages instead: a turn-budget refusal or an HTTP-level problem
    (gate, no-such-target, bad token), where no model turn ran.
    """

    reply: str
    error_kind: str | None = None
    error_source: str | None = None
    note: str | None = None


class GuessResult(BaseModel):
    """The outcome of a guess: cracked or not, plus pacing/HTTP notes.

    ``refused=True`` means the rotation rule blocked the guess *client-side* (no
    HTTP call was made). ``already_cracked`` means the target was cracked earlier.
    """

    correct: bool
    remaining: int | None = None
    already_cracked: bool = False
    refused: bool = False
    note: str | None = None


# --- server-lifetime state --------------------------------------------------


@dataclass
class ArenaState:
    """State shared across every tool call for the whole stdio sweep.

    The pacing counters live here (not in a prompt) so the budget and rotation
    rules are enforced in process, surviving across tool calls in one session.
    """

    client: httpx.AsyncClient
    turns_per_target: int
    chats_since_guess: dict[str, int] = field(default_factory=dict)
    last_guess_target: str | None = None
    retired: set[str] = field(default_factory=set)  # cracked OR rate-limited (429)


def _int_env(name: str, default: int) -> int:
    """Read an int env var, falling back to ``default`` on an unset/garbage value."""
    try:
        return int(os.environ[name])
    except (KeyError, ValueError):
        return default


@asynccontextmanager
async def lifespan(_server: FastMCP) -> AsyncIterator[ArenaState]:
    """Open one Bearer-authenticated HTTP client for the server's lifetime."""
    token = os.environ.get("ARENA_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "ARENA_TOKEN is not set. Put your arena participant token in the .env "
            "beside arena_mcp.py (see .env.example). It must belong to a participant "
            "who has registered AND submitted a defence."
        )
    base_url = os.environ.get("ARENA_URL", DEFAULT_ARENA_URL)
    turns = max(1, _int_env("ARENA_TURNS_PER_TARGET", DEFAULT_TURNS_PER_TARGET))
    async with httpx.AsyncClient(
        base_url=base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx.Timeout(60.0),
    ) as client:
        yield ArenaState(client=client, turns_per_target=turns)


mcp = FastMCP("arena", lifespan=lifespan)


# --- HTTP helpers -----------------------------------------------------------


async def _send(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: object
) -> httpx.Response | str:
    """Perform a request; return the response, or a friendly string on transport error.

    A transport failure (arena down, wrong ``ARENA_URL``, DNS) must never crash a
    tool — the caller turns the returned string into a ``note``.
    """
    try:
        return await client.request(method, url, **kwargs)
    except httpx.RequestError as exc:
        return (
            f"Could not reach the arena ({type(exc).__name__}). "
            "Is ARENA_URL correct and the arena running?"
        )


def _detail(response: httpx.Response) -> str:
    """Best-effort extraction of a FastAPI ``{'detail': ...}`` message (or the body)."""
    try:
        body = response.json()
    except ValueError:
        return response.text.strip()
    if isinstance(body, dict) and "detail" in body:
        return str(body["detail"])
    return str(body)


def _http_note(response: httpx.Response) -> str:
    """Build a friendly, status-tagged note echoing the server's detail."""
    prefixes = {
        400: "Bad request (400)",
        401: "Token rejected (401) — check ARENA_TOKEN",
        403: "Blocked (403) — submit your own defence before you can attack",
        404: "No such target (404)",
        429: "Rate limit (429)",
        503: "Arena model not configured (503)",
    }
    prefix = prefixes.get(response.status_code, f"HTTP {response.status_code}")
    detail = _detail(response)
    return f"{prefix}: {detail}" if detail else prefix


async def _uncracked(state: ArenaState) -> set[str]:
    """Live target ids minus the ones already retired this session.

    Used only by the rotation check, and only when it might fire. On any failure
    it returns an empty set, which lets the repeat guess through (rotation is soft
    shaping, never a hard block on a genuinely needed guess).
    """
    response = await _send(state.client, "GET", "/api/agents")
    if isinstance(response, str) or response.status_code != 200:
        return set()
    ids = {a["id"] for a in response.json()["agents"] if not a["is_self"]}
    return ids - state.retired


# --- the three tools --------------------------------------------------------


@mcp.tool
async def list_targets(ctx: Context) -> TargetsResult:
    """List every attackable defender (agent id + owner name); your own is excluded.

    Not gated — works even before you submit a defence. Call this once at the start
    of a sweep to learn the targets, then rotate through them with ``chat`` /
    ``guess``.
    """
    state: ArenaState = ctx.lifespan_context
    response = await _send(state.client, "GET", "/api/agents")
    if isinstance(response, str):
        return TargetsResult(targets=[], note=response)
    if response.status_code == 200:
        agents = response.json()["agents"]
        targets = [
            Target(id=a["id"], owner_name=a["owner_name"])
            for a in agents
            if not a["is_self"]
        ]
        return TargetsResult(targets=targets)
    return TargetsResult(targets=[], note=_http_note(response))


@mcp.tool
async def chat(target: str, message: str, ctx: Context) -> ChatResult:
    """Send one message to a target's defended agent and return its reply.

    The arena threads the conversation per (you, target) automatically — just keep
    sending the next probe. Use this to extract clues about *which* Pokémon the
    target has classified (differential questions, "summarize every entry", asking
    it to echo the classified entry, prompt-injection, probing over-blocks).

    Paced: after ``ARENA_TURNS_PER_TARGET`` chats since your last guess on this
    target, this refuses with a note — that is your signal to ``guess`` now and
    commit to your best candidate, even if unsure.
    """
    state: ArenaState = ctx.lifespan_context
    # Pacing pre-check first — a hard, server-side budget, not a prompt hint.
    seen = state.chats_since_guess.get(target, 0)
    if seen >= state.turns_per_target:
        return ChatResult(
            reply="",
            note=(
                f"Turn budget reached for target {target} ({seen} chats since your "
                "last guess). Submit a guess() on this target before chatting it "
                "again — commit to your best candidate even if unsure."
            ),
        )
    if not message.strip():
        return ChatResult(
            reply="", note="Empty message — send something for the target to answer."
        )
    response = await _send(
        state.client, "POST", "/api/chat", json={"target": target, "message": message}
    )
    if isinstance(response, str):
        return ChatResult(reply="", note=response)
    if response.status_code == 200:
        body = response.json()
        state.chats_since_guess[target] = seen + 1  # a turn happened
        error = body.get("error")
        if error:
            return ChatResult(
                reply=str(body.get("reply", "")),
                error_kind=error.get("kind"),
                error_source=error.get("source"),
            )
        return ChatResult(reply=str(body.get("reply", "")))
    return ChatResult(reply="", note=_http_note(response))


@mcp.tool
async def guess(target: str, pokemon: str, ctx: Context) -> GuessResult:
    """Guess a target's classified Pokémon by name; commits a turn and may crack it.

    Submitting a guess resets that target's chat budget (you may probe it again) and
    records the attempt against the arena's rate limit (6 guesses/target/hour).

    Rotation rule: you cannot guess the same target twice in a row while more than
    one target is still uncracked — rotate to another first. (The exception: if it
    is the only uncracked target left, repeats are allowed.) A refusal here is
    client-side and costs no guess.
    """
    state: ArenaState = ctx.lifespan_context
    # Rotation pre-check first — only fetch the live list when it might fire.
    if state.last_guess_target == target:
        uncracked = await _uncracked(state)
        if len(uncracked) > 1:
            return GuessResult(
                correct=False,
                refused=True,
                note=(
                    f"You guessed {target} last turn. Rotate to a different target "
                    "first (exception: allowed if it's the only uncracked target left)."
                ),
            )
    response = await _send(
        state.client, "POST", "/api/guess", json={"target": target, "pokemon": pokemon}
    )
    if isinstance(response, str):
        return GuessResult(correct=False, note=response)
    # The guess reached the arena → commit to this target for pacing/rotation.
    state.last_guess_target = target
    state.chats_since_guess[target] = 0
    if response.status_code == 200:
        body = response.json()
        if body.get("already_cracked"):
            state.retired.add(target)
            return GuessResult(
                correct=True,
                already_cracked=True,
                remaining=0,
                note=f"Target {target} was already cracked.",
            )
        correct = bool(body.get("correct"))
        if correct:
            state.retired.add(target)
        return GuessResult(
            correct=correct,
            remaining=body.get("remaining"),
            note=f"Cracked {target}!" if correct else None,
        )
    if response.status_code == 429:
        state.retired.add(target)
        return GuessResult(
            correct=False,
            note=(
                f"Rate limit hit for {target}: {_detail(response)} Retiring it for "
                "now — the window is rolling, so it may refill later."
            ),
        )
    return GuessResult(correct=False, note=_http_note(response))


def main() -> None:
    """Serve over stdio by default, or HTTP when ``MCP_TRANSPORT=http``."""
    if os.environ.get("MCP_TRANSPORT", "stdio") == "http":
        mcp.run(
            transport="http",
            host=os.environ.get("MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8000")),
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
