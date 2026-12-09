from typing import Literal

from pydantic import BaseModel, Field


class CandyDataQuality(BaseModel):
    allergen_data_available: bool | None = None
    nutrition_data_available: bool | None = None
    sustainability_data_available: bool | None = None
    trace_data_available: bool | None = None


class CandyNutrition(BaseModel):
    carbohydrates_100g: float | None = None
    energy_kcal_100g: float | None = None
    fat_100g: float | None = None
    proteins_100g: float | None = None
    salt_100g: float | None = None
    saturated_fat_100g: float | None = None
    sugars_100g: float | None = None


class CandySustainability(BaseModel):
    nutriscore_grade: str | None = None
    packaging_tags: list[str] = Field(default_factory=list)


class CandyMonthlyAvailabilityRule(BaseModel):
    ordinal: Literal["first", "second", "third", "fourth"]
    weekday: str


class CandyAvailability(BaseModel):
    cadence: Literal["daily", "weekly", "monthly", "paused"] = "daily"
    made_on: list[str] = Field(default_factory=list)
    monthly_rule: CandyMonthlyAvailabilityRule | None = None
    batch_label: str | None = None
    pickup_window_days: int = Field(default=1, ge=1)


class CandyProduct(BaseModel):
    aisle: str | None = None
    allergens: list[str] = Field(default_factory=list)
    availability: CandyAvailability = Field(default_factory=CandyAvailability)
    brand: str | None = None
    category: str | None = None
    data_quality: CandyDataQuality = Field(default_factory=CandyDataQuality)
    display_name: str
    ingredients: str | None = None
    labels: list[str] = Field(default_factory=list)
    nutrition: CandyNutrition = Field(default_factory=CandyNutrition)
    pickup_available: bool | None = None
    price_cents: int | None = None
    product_id: str
    stock_quantity: int | None = None
    sustainability: CandySustainability = Field(default_factory=CandySustainability)
    traces: list[str] = Field(default_factory=list)


class CandyCatalog(BaseModel):
    generated_from: str | None = None
    products: list[CandyProduct] = Field(default_factory=list)
