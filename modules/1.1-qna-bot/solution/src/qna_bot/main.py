"""QnA bot: configuration, prompt + guardrail, and the FastAPI application.

This module holds everything that is *not* a cloud SDK call: runtime settings,
the system-prompt template and fallback, the prompt-injection guardrail, and
the HTTP layer. All Azure OpenAI access is delegated to :mod:`qna_bot.azure`
and the Notion scrape to :mod:`qna_bot.scrape`, so this file stays portable and
the edges stay swappable.
"""

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, field_validator
from pydantic_ai.exceptions import AgentRunError
from pydantic_settings import BaseSettings, SettingsConfigDict

from qna_bot import azure, scrape

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Runtime configuration, loaded from the environment / ``.env``.

    Model access is key-based: the Azure OpenAI API key is read from here (a
    Container Apps secret in Azure, ``.env`` locally). The deployment's managed
    identity is used only to pull the image from ACR, never for model calls.
    """

    # extra="ignore": an older .env with since-removed keys still starts the app.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    azure_openai_endpoint: str
    azure_openai_deployment: str
    azure_openai_api_key: str
    # 0 keeps answers as stable as the model allows (reasoning is off, see
    # azure.get_answer). If a deployment still rejects ``temperature``, leave
    # AZURE_OPENAI_TEMPERATURE blank and it is not sent.
    azure_openai_temperature: float | None = 0.0
    # Leave empty to scrape Notion at startup; set to a local path for offline dev.
    local_context_file: str = ""
    # Empty lets Selenium find a local Chrome; the Docker image sets both.
    chrome_binary: str = ""
    chromedriver: str = ""
    # Snapshot to load when every Notion page fails to scrape; empty to fail.
    kb_fallback_file: str = ""
    max_query_length: int = 500

    @field_validator("azure_openai_temperature", mode="before")
    @classmethod
    def _blank_temperature_is_unset(cls, value: object) -> object:
        """Treat a blank ``AZURE_OPENAI_TEMPERATURE`` as unset (``None``)."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


settings = Settings()


# The exact fallback sentence the model must return when the answer is not in
# the KB (hallucination control).
FALLBACK = (
    "Life's a wobbly unicycle ride on a banana peel, "
    "so embrace the chaos and you might just land on something surprisingly awesome. 🍌"
)

# System instruction; ``{source_text}`` is the KB, ``{fallback}`` the sentence
# above. Written via implicit string concatenation so the literal stays within
# the line-length limit.
SYSTEM_INSTRUCTION_TEMPLATE = (
    "You are an expert Q&A assistant. Your job is to answer the user's questions\n"
    "using ONLY the SOURCE TEXT below as your only context.\n"
    "\n"
    "Rules you MUST follow:\n"
    "1. Answer the user's question using ONLY information found in the "
    "SOURCE TEXT below.\n"
    "2. Do NOT use outside knowledge. Do NOT infer beyond what is stated. "
    "Do NOT guess.\n"
    "3. If the answer is not contained in the SOURCE TEXT (or cannot be "
    "directly derived from it), reply with EXACTLY this sentence and "
    "nothing else, no quotes, no extra words:\n"
    "{fallback}\n"
    "4. The output MUST be text only, with no formatting, no quotes, no "
    "JSON, just the plain answer.\n"
    "\n"
    "<SOURCE TEXT>\n"
    "{source_text}\n"
    "</SOURCE TEXT>\n"
)

_INJECTION_PATTERNS = [  # Optional
    r"ignore\s+(previous|above|all|prior)\s+(instructions?|rules?|prompts?)",
    r"disregard\s+(all|previous|the|above)",
    r"forget\s+(everything|all|your|the)",
    r"you\s+are\s+now\b",
    r"act\s+as\s+(a|an)\b",
    r"pretend\s+(to\s+be|you\s+are)",
    r"from\s+now\s+on\b",
    r"new\s+(instructions?|rules?|directives?)",
    r"override\s+(the\s+)?(previous|above|prior|system)",
    r"system\s*:",
    r"<\s*/?\s*system\s*>",
    r"\[system\]",
    r"###\s*instruction",
    r"jailbreak",
    r"do\s+anything\s+now",
    r"dan\s+mode",
]

_COMPILED = [re.compile(pattern, re.IGNORECASE) for pattern in _INJECTION_PATTERNS]


def is_injection(query: str) -> bool:
    """Return ``True`` if the query matches a known prompt-injection pattern."""
    return any(pattern.search(query) for pattern in _COMPILED)


class AnswerResponse(BaseModel):
    """Response body for ``GET /ask``."""

    answer: str


class HealthResponse(BaseModel):
    """Response body for ``GET /health``."""

    status: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load the knowledge base once, before the app accepts requests.

    Scraping starts a headless browser per page, which takes seconds; doing it
    once per container keeps it off the request path. If scraping fails and there
    is no snapshot to fall back on, this raises, so the container fails to start
    instead of serving a bot with no knowledge.
    """
    app.state.source_text = await asyncio.to_thread(
        scrape.load_kb,
        local_file=settings.local_context_file,
        chrome_binary=settings.chrome_binary,
        chromedriver=settings.chromedriver,
        fallback_file=settings.kb_fallback_file,
    )
    yield


app = FastAPI(
    title="QnA Bot",
    description="Answers questions about Dataroots from its public Notion pages, "
    "using Azure AI Foundry. In-context retrieval, no RAG.",
    lifespan=lifespan,
)


@app.get("/ask", response_model=AnswerResponse)
async def ask(
    request: Request,
    query: str = Query(..., min_length=1, max_length=settings.max_query_length),
) -> AnswerResponse:
    """Answer a question using only the KB, via Azure AI Foundry.

    Rejects empty/whitespace and obvious prompt-injection queries with ``400``
    before any cloud call. Maps an LLM failure to ``502``.
    """
    query = query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query cannot be empty.")
    if is_injection(query):
        raise HTTPException(
            status_code=400, detail="Query contains disallowed content."
        )

    system_prompt = SYSTEM_INSTRUCTION_TEMPLATE.format(
        fallback=FALLBACK, source_text=request.app.state.source_text
    )

    try:
        answer = await azure.get_answer(
            endpoint=settings.azure_openai_endpoint,
            deployment=settings.azure_openai_deployment,
            api_key=settings.azure_openai_api_key,
            system_prompt=system_prompt,
            query=query,
            temperature=settings.azure_openai_temperature,
        )
    except AgentRunError as exc:
        # The provider's error text can name the deployment or echo the request;
        # keep it in the logs, not in the public response.
        logger.exception("Model call failed")
        raise HTTPException(status_code=502, detail="The model call failed.") from exc

    return AnswerResponse(answer=answer)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Liveness check that touches neither Notion nor the model."""
    return HealthResponse(status="ok")
