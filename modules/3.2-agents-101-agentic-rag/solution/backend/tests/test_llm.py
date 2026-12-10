"""Offline tests for the Azure chat-model builder (no network calls)."""

import pytest
from pydantic import SecretStr
from pydantic_ai.models.openai import OpenAIResponsesModel

from app.config import AzureOpenAISettings
from app.services.llm import azure_v1_base_url, build_chat_model


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://res.openai.azure.com",
        "https://res.openai.azure.com/",
        "https://res.openai.azure.com/openai/v1",
        "https://res.openai.azure.com/openai/v1/",
    ],
)
def test_azure_v1_base_url_normalises_endpoint(endpoint: str) -> None:
    """Both the bare resource endpoint and the v1 form map to the v1 base URL."""
    assert azure_v1_base_url(endpoint) == "https://res.openai.azure.com/openai/v1/"


def test_build_chat_model_uses_responses_api_on_v1_endpoint() -> None:
    """The chat model talks to the deployment through the v1 Responses API."""
    settings = AzureOpenAISettings(
        api_key=SecretStr("test-key"),
        endpoint="https://res.openai.azure.com/",
        deployment="gpt-4.1-mini",
    )

    model = build_chat_model(settings)

    assert isinstance(model, OpenAIResponsesModel)
    assert model.model_name == "gpt-4.1-mini"
    assert model.base_url == "https://res.openai.azure.com/openai/v1/"


def test_build_chat_model_requires_configuration() -> None:
    """A missing deployment fails fast with a clear message."""
    settings = AzureOpenAISettings(
        api_key=SecretStr("test-key"), endpoint="https://res.openai.azure.com/"
    )

    with pytest.raises(RuntimeError, match="AZURE_OPENAI_DEPLOYMENT"):
        build_chat_model(settings)
