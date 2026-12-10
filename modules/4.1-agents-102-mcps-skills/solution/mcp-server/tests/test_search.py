"""Tests for the vendored beer-book retrieval core.

DB-free and Azure-free: the three search modes are faked so dispatch, limit
clamping, and the empty-query short-circuit are exercised without a live
Postgres pool or any Azure OpenAI credentials. ``_psql2queryresult`` is checked
against a tiny fake async cursor, and ``QueryResult`` is checked to coerce the
DB-native types (``int`` id, ``Decimal`` score) to the ones it declares.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from book_search_mcp.search import (
    MODES,
    QueryResult,
    _psql2queryresult,
    search,
    v1_endpoint,
)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://res.openai.azure.com",
        "https://res.openai.azure.com/",
        "https://res.openai.azure.com/openai/v1",
        "https://res.openai.azure.com/openai/v1/",
    ],
)
def test_v1_endpoint_normalizes_both_portal_forms(endpoint: str) -> None:
    """Either portal form maps to the v1 base URL (no ``api_version``, no 404)."""
    assert v1_endpoint(endpoint) == "https://res.openai.azure.com/openai/v1"


class _RecordingSearch:
    """A stand-in for a ``*_search`` coroutine that records how it was called."""

    def __init__(self) -> None:
        """Start with an empty call log."""
        self.calls: list[tuple[str, object, int]] = []

    async def __call__(
        self, query: str, pool: object, limit: int = 5
    ) -> list[QueryResult]:
        """Record the call arguments and return no hits."""
        self.calls.append((query, pool, limit))
        return []


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
async def test_dispatch_routes_to_the_selected_mode(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """``search`` calls the function registered for the requested mode."""
    fake = _RecordingSearch()
    monkeypatch.setitem(MODES, mode, fake)

    await search("dark ales", pool="POOL", mode=mode)

    assert fake.calls == [("dark ales", "POOL", 5)]


async def test_unknown_mode_falls_back_to_hybrid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unrecognized mode dispatches to hybrid search."""
    fake = _RecordingSearch()
    monkeypatch.setitem(MODES, "hybrid", fake)

    await search("anything", pool="POOL", mode="nonsense")

    assert len(fake.calls) == 1


@pytest.mark.parametrize(("given", "expected"), [(0, 1), (-5, 1), (999, 40)])
async def test_limit_is_clamped_between_1_and_40(
    monkeypatch: pytest.MonkeyPatch, given: int, expected: int
) -> None:
    """``limit`` is clamped into the 1..40 range before reaching the search fn."""
    fake = _RecordingSearch()
    monkeypatch.setitem(MODES, "hybrid", fake)

    await search("query", pool="POOL", limit=given)

    assert fake.calls[0][2] == expected


async def test_empty_query_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blank query returns [] without dispatching to any search function."""
    fake = _RecordingSearch()
    for mode in MODES:
        monkeypatch.setitem(MODES, mode, fake)

    assert await search("   ", pool="POOL") == []
    assert fake.calls == []


def test_queryresult_coerces_numeric_similarity_to_float() -> None:
    """A psycopg ``Decimal`` (Postgres ``numeric`` RRF score) becomes a ``float``.

    The hybrid RRF ``score`` arrives as a ``Decimal`` and would otherwise
    serialize to a JSON *string*, breaking the client's output-schema validation
    (the schema declares ``similarity`` a number). ``id`` is likewise coerced to
    ``int``.
    """
    result = QueryResult(
        id=2415,
        source="The Curiosities of Ale & Beer",
        content="…",
        similarity=Decimal("0.01538461538461538462"),
    )

    assert isinstance(result.similarity, float)
    assert isinstance(result.id, int)
    assert result.similarity == pytest.approx(0.015384615)


def test_queryresult_keeps_null_similarity() -> None:
    """Keyword mode returns NULL similarity → stays ``None``, not coerced."""
    result = QueryResult(id=1, source="beer-book.md", content="…", similarity=None)

    assert result.similarity is None


class _FakeCursor:
    """A minimal async cursor exposing ``description`` and ``fetchall``."""

    def __init__(
        self, description: list[tuple[str]] | None, rows: list[tuple[object, ...]]
    ) -> None:
        """Hold a canned column description and the rows to return."""
        self.description = description
        self._rows = rows

    async def fetchall(self) -> list[tuple[object, ...]]:
        """Return the canned rows."""
        return self._rows


async def test_psql2queryresult_maps_rows_to_queryresults() -> None:
    """Each row becomes a ``QueryResult`` keyed by the cursor's column names."""
    cur = _FakeCursor(
        description=[("id",), ("source",), ("content",), ("similarity",)],
        rows=[(7, "beer-book.md", "Stouts are dark.", Decimal("0.42"))],
    )

    results = await _psql2queryresult(cur)

    assert results == [
        QueryResult(
            id=7, source="beer-book.md", content="Stouts are dark.", similarity=0.42
        )
    ]


async def test_psql2queryresult_raises_without_a_result_set() -> None:
    """A cursor with no description (a non-row query) raises, not silent-empty."""
    cur = _FakeCursor(description=None, rows=[])

    with pytest.raises(RuntimeError):
        await _psql2queryresult(cur)
