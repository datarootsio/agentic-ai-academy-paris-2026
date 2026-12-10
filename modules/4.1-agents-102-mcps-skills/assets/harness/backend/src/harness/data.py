"""The harness's local data layer: a read-only DuckDB beer catalog.

The *token bomb* (``bomb_server``) reads from here, so there is a single place
that knows where the catalog lives and how to query it. The catalog is a local
``.duckdb`` file built by ``assets/generate_beers.py`` — there is **no Postgres,
no Azure, no secrets**.
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
from pydantic import BaseModel, Field

# Default beside the package: backend/assets/beers.duckdb. ``data.py`` lives at
# backend/src/harness/data.py, so parents[2] is the backend root.
DB_PATH = Path(__file__).resolve().parents[2] / "assets" / "beers.duckdb"


class BeerRow(BaseModel):
    """One row of the beer catalog — the inventory table's schema.

    Returned by the bomb's ``dump_inventory_table`` so the model (especially in
    code mode) gets a typed signature instead of an opaque JSON string: it can
    read fields directly and write correct aggregations rather than guessing.
    """

    code: str
    name: str
    brewery: str
    style: str = Field(description="Beer style, e.g. 'Hazy IPA' (low-cardinality).")
    country: str
    abv: float = Field(description="Alcohol by volume, in percent.")
    ibu: int
    srm: int
    price_cents: int = Field(description="Price in integer cents (divide by 100).")
    stock_quantity: int
    pickup_available: bool
    aisle: str = Field(description="Shelf/aisle location (low-cardinality).")
    allergens: str
    description: str


def db_path() -> Path:
    """Resolve the catalog path: ``HARNESS_DUCKDB_PATH`` if set, else the default."""
    override = os.environ.get("HARNESS_DUCKDB_PATH")
    return Path(override) if override else DB_PATH


def connect() -> duckdb.DuckDBPyConnection:
    """Open the catalog read-only (many reader processes are fine).

    Raises ``FileNotFoundError`` with a fix-it hint when the file is missing —
    the catalog is gitignored and must be generated first.
    """
    path = db_path()
    if not path.exists():
        raise FileNotFoundError(
            f"Beer catalog not found at {path}. "
            "Run `uv run assets/generate_beers.py` first (or set HARNESS_DUCKDB_PATH).",
        )
    return duckdb.connect(str(path), read_only=True)


def _rows(connection: duckdb.DuckDBPyConnection) -> list[dict[str, object]]:
    """Materialize the cursor's last result set as a list of column dicts."""
    columns = [description[0] for description in connection.description]
    return [dict(zip(columns, row, strict=True)) for row in connection.fetchall()]


def dump_rows(limit: int) -> list[dict[str, object]]:
    """Return the first ``limit`` rows of the whole table as plain dicts (the bomb)."""
    with connect() as connection:
        connection.execute("select * from beers limit ?", [limit])
        return _rows(connection)


def dump_beers(limit: int) -> list[BeerRow]:
    """Return the first ``limit`` rows as typed ``BeerRow`` objects (the bomb)."""
    return [BeerRow(**row) for row in dump_rows(limit)]
