"""Schemas for the retrieval-only ``/api/search`` endpoint.

This is the public seam that external clients (an MCP server, an Agent Skill, or
any HTTP caller) use to reach the hybrid candy search without touching the chat
agent, the database, or Azure credentials. ``SearchHit`` is a deliberately
*trimmed* view of a product — just what a model needs to reason and cite, not
the full ``CandyProduct`` with nutrition, ingredients, and retrieval diagnostics.
"""

from pydantic import BaseModel, Field

from .chat import ProductSummary


class SearchRequest(BaseModel):
    """A free-text candy search request."""

    query: str = Field(
        min_length=1,
        description="What the shopper is looking for, in natural language.",
    )
    limit: int = Field(
        default=5,
        description="Maximum number of candies to return; clamped to 1-40.",
    )


class SearchHit(BaseModel):
    """One candy result, trimmed to what an external search client needs."""

    product_id: str
    name: str
    brand: str | None = None
    category: str | None = None
    price: str | None = None
    price_cents: int | None = None
    pickup_available: bool | None = None
    allergens: list[str] = Field(default_factory=list)
    availability_summary: str | None = None

    @classmethod
    def from_summary(cls, summary: ProductSummary) -> "SearchHit":
        """Project the chat agent's ``ProductSummary`` onto the trimmed hit shape."""
        return cls(
            product_id=summary.product_id,
            name=summary.name,
            brand=summary.brand,
            category=summary.category,
            price=summary.price,
            price_cents=summary.price_cents,
            pickup_available=summary.pickup_available,
            allergens=summary.allergens,
            availability_summary=summary.availability_summary,
        )
