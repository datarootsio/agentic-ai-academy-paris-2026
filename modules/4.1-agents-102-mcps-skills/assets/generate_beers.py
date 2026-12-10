# /// script
# requires-python = ">=3.13"
# dependencies = ["duckdb>=1.1"]
# ///
"""Generate the harness's local beer catalog as a DuckDB file.

The Part-2 harness ("the flooded room") needs one *real* tool among the junk and
one *token bomb* — both reading from the same local table, with **no Postgres,
no Azure, no secrets**. This script builds that table.

The table is deliberately **wide and large**: ~5,000 rows × 14 columns, every row
carrying a full tasting-note ``description``. That width is the point. The bomb
server dumps the whole table as one JSON blob, and a wide/large table is what
makes a single dump overflow a small-context window — the leak the demo exists to
show. ``style`` and ``aisle`` are low-cardinality on purpose: they give the
"code mode" segment natural ``GROUP BY`` columns to aggregate over.

Everything is **deterministic**: each row is derived from its index via a handful
of small word lists combined at different strides — no ``random``, no network. So
re-runs produce a byte-identical catalog.

    uv run generate_beers.py                 # writes the default location
    uv run generate_beers.py --out other.duckdb
"""

from __future__ import annotations

import argparse
from dataclasses import astuple, dataclass
from pathlib import Path

import duckdb

# Default beside the backend package so ``harness.data`` finds it with zero
# config. Resolved from *this* script's location, not the working directory.
DEFAULT_OUT = (
    Path(__file__).resolve().parent
    / ".."
    / "solution"
    / "harness"
    / "backend"
    / "assets"
    / "beers.duckdb"
).resolve()

ROW_COUNT = 5_000

# Small word lists, combined by index at different strides for variety. The
# style/aisle lists are short on purpose — they are the group-by columns.
STYLES = (
    "IPA",
    "Double IPA",
    "Hazy IPA",
    "Pale Ale",
    "Amber Ale",
    "Brown Ale",
    "Pilsner",
    "Helles Lager",
    "Stout",
    "Imperial Stout",
    "Porter",
    "Saison",
    "Witbier",
    "Hefeweizen",
    "Tripel",
    "Dubbel",
    "Gose",
    "Barleywine",
    "Kölsch",
    "Red Ale",
)
BREWERIES = (
    "Hooded Crow Brewing",
    "Iron Anchor Brewery",
    "Wild Hop Collective",
    "Foggy Coast Beerworks",
    "Copper Kettle Co.",
    "Northern Drift Brewing",
    "Salt & Stone Brewery",
    "Lantern Hill Beerworks",
    "Maple Junction Brewing",
    "Riverbend Aleworks",
    "Granite Peak Brewing",
    "Tidewater Brewing Co.",
    "Crooked Pine Brewery",
    "Amber Field Beerworks",
    "Highland Forge Brewing",
    "Driftwood Bay Brewery",
)
ADJECTIVES = (
    "Hazy",
    "Imperial",
    "Golden",
    "Midnight",
    "Velvet",
    "Crisp",
    "Smoked",
    "Barrel-Aged",
    "Dry-Hopped",
    "Sun-Kissed",
    "Frost",
    "Rustic",
    "Bramble",
    "Coastal",
    "Ember",
    "Wildflower",
)
COUNTRIES = (
    "Belgium",
    "Germany",
    "United States",
    "United Kingdom",
    "Czech Republic",
    "Ireland",
    "Netherlands",
    "Japan",
    "Canada",
    "Australia",
    "Italy",
    "Mexico",
)
FLAVORS = (
    "citrus",
    "pine",
    "caramel",
    "roasted coffee",
    "tropical fruit",
    "dark chocolate",
    "toffee",
    "stone fruit",
    "honey",
    "biscuit malt",
    "clove and banana",
    "fresh-cut grass",
)
FINISHES = (
    "crisp and dry",
    "smooth and lingering",
    "bright and bitter",
    "warm and boozy",
    "clean and refreshing",
    "soft and rounded",
)
ALLERGENS = (
    "gluten, barley",
    "gluten, wheat",
    "gluten, barley, wheat",
    "barley",
    "gluten",
    "none (gluten-reduced)",
)
AISLES = (
    "Cooler A",
    "Cooler B",
    "Shelf 1",
    "Shelf 2",
    "Cellar Reserve",
    "Seasonal Stack",
    "Imports",
)

# Field order == the CREATE TABLE column order, so ``astuple`` feeds INSERT.
CREATE_TABLE_SQL = """
CREATE OR REPLACE TABLE beers (
    code              VARCHAR,
    name              VARCHAR,
    brewery           VARCHAR,
    style             VARCHAR,
    country           VARCHAR,
    abv               DOUBLE,
    ibu               INTEGER,
    srm               INTEGER,
    price_cents       INTEGER,
    stock_quantity    INTEGER,
    pickup_available  BOOLEAN,
    aisle             VARCHAR,
    allergens         VARCHAR,
    description       VARCHAR
)
"""
INSERT_SQL = "INSERT INTO beers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"


@dataclass(frozen=True, slots=True)
class Beer:
    """One catalog row. Field order matches the ``beers`` table exactly."""

    code: str
    name: str
    brewery: str
    style: str
    country: str
    abv: float
    ibu: int
    srm: int
    price_cents: int
    stock_quantity: int
    pickup_available: bool
    aisle: str
    allergens: str
    description: str


def _pick(words: tuple[str, ...], i: int, stride: int) -> str:
    """Pick a word from ``words`` for index ``i``, advancing every ``stride``."""
    return words[(i // stride) % len(words)]


def build_beer(i: int) -> Beer:
    """Derive beer ``i`` deterministically from the word lists (no randomness)."""
    style = STYLES[i % len(STYLES)]
    brewery = _pick(BREWERIES, i, 3)
    adjective = _pick(ADJECTIVES, i, 7)
    country = _pick(COUNTRIES, i, 5)
    finish = _pick(FINISHES, i, 4)
    flavor_a = FLAVORS[i % len(FLAVORS)]
    flavor_b = FLAVORS[(i // 2 + 3) % len(FLAVORS)]

    abv = round(3.8 + (i % 72) * 0.1, 1)
    description = (
        f"A {adjective.lower()} {style.lower()} from {brewery} in {country}. "
        f"Notes of {flavor_a} and {flavor_b}, finishing {finish}. "
        f"Brewed in small batches for everyday pours and the occasional cellar."
    )
    return Beer(
        code=f"BEER-{i:05d}",
        name=f"{adjective} {style}",
        brewery=brewery,
        style=style,
        country=country,
        abv=abv,
        ibu=8 + (i * 7) % 92,
        srm=2 + (i * 3) % 38,
        price_cents=349 + (i * 11) % 1400,
        stock_quantity=(i * 13) % 480,
        pickup_available=(i % 4) != 0,
        aisle=_pick(AISLES, i, 11),
        allergens=ALLERGENS[i % len(ALLERGENS)],
        description=description,
    )


def write_catalog(out: Path, rows: int = ROW_COUNT) -> int:
    """Build the ``beers`` table at ``out``; return the row count written."""
    out.parent.mkdir(parents=True, exist_ok=True)
    beers = [astuple(build_beer(i)) for i in range(rows)]
    connection = duckdb.connect(str(out))
    try:
        connection.execute(CREATE_TABLE_SQL)
        connection.executemany(INSERT_SQL, beers)
    finally:
        connection.close()
    return len(beers)


def main() -> None:
    """Parse ``--out`` and write the catalog, reporting where it landed."""
    parser = argparse.ArgumentParser(description="Generate the beer DuckDB catalog.")
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"output .duckdb path (default: {DEFAULT_OUT})",
    )
    args = parser.parse_args()
    out = args.out.resolve()
    count = write_catalog(out)
    print(f"Wrote {count} beers to {out}")


if __name__ == "__main__":
    main()
