"""Measure the startup tool-definition flood — broken vs. tool search.

This is the offline-verifiable heart of fix A: it needs **no Azure**. A
``TestModel`` (which calls no LLM) is handed the real, mounted MCP servers; it
records the exact list of tool definitions that *would* be serialized into the
prompt. We count their tokens with and without ``defer_loading()`` and print the
delta — the same shape as Anthropic's 55K → ~8.7K tool-search figure.

    uv run python -m harness.measure
"""

from __future__ import annotations

import asyncio

from pydantic_ai.models.test import TestModel

from harness.agent import build_agent
from harness.budget import ToolDefStats, summarize_tool_defs
from harness.config import Settings, get_settings


async def measure_tool_defs(settings: Settings) -> ToolDefStats:
    """Connect the mounted servers and total the tool-definition tokens."""
    # call_tools=[] → record the offered tool defs without invoking anything.
    test_model = TestModel(call_tools=[])
    agent = build_agent(settings, model=test_model)
    async with agent:
        await agent.run("List the tools you can use.")
    request = test_model.last_model_request_parameters
    tool_defs = list(request.function_tools) if request else []
    return summarize_tool_defs(tool_defs)


async def main() -> None:
    """Print the broken baseline next to the tool-search fix."""
    base = get_settings()
    broken = base.model_copy(update={"tool_search": False, "code_mode": False})
    fixed = base.model_copy(update={"tool_search": True, "code_mode": False})

    before = await measure_tool_defs(broken)
    after = await measure_tool_defs(fixed)

    print("Startup tool definitions (what the prompt pays before any message):")
    print(
        f"  broken (all mounted):   {before.tool_count:>3} tools, {before.tokens:>6} tk"
    )
    print(
        f"  tool search (deferred): {after.tool_count:>3} tools, {after.tokens:>6} tk"
    )
    if before.tokens:
        cut = 100 * (before.tokens - after.tokens) / before.tokens
        print(f"  → {cut:.0f}% fewer startup tokens")


if __name__ == "__main__":
    asyncio.run(main())
