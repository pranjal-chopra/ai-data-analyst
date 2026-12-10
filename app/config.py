"""Application settings, loaded from environment variables or a .env file."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    llm_provider: str = "anthropic"  # anthropic | openai
    llm_model: str = ""  # empty = provider default
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openai_base_url: str = ""
    # API
    app_api_key: str = ""  # if set, requests must send X-API-Key
    log_level: str = "INFO"

    # Upload limits
    max_upload_mb: int = 25
    max_files_per_session: int = 10
    max_rows_per_file: int = 1_000_000
    session_ttl_minutes: int = 120

    # Agent
    agent_max_steps: int = 6
    history_turns: int = 8
    llm_rows_preview: int = 30
    ui_rows_preview: int = 50

    # SQL
    result_row_limit: int = 5000
    query_timeout_s: int = 20
    cache_size: int = 128


@lru_cache
def get_settings() -> Settings:
    return Settings()
