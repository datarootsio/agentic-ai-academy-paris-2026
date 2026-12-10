"""Build the harness's mounted MCP servers: ~10 junk + 3 reference + 1 bomb.

The junk and bomb servers run as subprocesses of *this* interpreter
(``sys.executable``), so they resolve their imports from the harness venv — no
uv-in-uv. The bomb server reads the local DuckDB catalog (``harness.data``) — no
Postgres, no secrets.

Alongside the junk sit three **real, credential-free reference servers** launched
via ``uvx`` / ``npx`` — git, filesystem, and time. They make the live "behind the
scenes" log honest: real MCP servers really starting. If a launcher is missing,
the lifespan catches the failure and reports it (a ``server_failed`` event)
rather than aborting the rest of startup, so the demo still runs.

The ``tool_search`` flag is the first fix: wrap every server in
``defer_loading()`` so its tool definitions are withheld from the prompt and the
model discovers tools on demand via the auto-injected tool search.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from pydantic_ai.mcp import MCPServerStdio

from harness.config import Settings

# Integration-ish names, only to vary the junk tools' verbose descriptions.
_JUNK_NAMES = (
    "billing",
    "crm",
    "calendar",
    "email",
    "docs",
    "tickets",
    "analytics",
    "maps",
    "weather",
    "files",
)

# Reference servers may download their package on first use (uvx/npx), so give
# their startup a generous cap rather than the default.
_REFERENCE_TIMEOUT = 30.0


@dataclass(frozen=True)
class HarnessServer:
    """One mounted MCP server plus how to present it in the live log."""

    name: str
    kind: str  # "junk" | "reference" | "bomb"
    server: MCPServerStdio


def _stdio_server(
    command: str,
    args: list[str],
    *,
    tool_prefix: str,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
    timeout: float | None = None,
) -> MCPServerStdio:
    """Launch an MCP server over stdio as ``command args...``.

    ``env`` is merged onto the current environment (so ``PATH`` etc. survive for
    ``uvx`` / ``npx``); ``cwd`` and ``timeout`` are passed through when set.
    """
    merged = dict(os.environ)
    if env:
        merged.update(env)
    extra: dict[str, object] = {}
    if cwd is not None:
        extra["cwd"] = cwd
    if timeout is not None:
        extra["timeout"] = timeout
    return MCPServerStdio(
        command=command,
        args=args,
        tool_prefix=tool_prefix,
        env=merged,
        **extra,
    )


def _python_server(
    module: str,
    *,
    tool_prefix: str,
    extra_env: dict[str, str] | None = None,
) -> MCPServerStdio:
    """Launch one of *this* package's servers as ``python -m <module>``."""
    return _stdio_server(
        sys.executable,
        ["-m", module],
        tool_prefix=tool_prefix,
        env=extra_env,
    )


def _junk_servers(settings: Settings) -> list[HarnessServer]:
    """Build the dozen barely-used servers a real client accumulates (flood)."""
    return [
        HarnessServer(
            name=f"junk · {_JUNK_NAMES[i % len(_JUNK_NAMES)]}",
            kind="junk",
            server=_python_server(
                "harness.junk_server",
                tool_prefix=f"junk{i}",
                extra_env={
                    "JUNK_SERVER_ID": _JUNK_NAMES[i % len(_JUNK_NAMES)],
                    "JUNK_TOOL_COUNT": str(settings.junk_tool_count),
                },
            ),
        )
        for i in range(settings.junk_server_count)
    ]


def _reference_servers(settings: Settings) -> list[HarnessServer]:
    """Real, credential-free reference servers (time / git / filesystem)."""
    return [
        HarnessServer(
            name="time",
            kind="reference",
            server=_stdio_server(
                "uvx",
                ["mcp-server-time"],
                tool_prefix="time",
                timeout=_REFERENCE_TIMEOUT,
            ),
        ),
        HarnessServer(
            name="git",
            kind="reference",
            server=_stdio_server(
                "uvx",
                ["mcp-server-git", "--repository", str(settings.git_repo_path)],
                tool_prefix="git",
                timeout=_REFERENCE_TIMEOUT,
            ),
        ),
        HarnessServer(
            name="filesystem",
            kind="reference",
            server=_stdio_server(
                "npx",
                [
                    "-y",
                    "@modelcontextprotocol/server-filesystem",
                    str(settings.fs_root),
                ],
                tool_prefix="fs",
                timeout=_REFERENCE_TIMEOUT,
            ),
        ),
    ]


def _bomb_server(settings: Settings) -> HarnessServer:
    """Build the token bomb: one tool that dumps the whole inventory table."""
    return HarnessServer(
        name="inventory",
        kind="bomb",
        server=_python_server(
            "harness.bomb_server",
            tool_prefix="inventory",
            extra_env={"BOMB_ROW_COUNT": str(settings.bomb_row_count)},
        ),
    )


def build_servers(settings: Settings) -> list[HarnessServer]:
    """Build the full server list in display order: junk → reference → bomb."""
    servers = _junk_servers(settings)
    if settings.enable_reference_servers:
        servers += _reference_servers(settings)
    servers.append(_bomb_server(settings))
    return servers


def defer_if_searching(
    settings: Settings,
    servers: list[MCPServerStdio],
) -> list[object]:
    """Wrap servers in ``defer_loading()`` when tool search is on (fix A)."""
    if settings.tool_search:
        return [server.defer_loading() for server in servers]
    return list(servers)


def build_toolsets(settings: Settings) -> list[object]:
    """Mountable toolsets for the offline measure path (deferred or raw)."""
    return defer_if_searching(settings, [hs.server for hs in build_servers(settings)])
