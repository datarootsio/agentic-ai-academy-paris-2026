"""Settings for the flooded-context harness."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from harness.data import DB_PATH


def _git_root() -> Path:
    """Walk up from this file to the enclosing git repo root.

    ``mcp-server-git`` needs a real repository to point ``--repository`` at. The
    check is ``(.git).exists()`` so it works in linked worktrees (where ``.git``
    is a file) as well as ordinary checkouts. Falls back to the backend dir.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            return parent
    return here.parents[2]


# The harness's ``solution/harness`` directory — a real, scoped subtree for the
# reference filesystem server to list (parents[2] is ``backend``, [3] its parent).
_HARNESS_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Harness configuration, read from the environment / ``.env``."""

    # Small-context Azure deployment that drives the agent (gpt-4o-mini by
    # default), called through the Responses API on the Azure v1 endpoint, so no
    # api_version is needed.
    azure_openai_endpoint: str | None = Field(
        default=None,
        validation_alias="AZURE_OPENAI_ENDPOINT",
    )
    azure_openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias="AZURE_OPENAI_API_KEY",
    )
    azure_openai_deployment: str | None = Field(
        default=None,
        validation_alias="AZURE_OPENAI_DEPLOYMENT",
    )

    # Reproducibility: temperature 0 makes a turn (near-)deterministic. The
    # Responses API has no ``seed``. Reasoning deployments (e.g. gpt-6-luna)
    # reject ``temperature``: leave HARNESS_TEMPERATURE blank and it is not sent.
    # ``max_tokens`` caps the reply.
    model_temperature: float | None = Field(
        default=0.0, validation_alias="HARNESS_TEMPERATURE"
    )
    max_tokens: int = Field(default=1024, validation_alias="HARNESS_MAX_TOKENS")

    # Local DuckDB beer catalog (built by assets/generate_beers.py). The token
    # bomb reads it directly; this is here for completeness / overrides.
    duckdb_path: Path = Field(default=DB_PATH, validation_alias="HARNESS_DUCKDB_PATH")

    # How big to make the mess.
    junk_server_count: int = Field(default=10, validation_alias="HARNESS_JUNK_SERVERS")
    junk_tool_count: int = Field(default=6, validation_alias="HARNESS_JUNK_TOOLS")
    bomb_row_count: int = Field(default=2000, validation_alias="HARNESS_BOMB_ROWS")

    # Real, credential-free reference servers (git / filesystem / time) mounted
    # alongside the junk. Off → only junk + bomb. The paths give git/fs something
    # real to operate on; beer questions must never route here (see INSTRUCTIONS).
    enable_reference_servers: bool = Field(
        default=True,
        validation_alias="HARNESS_REFERENCE_SERVERS",
    )
    git_repo_path: Path = Field(
        default_factory=_git_root,
        validation_alias="HARNESS_GIT_REPO",
    )
    fs_root: Path = Field(
        default=_HARNESS_ROOT,
        validation_alias="HARNESS_FS_ROOT",
    )

    # The two fixes, as feature flags (off = the broken baseline).
    tool_search: bool = Field(default=False, validation_alias="HARNESS_TOOL_SEARCH")
    code_mode: bool = Field(default=False, validation_alias="HARNESS_CODE_MODE")

    # The model's real context window — the budget bar's *limit*. Default is
    # gpt-4o-mini's 128K, so the ~300K bomb genuinely overflows the model; an
    # actual overflow reconciles this to the maximum the 400 error body reports,
    # when it reports one (the Responses API's overflow body does not).
    context_window_tokens: int = Field(
        default=128_000,
        validation_alias="HARNESS_CONTEXT_WINDOW",
    )

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("model_temperature", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """Treat a blank ``HARNESS_TEMPERATURE`` as *unset* (``None``).

        ``.env.example`` documents leaving it blank for reasoning deployments,
        which reject ``temperature``; blank must then mean "do not send it".
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def azure_is_configured(self) -> bool:
        """True when there's enough Azure config to actually run the agent."""
        return bool(
            self.azure_openai_endpoint
            and self.azure_openai_api_key
            and self.azure_openai_deployment
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached harness settings."""
    return Settings()
