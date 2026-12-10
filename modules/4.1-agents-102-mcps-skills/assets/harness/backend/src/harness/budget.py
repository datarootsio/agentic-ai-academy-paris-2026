"""Context-budget accounting for the harness.

Two regimes share this module:

* **Live (the budget bar).** :class:`LiveBudget` reports the *model's own* numbers
  — ``used`` is the peak per-request ``input_tokens`` the API reported this turn,
  and on an overflow turn ``used`` and ``limit`` are parsed from the
  context-length 400 error body when it states them. There is **no tiktoken
  tally** in this path.
* **Offline (the no-Azure ``/api/budget``).** The tiktoken helpers below price the
  startup tool-definition flood and a full inventory dump *without any model*, so
  the panel still has something to show before Azure is configured.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache

from pydantic_ai import ToolDefinition

# ---------------------------------------------------------------------------
# Live, model-sourced budget (no tiktoken)
# ---------------------------------------------------------------------------

# Chat Completions context_length_exceeded bodies read like:
#   "This model's maximum context length is 128000 tokens. However, your
#    messages resulted in 299893 tokens. ..."
# The Responses API's body states no numbers ("Your input exceeds the context
# window of this model. ..."), so both parse as None and the caller falls back.
_USED_RE = re.compile(r"resulted in\s+([\d,]+)\s+tokens", re.IGNORECASE)
_LIMIT_RE = re.compile(r"maximum context length is\s+([\d,]+)\s+tokens", re.IGNORECASE)


def _first_int(pattern: re.Pattern[str], text: str) -> int | None:
    """Return the first capture group of ``pattern`` in ``text`` as an int."""
    match = pattern.search(text)
    return int(match.group(1).replace(",", "")) if match else None


def _error_message(body: object) -> str:
    """Pull the human-readable message out of a ``ModelHTTPError`` body.

    The body may be a JSON ``dict`` (``{"error": {"message": ...}}``) or a raw
    string — handle both, falling back to ``str(body)``.
    """
    if isinstance(body, str):
        return body
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(body.get("message"), str):
            return body["message"]
    return str(body)


@dataclass(frozen=True)
class OverflowReport:
    """Tokens parsed from a context-length 400 body — the model's own numbers."""

    used_tokens: int | None
    limit_tokens: int | None


def parse_overflow(body: object) -> OverflowReport:
    """Parse ``used`` / ``limit`` tokens from a context-length 400 error body."""
    text = _error_message(body)
    return OverflowReport(
        used_tokens=_first_int(_USED_RE, text),
        limit_tokens=_first_int(_LIMIT_RE, text),
    )


@dataclass(frozen=True)
class LiveBudget:
    """The budget bar's data, sourced from the model/API (never a tiktoken tally).

    ``used_tokens`` is the peak per-request ``input_tokens`` of the turn; on an
    overflow turn it is the count parsed from the 400 body. ``limit_tokens`` is
    the model's window, reconciled to the maximum the 400 body states on overflow.
    """

    limit_tokens: int
    used_tokens: int
    overflowed: bool

    @property
    def fraction_spent(self) -> float:
        """Share of the window used (clamped to [0, 1])."""
        if self.limit_tokens <= 0:
            return 0.0
        return min(1.0, self.used_tokens / self.limit_tokens)

    def as_dict(self) -> dict[str, object]:
        """JSON-friendly view for the budget event and the chat reply."""
        return {
            "used": self.used_tokens,
            "limit": self.limit_tokens,
            "fraction": round(self.fraction_spent, 4),
            "overflowed": self.overflowed,
        }

    @classmethod
    def from_usage(cls, used_tokens: int, limit_tokens: int) -> LiveBudget:
        """Build a normal turn: ``used`` = peak model-reported input tokens."""
        return cls(
            limit_tokens=limit_tokens,
            used_tokens=used_tokens,
            overflowed=used_tokens > limit_tokens,
        )

    @classmethod
    def from_overflow(
        cls, report: OverflowReport, *, fallback_limit: int
    ) -> LiveBudget:
        """Build an overflow turn: ``used`` / ``limit`` parsed from the 400 body."""
        limit = report.limit_tokens or fallback_limit
        # If the body did not state a count, still show the bar past full.
        used = report.used_tokens or (limit + 1)
        return cls(limit_tokens=limit, used_tokens=used, overflowed=True)


# ---------------------------------------------------------------------------
# Offline, tiktoken-priced budget (the no-Azure /api/budget path only)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _encoder() -> object | None:
    """Lazily build the o200k tokenizer (gpt-4o family); None if unavailable."""
    try:
        import tiktoken

        return tiktoken.get_encoding("o200k_base")
    except Exception:  # noqa: BLE001 - any failure → heuristic fallback
        return None


def count_tokens(text: str) -> int:
    """Count tokens in ``text`` (tokenizer if present, else ~4 chars/token)."""
    encoder = _encoder()
    if encoder is None:
        return max(1, len(text) // 4)
    return len(encoder.encode(text))


def tool_def_tokens(tool_def: ToolDefinition) -> int:
    """Return the token cost of one tool definition as the model sees it."""
    payload = {
        "name": tool_def.name,
        "description": tool_def.description or "",
        "parameters": tool_def.parameters_json_schema,
    }
    return count_tokens(json.dumps(payload))


@dataclass(frozen=True)
class ToolDefStats:
    """What the tool definitions cost at startup."""

    tool_count: int
    tokens: int
    tool_names: list[str]


def summarize_tool_defs(tool_defs: list[ToolDefinition]) -> ToolDefStats:
    """Total the token cost across a list of tool definitions."""
    return ToolDefStats(
        tool_count=len(tool_defs),
        tokens=sum(tool_def_tokens(td) for td in tool_defs),
        tool_names=[td.name for td in tool_defs],
    )


@dataclass(frozen=True)
class ContextBudget:
    """A snapshot of where the context window went (offline tiktoken estimate)."""

    limit_tokens: int
    startup_tool_tokens: int
    startup_tool_count: int
    last_result_tokens: int = 0

    @property
    def spent_tokens(self) -> int:
        """Tokens spent on tool defs + the last tool result."""
        return self.startup_tool_tokens + self.last_result_tokens

    @property
    def fraction_spent(self) -> float:
        """Share of the budget already gone (clamped to [0, 1])."""
        if self.limit_tokens <= 0:
            return 0.0
        return min(1.0, self.spent_tokens / self.limit_tokens)

    @property
    def overflowed(self) -> bool:
        """True when tool defs + last result exceed the budget."""
        return self.spent_tokens > self.limit_tokens

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-friendly view for the stat endpoint / budget panel."""
        return {
            "limit_tokens": self.limit_tokens,
            "startup_tool_tokens": self.startup_tool_tokens,
            "startup_tool_count": self.startup_tool_count,
            "last_result_tokens": self.last_result_tokens,
            "spent_tokens": self.spent_tokens,
            "fraction_spent": round(self.fraction_spent, 4),
            "overflowed": self.overflowed,
        }
