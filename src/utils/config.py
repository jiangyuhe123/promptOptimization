"""Configuration management using Pydantic Settings."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_PROJECT_ROOT / ".env.example", _PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    llm_api_key: str = Field(default="", description="OpenAI-compatible LLM API key")
    llm_api_url: str = Field(default="", description="OpenAI-compatible LLM API base URL")
    llm_model: str = Field(default="", description="LLM model name")
    llm_timeout_seconds: float = Field(default=600.0, gt=0, description="Request timeout for LLM calls in seconds")
    llm_max_retries: int = Field(default=1, ge=0, le=5, description="Maximum retry count for LLM calls")

    log_level: str = Field(default="INFO", description="Logging level")
    api_host: str = Field(default="0.0.0.0", description="API host")
    api_port: int = Field(default=8000, ge=1, le=65535, description="API port")

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_url.strip() and self.llm_model.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
