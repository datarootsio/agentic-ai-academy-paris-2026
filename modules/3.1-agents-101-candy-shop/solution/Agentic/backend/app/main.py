from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.config import get_settings
from app.logging_config import log_trace_event
from app.schemas import ChatRequest, ChatResponse
from app.services import CandyAgentService, get_candy_agent_service


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    summary="FastAPI backend for the candy ordering chatbot.",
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
        "agent": "pydantic-ai",
        "modelProvider": "azure-openai",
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
    service: Annotated[CandyAgentService, Depends(get_candy_agent_service)],
) -> ChatResponse:
    try:
        return service.generate_reply(payload)
    except RuntimeError as exc:
        log_trace_event(
            "http.chat.error",
            error_type=type(exc).__name__,
            error=str(exc),
            message=payload.message,
            has_action=payload.action is not None,
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc
