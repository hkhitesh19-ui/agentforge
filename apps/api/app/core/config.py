"""Runtime configuration.

Everything comes from environment variables (or a local .env). The defaults
point at the docker-compose services and contain no real credentials.
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AgentForge API"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    database_url: str = (
        "postgresql+asyncpg://agentforge:agentforge_local_dev@localhost:5432/agentforge"
    )
    redis_url: str = "redis://localhost:6379/0"
    # Key management is disabled unless this is set. Empty means "not configured".
    admin_token: str | None = None
    api_cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.api_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
