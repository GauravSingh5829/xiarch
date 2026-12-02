"""Application configuration loaded from environment variables and .env files."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the repo-auditor-agent."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    github_token: SecretStr | None = Field(default=None, validation_alias="GITHUB_TOKEN")
    model_name: str = Field(default="gemini-2.5-flash", validation_alias="MODEL_NAME")
    request_timeout_seconds: float = Field(
        default=30.0, gt=0.0, validation_alias="REQUEST_TIMEOUT_SECONDS"
    )
    max_retries: int = Field(default=3, ge=1, validation_alias="MAX_RETRIES")
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    runs_dir: Path = Field(default=Path("runs"), validation_alias="RUNS_DIR")
    max_file_size_bytes: int = Field(
        default=200 * 1024, gt=0, validation_alias="MAX_FILE_SIZE_BYTES"
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
