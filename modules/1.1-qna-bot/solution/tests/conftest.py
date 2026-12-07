"""Shared test setup.

Supplies dummy values for the env vars that ``qna_bot.main.Settings`` requires
at import time, so the suite imports without a real ``.env``. No external
services are ever contacted: the Notion scrape and the Azure OpenAI boundary
are mocked in the individual tests, and real model requests are blocked
outright.
"""

import os

from pydantic_ai import models

os.environ.setdefault("AZURE_OPENAI_ENDPOINT", "https://example.test")
os.environ.setdefault("AZURE_OPENAI_DEPLOYMENT", "gpt-test")
os.environ.setdefault("AZURE_OPENAI_API_KEY", "test-openai-key")

# Hard-block accidental real model requests; tests inject TestModel/FunctionModel.
# Pydantic AI raises if a live request is attempted while this is False.
models.ALLOW_MODEL_REQUESTS = False
