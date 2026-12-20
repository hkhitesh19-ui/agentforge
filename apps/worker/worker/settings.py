from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    database_url: str = (
        "postgresql+asyncpg://agentforge:agentforge_local_dev@localhost:5432/agentforge"
    )
    log_level: str = "INFO"
    poll_timeout_seconds: int = 5
