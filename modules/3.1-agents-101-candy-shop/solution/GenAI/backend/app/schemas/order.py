from datetime import date

from pydantic import BaseModel, Field


class OrderItem(BaseModel):
    product_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    quantity: int = Field(ge=1, le=99)


class OrderRequest(BaseModel):
    items: list[OrderItem] = Field(min_length=1)
    pickup_date: date


class OrderResponse(BaseModel):
    order_id: str
    pickup_date: date
    items: list[OrderItem]
    status: str
