"""FastAPI surface for the harness: a live SSE trace, a chat turn, and the budget.

The app starts **one** agent at boot and keeps its MCP servers running for the
whole process (no per-request re-spawning). Every turn narrates itself over
Server-Sent Events (``/api/events``): servers coming up, each tool call and its
arguments, each tool result's size, overflows, and the running budget.

The budget bar is **model-sourced**: ``used`` is the model's own reported
``input_tokens`` (peak across the turn's requests), and on an overflow the
``used`` / ``limit`` are parsed from the context-length 400 body when it states
them (the Responses API's does not, so the bar then pins just past
``HARNESS_CONTEXT_WINDOW``). The tiktoken estimate survives only on the offline
(no-Azure) ``/api/budget`` path.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    FunctionToolResultEvent,
    ModelMessage,
)
from pydantic_ai.models import Model
from sse_starlette.sse import EventSourceResponse

from harness.agent import build_agent, build_azure_model
from harness.bomb_server import inventory_table_json
from harness.budget import LiveBudget, count_tokens, parse_overflow
from harness.config import get_settings
from harness.events import EventBroker, truncate_args
from harness.measure import measure_tool_defs
from harness.servers import build_servers

logger = logging.getLogger("harness")
settings = get_settings()

# The function-tool name pydantic-ai uses for the local tool-search fallback
# (models without native tool search, e.g. gpt-4o-mini on the Azure Responses API,
# take this path). Tagged as "tool discovery" in the log.
_SEARCH_TOOL = "search_tools"


@dataclass
class HarnessState:
    """Process-wide harness state, hung off ``app.state`` (no module globals)."""

    broker: EventBroker
    limit_tokens: int
    agent: Agent | None = None
    model: Model | None = None
    message_history: list[ModelMessage] = field(default_factory=list)
    run_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    offline_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    turn_counter: int = 0
    last_used_tokens: int | None = None
    offline_stats: tuple[int, int] | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN201 - FastAPI lifespan generator
    """Build the broker and, if Azure is set, start the agent's servers once.

    Each MCP server is entered individually so its readiness (or failure) is a
    distinct event and one bad launcher (missing ``uvx`` / ``npx``) cannot abort
    the rest of startup. The ``AsyncExitStack`` keeps every started server's
    refcount at ≥ 1, so per-turn ``agent.iter`` reuses them instead of respawning.
    """
    broker = EventBroker()
    harness = HarnessState(broker=broker, limit_tokens=settings.context_window_tokens)
    app.state.harness = harness

    async with AsyncExitStack() as stack:
        if settings.azure_is_configured:
            harness.model = build_azure_model(settings)
            started: list[object] = []
            for planned in build_servers(settings):
                toolset = (
                    planned.server.defer_loading()
                    if settings.tool_search
                    else planned.server
                )
                try:
                    await stack.enter_async_context(toolset)
                except Exception as exc:  # noqa: BLE001 - report, don't abort startup
                    broker.publish(
                        "server_failed",
                        name=planned.name,
                        category=planned.kind,
                        error=str(exc)[:300],
                    )
                    logger.warning(
                        "MCP server %s failed to start: %s", planned.name, exc
                    )
                    continue
                broker.publish("server_ready", name=planned.name, category=planned.kind)
                logger.info("MCP server ready: %s (%s)", planned.name, planned.kind)
                started.append(toolset)
            harness.agent = build_agent(settings, harness.model, toolsets=started)
        else:
            logger.warning(
                "Azure OpenAI not configured: /api/chat is disabled; "
                "/api/budget and /api/events still work.",
            )
        yield


app = FastAPI(
    title="Flooded-context harness",
    version="0.2.0",
    summary="Over-mount MCP servers, watch the context flood, then fix it.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    """A single user message for the harness agent."""

    message: str


class ChatReply(BaseModel):
    """The agent's reply plus the model-sourced budget snapshot for the turn."""

    reply: str
    budget: dict[str, object]


def _flags() -> dict[str, object]:
    """Return the two fix flags, echoed alongside every budget payload."""
    return {"tool_search": settings.tool_search, "code_mode": settings.code_mode}


def _bomb_tokens() -> int:
    """Token cost of one full inventory dump — the representative mid-turn bomb."""
    return count_tokens(inventory_table_json(settings.bomb_row_count))


async def _offline_startup_stats(harness: HarnessState) -> tuple[int, int]:
    """Measure (and cache) the startup tool flood with no Azure and no network.

    Reference servers are disabled for this measurement so it stays offline and
    fast — it exists only to give the no-Azure panel a number to show.
    """
    async with harness.offline_lock:
        if harness.offline_stats is None:
            offline = settings.model_copy(update={"enable_reference_servers": False})
            stats = await measure_tool_defs(offline)
            harness.offline_stats = (stats.tokens, stats.tool_count)
    return harness.offline_stats


def _publish_tool_call(
    broker: EventBroker, event: FunctionToolCallEvent, turn_id: int
) -> None:
    """Narrate one tool call: its name and (truncated) arguments."""
    part = event.part
    try:
        args: object = part.args_as_dict()
    except Exception:  # noqa: BLE001 - non-JSON args → show them raw
        args = part.args
    data: dict[str, object] = {
        "tool_name": part.tool_name,
        "args": truncate_args(args),
        "turn_id": turn_id,
    }
    if part.tool_name == _SEARCH_TOOL:
        data["meta"] = "tool discovery"
    broker.publish("tool_call", **data)
    logger.info("tool_call %s args=%s", part.tool_name, args)


def _publish_tool_result(
    broker: EventBroker,
    event: FunctionToolResultEvent,
    turn_id: int,
) -> None:
    """Narrate one tool result: which tool, and how many characters it returned."""
    content = event.part.content
    size_chars = len(content) if isinstance(content, str) else len(str(content))
    broker.publish(
        "tool_result",
        tool_name=event.part.tool_name,
        size_chars=size_chars,
        turn_id=turn_id,
    )
    logger.info("tool_result %s size_chars=%s", event.part.tool_name, size_chars)


@app.get("/health")
def read_health() -> dict[str, object]:
    """Report readiness and whether Azure is configured."""
    return {
        "status": "ok",
        "azure_configured": settings.azure_is_configured,
        **_flags(),
    }


@app.get("/api/events")
async def stream_events(request: Request) -> EventSourceResponse:
    """Live "behind the scenes" stream: boot replay, then turn events."""
    harness: HarnessState = request.app.state.harness
    return EventSourceResponse(harness.broker.subscribe(), ping=15)


@app.get("/api/budget")
async def read_budget(request: Request) -> dict[str, object]:
    """Model-sourced budget when a turn has run; offline tiktoken estimate else."""
    harness: HarnessState = request.app.state.harness

    if harness.last_used_tokens is not None:
        live = LiveBudget.from_usage(harness.last_used_tokens, harness.limit_tokens)
        return {**live.as_dict(), **_flags(), "source": "model"}

    if settings.azure_is_configured:
        # Live, but no turn yet — start the bar empty; it fills as history grows.
        empty = LiveBudget(
            limit_tokens=settings.context_window_tokens,
            used_tokens=0,
            overflowed=False,
        )
        return {**empty.as_dict(), **_flags(), "source": "model"}

    # No Azure: price the startup flood + a full dump with tiktoken (offline).
    tokens, count = await _offline_startup_stats(harness)
    spent = tokens + _bomb_tokens()
    offline = LiveBudget(
        limit_tokens=settings.context_window_tokens,
        used_tokens=spent,
        overflowed=spent > settings.context_window_tokens,
    )
    return {
        **offline.as_dict(),
        **_flags(),
        "source": "offline",
        "startup_tool_tokens": tokens,
        "startup_tool_count": count,
    }


@app.post("/api/chat", response_model=ChatReply)
async def create_chat_reply(payload: ChatRequest, request: Request) -> ChatReply:
    """Run one turn, streaming live events and reporting the model's own budget."""
    harness: HarnessState = request.app.state.harness
    if harness.agent is None:
        raise HTTPException(
            status_code=503,
            detail="Azure OpenAI is not configured; /api/budget works without it.",
        )
    broker = harness.broker

    async with harness.run_lock:
        harness.turn_counter += 1
        turn_id = harness.turn_counter
        broker.publish("turn_start", turn_id=turn_id, message=payload.message[:500])

        peak_input = 0
        try:
            async with harness.agent.iter(
                payload.message,
                message_history=harness.message_history,
            ) as run:
                async for node in run:
                    if not Agent.is_call_tools_node(node):
                        continue
                    # The model's own per-request input-token count (no tiktoken).
                    usage = getattr(node.model_response, "usage", None)
                    if usage is not None and usage.input_tokens:
                        peak_input = max(peak_input, usage.input_tokens)
                    async with node.stream(run.ctx) as stream:
                        async for event in stream:
                            if isinstance(event, FunctionToolCallEvent):
                                _publish_tool_call(broker, event, turn_id)
                            elif isinstance(event, FunctionToolResultEvent):
                                _publish_tool_result(broker, event, turn_id)
        except ModelHTTPError as exc:
            if exc.status_code != 400:
                raise
            # A real context-length overflow: the model's own numbers, from the
            # 400 body when it states them. Do NOT persist the poisoned turn into
            # the history.
            report = parse_overflow(exc.body)
            budget = LiveBudget.from_overflow(
                report,
                fallback_limit=settings.context_window_tokens,
            )
            harness.last_used_tokens = budget.used_tokens
            harness.limit_tokens = budget.limit_tokens
            broker.publish(
                "overflowed", used=budget.used_tokens, limit=budget.limit_tokens
            )
            broker.publish("budget", **budget.as_dict())
            logger.warning(
                "context overflow: used=%s limit=%s body=%s",
                budget.used_tokens,
                budget.limit_tokens,
                exc.body,
            )
            # The Responses API's overflow body states no token counts; only
            # quote numbers the API actually reported.
            detail = (
                f" ({report.used_tokens:,} tokens against a "
                f"{budget.limit_tokens:,}-token limit)"
                if report.used_tokens is not None
                else ""
            )
            reply = (
                f"That request overflowed the model's context window{detail}, "
                "so I couldn't complete it. Try asking for a narrower slice instead."
            )
            return ChatReply(reply=reply, budget=budget.as_dict())

        # Success: persist history, surface the model's peak input tokens.
        result = run.result
        harness.message_history = result.all_messages()
        harness.last_used_tokens = peak_input
        harness.limit_tokens = settings.context_window_tokens
        budget = LiveBudget.from_usage(peak_input, settings.context_window_tokens)
        broker.publish("turn_end", turn_id=turn_id)
        broker.publish("budget", **budget.as_dict())
        return ChatReply(reply=str(result.output), budget=budget.as_dict())


@app.post("/api/reset")
async def reset_conversation(request: Request) -> dict[str, object]:
    """Clear the conversation history and empty the budget bar."""
    harness: HarnessState = request.app.state.harness
    async with harness.run_lock:
        harness.message_history = []
        harness.last_used_tokens = None
        harness.limit_tokens = settings.context_window_tokens
        empty = LiveBudget(
            limit_tokens=settings.context_window_tokens,
            used_tokens=0,
            overflowed=False,
        )
        harness.broker.publish("budget", **empty.as_dict())
    return {"ok": True}


def main() -> None:
    """Console-script entry point — serve the harness (``uv run harness``).

    Mirrors ``uv run uvicorn harness.main:app``: same app, same default
    127.0.0.1:8000 bind. Honours every ``HARNESS_*`` / ``AZURE_OPENAI_*`` env
    var, so ``HARNESS_TOOL_SEARCH=true uv run harness`` works just like before.
    """
    uvicorn.run("harness.main:app")
