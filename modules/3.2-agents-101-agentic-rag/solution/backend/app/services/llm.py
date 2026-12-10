"""Builders for the Azure OpenAI clients shared across services.

Centralising these keeps the chat-model construction identical for the main
agent and the reranker, and gives the Postgres catalog service one place to make
an embeddings client.
"""

from __future__ import annotations

from openai import AzureOpenAI
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.config import AzureOpenAIEmbeddingSettings, AzureOpenAISettings


def azure_v1_base_url(endpoint: str) -> str:
    """Return the Azure OpenAI *v1* base URL (``.../openai/v1/``) for ``endpoint``.

    Accepts either the bare resource endpoint (``https://<res>.openai.azure.com/``)
    or one that already ends in ``/openai/v1``, so both ``.env`` shapes work. The
    v1 surface needs no ``api_version`` and is where Azure serves the Responses API.
    """
    root = endpoint.rstrip("/").removesuffix("/openai/v1")
    return f"{root}/openai/v1/"


def build_chat_model(settings: AzureOpenAISettings) -> OpenAIResponsesModel:
    """Build the chat model used by the candy agent, the reranker, and the judge.

    Talks to the Azure deployment through the OpenAI **Responses API** on Azure's
    v1 endpoint, so Responses-only deployments work as well as gpt-4.1-mini.
    """
    if not settings.is_configured or settings.api_key is None:
        raise RuntimeError(
            "Azure OpenAI chat is not configured. Set AZURE_OPENAI_API_KEY, "
            "AZURE_OPENAI_ENDPOINT, and AZURE_OPENAI_DEPLOYMENT in backend/.env.",
        )

    return OpenAIResponsesModel(
        settings.deployment,
        provider=OpenAIProvider(
            base_url=azure_v1_base_url(settings.endpoint),
            api_key=settings.api_key.get_secret_value(),
        ),
    )


def build_embedding_client(settings: AzureOpenAIEmbeddingSettings) -> AzureOpenAI:
    if not settings.is_configured or settings.api_key is None:
        raise RuntimeError(
            "Azure OpenAI embeddings are not configured. Set "
            "AZURE_OPENAI_EMBEDDING_ENDPOINT and AZURE_OPENAI_EMBEDDING_DEPLOYMENT "
            "in backend/.env.",
        )

    return AzureOpenAI(
        api_key=settings.api_key.get_secret_value(),
        azure_endpoint=settings.endpoint or "",
        api_version=settings.api_version,
        timeout=60,
    )
