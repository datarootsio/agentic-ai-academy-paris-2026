from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class AzureOpenAISettings(BaseModel):
    api_key: SecretStr | None = None
    endpoint: str | None = None
    deployment: str | None = None

    @property
    def is_configured(self) -> bool:
        return bool(
            self.api_key
            and self.api_key.get_secret_value()
            and self.endpoint
            and self.deployment
        )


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
    azure_openai_deployment: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_MODEL"),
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
            deployment=self.azure_openai_deployment,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
