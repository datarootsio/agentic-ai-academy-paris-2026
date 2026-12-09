from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class AzureOpenAISettings(BaseModel):
    api_key: SecretStr | None = None
    endpoint: str | None = None
    model: str = "gpt-4.1-mini"

    @property
    def is_configured(self) -> bool:
        if self.api_key is None or self.endpoint is None:
            return False

        return bool(self.api_key.get_secret_value() and self.endpoint.strip())


class Settings(BaseSettings):
    app_name: str = "Candy Shop API"
    frontend_origin: str = Field(
        default="http://localhost:5173",
        validation_alias=AliasChoices("FRONTEND_URL", "FRONTEND_ORIGIN"),
    )
    azure_openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_API_KEY"),
    )
    azure_openai_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_ENDPOINT"),
    )
    azure_openai_model: str = Field(
        default="gpt-4.1-mini",
        validation_alias=AliasChoices(
            "AZURE_OPENAI_DEPLOYMENT",
            "AZURE_OPENAI_DEPLOYMENT_NAME",
            "AZURE_OPENAI_MODEL",
        ),
    )

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def azure_openai(self) -> AzureOpenAISettings:
        return AzureOpenAISettings(
            api_key=self.azure_openai_api_key,
            endpoint=self.azure_openai_endpoint,
            model=self.azure_openai_model,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
