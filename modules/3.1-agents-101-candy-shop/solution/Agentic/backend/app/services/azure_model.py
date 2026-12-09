"""Build the Azure OpenAI agent model on the Responses API."""

from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider

from app.config import AzureOpenAISettings


def azure_v1_base_url(endpoint: str) -> str:
    """Return the Azure OpenAI *v1* base URL (``.../openai/v1/``) for ``endpoint``.

    Accepts either the bare resource endpoint (``https://<res>.openai.azure.com/``)
    or one that already ends in ``/openai/v1``, so both ``.env`` shapes work. The
    v1 surface needs no ``api_version`` and serves the Responses API.
    """
    root = endpoint.rstrip("/").removesuffix("/openai/v1")
    return f"{root}/openai/v1/"


def build_azure_model(settings: AzureOpenAISettings) -> OpenAIResponsesModel:
    """Construct the deployment's model, talking to it through the Responses API.

    Newer Azure deployments (e.g. reasoning models) only serve the Responses API,
    while older ones such as gpt-4.1-mini serve both, so this works for either.
    """
    if (
        not settings.is_configured
        or settings.api_key is None
        or settings.endpoint is None
        or settings.deployment is None
    ):
        raise RuntimeError(
            "Azure OpenAI is not configured. Set AZURE_OPENAI_API_KEY, "
            "AZURE_OPENAI_ENDPOINT, and AZURE_OPENAI_DEPLOYMENT in backend/.env.",
        )
    provider = OpenAIProvider(
        base_url=azure_v1_base_url(settings.endpoint),
        api_key=settings.api_key.get_secret_value(),
    )
    return OpenAIResponsesModel(settings.deployment, provider=provider)
