from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class AzureOpenAISettings(BaseModel):
    """Chat (generation) settings; served by the Responses API, no api_version."""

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


class AzureOpenAIEmbeddingSettings(BaseModel):
    api_key: SecretStr | None = None
    endpoint: str | None = None
    deployment: str | None = None
    api_version: str | None = None
    dimensions: int = 1536

    @property
    def is_configured(self) -> bool:
        return bool(
            self.api_key
            and self.api_key.get_secret_value()
            and self.endpoint
            and self.deployment
        )


class PostgresSettings(BaseModel):
    host: str | None = None
    port: int = 5432
    database: str = "postgres"
    user: str | None = None
    password: SecretStr | None = None

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.user)


class RetrievalSettings(BaseModel):
    """Tunable knobs for hybrid retrieval (weighted RRF + rerank)."""

    semantic_weight: float = 0.4
    lexical_weight: float = 0.6
    rrf_k: int = 60
    arm_limit: int = 50  # candidates pulled from each arm before fusion
    candidate_count: int = 40  # fused candidates handed to the reranker
    rerank_enabled: bool = True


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
    # Only a fallback for the embeddings client; chat uses the v1 Responses API.
    azure_openai_api_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_OPENAI_API_VERSION", "OPENAI_API_VERSION"),
    )
    azure_openai_embedding_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "AZURE_OPENAI_EMBEDDING_ENDPOINT",
            "AZURE_OPENAI_EMBEDDINGS_ENDPOINT",
        ),
    )
    azure_openai_embedding_deployment: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
            "AZURE_OPENAI_EMBEDDINGS_DEPLOYMENT",
        ),
    )
    azure_openai_embedding_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "AZURE_OPENAI_EMBEDDING_MODEL",
            "AZURE_OPENAI_EMBEDDINGS_MODEL",
        ),
    )
    azure_openai_embedding_api_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "AZURE_OPENAI_EMBEDDING_API_VERSION",
            "AZURE_OPENAI_EMBEDDINGS_API_VERSION",
        ),
    )
    azure_openai_embedding_dimensions: int = Field(
        default=1536,
        validation_alias=AliasChoices(
            "AZURE_OPENAI_EMBEDDING_DIMENSIONS",
            "AZURE_OPENAI_EMBEDDINGS_DIMENSIONS",
        ),
    )
    pg_host: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PGHOST"),
    )
    pg_port: int = Field(default=5432, validation_alias=AliasChoices("PGPORT"))
    pg_database: str = Field(
        default="postgres",
        validation_alias=AliasChoices("PGDATABASE"),
    )
    pg_user: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PGUSER"),
    )
    pg_password: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("PGPASSWORD"),
    )
    retrieval_semantic_weight: float = Field(
        default=0.4,
        validation_alias=AliasChoices("RETRIEVAL_SEMANTIC_WEIGHT"),
    )
    retrieval_lexical_weight: float = Field(
        default=0.6,
        validation_alias=AliasChoices("RETRIEVAL_LEXICAL_WEIGHT"),
    )
    retrieval_rrf_k: int = Field(
        default=60,
        validation_alias=AliasChoices("RETRIEVAL_RRF_K"),
    )
    retrieval_arm_limit: int = Field(
        default=50,
        validation_alias=AliasChoices("RETRIEVAL_ARM_LIMIT"),
    )
    retrieval_candidate_count: int = Field(
        default=40,
        validation_alias=AliasChoices("RETRIEVAL_CANDIDATE_COUNT"),
    )
    retrieval_rerank_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("RETRIEVAL_RERANK_ENABLED"),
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

    @property
    def azure_openai_embeddings(self) -> AzureOpenAIEmbeddingSettings:
        return AzureOpenAIEmbeddingSettings(
            api_key=self.azure_openai_api_key,
            endpoint=self.azure_openai_embedding_endpoint,
            deployment=self.azure_openai_embedding_deployment,
            api_version=(
                self.azure_openai_embedding_api_version
                or self.azure_openai_api_version
            ),
            dimensions=self.azure_openai_embedding_dimensions,
        )

    @property
    def postgres(self) -> PostgresSettings:
        return PostgresSettings(
            host=self.pg_host,
            port=self.pg_port,
            database=self.pg_database,
            user=self.pg_user,
            password=self.pg_password,
        )

    @property
    def retrieval(self) -> RetrievalSettings:
        return RetrievalSettings(
            semantic_weight=self.retrieval_semantic_weight,
            lexical_weight=self.retrieval_lexical_weight,
            rrf_k=self.retrieval_rrf_k,
            arm_limit=self.retrieval_arm_limit,
            candidate_count=self.retrieval_candidate_count,
            rerank_enabled=self.retrieval_rerank_enabled,
        )

    @property
    def is_pg_configured(self) -> bool:
        return self.postgres.is_configured and self.azure_openai_embeddings.is_configured


@lru_cache
def get_settings() -> Settings:
    return Settings()
