from typing import Annotated
from datetime import date
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.config import get_settings
from app.logging_config import log_trace_event
from app.schemas import ChatRequest, ChatResponse, OrderRequest, OrderResponse
from app.services import (
    AzureOpenAIService,
    BookingLimitReachedError,
    BookingStore,
    CandyCatalogService,
    get_azure_openai_service,
    get_booking_store,
    get_candy_catalog_service,
)


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    summary="FastAPI backend scaffold for the candy ordering chatbot.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def read_root() -> dict[str, str]:
    return {
        "name": settings.app_name,
        "status": "ready",
        "llm": "azure-openai",
    }


@app.get("/health")
def read_health() -> dict[str, str | bool]:
    return {
        "status": "ok",
        "azureOpenAIConfigured": settings.azure_openai.is_configured,
    }


@app.post("/api/chat", response_model=ChatResponse)
def create_chat_reply(
    payload: ChatRequest,
    service: Annotated[AzureOpenAIService, Depends(get_azure_openai_service)],
) -> ChatResponse:
    try:
        return service.generate_reply(payload)
    except RuntimeError as exc:
        log_trace_event(
            "http.chat.error",
            error_type=type(exc).__name__,
            error=str(exc),
            message=payload.message,
            history_count=len(payload.history),
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/orders", response_model=OrderResponse)
def create_order(
    payload: OrderRequest,
    bookings: Annotated[BookingStore, Depends(get_booking_store)],
    catalog: Annotated[CandyCatalogService, Depends(get_candy_catalog_service)],
) -> OrderResponse:
    trace_id = uuid4().hex[:12]
    log_trace_event(
        "order.request",
        trace_id=trace_id,
        payload=payload.model_dump(),
    )

    if payload.pickup_date < date.today():
        log_trace_event(
            "order.error",
            trace_id=trace_id,
            error="Pickup date cannot be in the past.",
            pickup_date=payload.pickup_date.isoformat(),
        )
        raise HTTPException(status_code=400, detail="Pickup date cannot be in the past.")

    unknown_product_ids = [
        item.product_id
        for item in payload.items
        if catalog.get_product(item.product_id) is None
    ]
    if unknown_product_ids:
        detail = f"Unknown catalog product IDs: {', '.join(unknown_product_ids)}."
        log_trace_event(
            "order.error",
            trace_id=trace_id,
            error=detail,
            pickup_date=payload.pickup_date.isoformat(),
        )
        raise HTTPException(status_code=400, detail=detail)

    availability_errors = []
    for item in payload.items:
        product = catalog.get_product(item.product_id)
        if product is None:
            continue

        availability = catalog.pickup_availability(product, payload.pickup_date)
        if availability.available:
            continue

        detail = availability.reason
        if availability.next_pickup_date is not None:
            detail = f"{detail} Next pickup date: {availability.next_pickup_date.isoformat()}."
        availability_errors.append(detail)

    if availability_errors:
        detail = " ".join(availability_errors)
        log_trace_event(
            "order.error",
            trace_id=trace_id,
            error=detail,
            pickup_date=payload.pickup_date.isoformat(),
        )
        raise HTTPException(status_code=409, detail=detail)

    response = OrderResponse(
        order_id=f"CS-{trace_id.upper()}",
        pickup_date=payload.pickup_date,
        items=payload.items,
        status="confirmed",
    )

    try:
        bookings.add_booking(response)
    except BookingLimitReachedError as exc:
        log_trace_event(
            "order.error",
            trace_id=trace_id,
            error=str(exc),
            pickup_date=payload.pickup_date.isoformat(),
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    log_trace_event(
        "order.confirmed",
        trace_id=trace_id,
        response=response.model_dump(),
    )
    return response
