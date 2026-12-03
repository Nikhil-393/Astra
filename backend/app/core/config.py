from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "ASTRA-X API"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./astra_x.db"
    cors_origins: list[str] = ["http://localhost:5173"]
    simulator_api_key: str | None = None
    researcher_api_token: str | None = None
    approver_api_token: str | None = None
    admin_api_token: str | None = None
    model_artifact_dir: str = "models"
    max_query_range_days: int = 366
    max_request_body_bytes: int = 2_097_152
    rate_limit_per_minute: int = 300
    recovery_execution_timeout_seconds: int = 30

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        enable_decoding=False,
        extra="ignore",
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> str | list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator(
        "max_query_range_days",
        "max_request_body_bytes",
        "rate_limit_per_minute",
        "recovery_execution_timeout_seconds",
    )
    @classmethod
    def positive_limit(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Configuration limits must be positive.")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
