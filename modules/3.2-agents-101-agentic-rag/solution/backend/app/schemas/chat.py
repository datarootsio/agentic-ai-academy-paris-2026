from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .order import OrderResponse


class ChatTurn(BaseModel):
    role: Literal["user", "assistant", "system"]
    content: str = Field(min_length=1)


class ChatAction(BaseModel):
    type: Literal[
        "add_to_cart",
        "update_quantity",
        "remove_from_cart",
        "prepare_booking",
        "confirm_booking",
    ]
    product_id: str | None = None
    quantity: int | None = Field(default=None, ge=0, le=99)
    pickup_date: date | None = None


class ProductSummary(BaseModel):
    product_id: str
    name: str
    brand: str | None = None
    category: str | None = None
    availability_cadence: str | None = None
    availability_summary: str | None = None
    next_available_date: date | None = None
    price_cents: int | None = None
    price: str | None = None
    stock_quantity: int | None = None
    aisle: str | None = None
    pickup_available: bool | None = None
    allergens: list[str] = Field(default_factory=list)
    retrieval_method: str | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


class CartItem(BaseModel):
    product_id: str
    name: str
    quantity: int
    availability_summary: str | None = None
    next_available_date: date | None = None
    price_cents: int | None = None
    price: str | None = None
    stock_quantity: int | None = None


class CartState(BaseModel):
    items: list[CartItem] = Field(default_factory=list)
    total_items: int = 0


class PendingBooking(BaseModel):
    pickup_date: date
    items: list[CartItem]
    total_items: int
    requires_confirmation: bool = True


class ChatRequest(BaseModel):
    message: str = ""
    session_id: str | None = None
    action: ChatAction | None = None

    @model_validator(mode="after")
    def require_message_or_action(self) -> "ChatRequest":
        if not self.message.strip() and self.action is None:
            raise ValueError("Provide a message or an action.")

        return self


class ChatResponse(BaseModel):
    reply: str
    model: str
    session_id: str
    products: list[ProductSummary] = Field(default_factory=list)
    cart: CartState = Field(default_factory=CartState)
    pending_booking: PendingBooking | None = None
    order: OrderResponse | None = None
