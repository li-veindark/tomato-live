"""All settings come from environment variables (or a local .env file).

Secrets have no defaults on purpose: the app refuses to start without them,
so a deployment can never run with a made-up secret.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Connections
    database_url: str = "postgresql+psycopg://tomato:tomato@localhost:5432/tomato"
    redis_url: str = "redis://localhost:6379/0"

    # Secrets (required)
    jwt_secret: str
    webhook_secret: str  # brief: must be whsec_aiopen_r2_test on the deployment

    # Test hooks: POST /api/eval/actors only works when this is true
    eval_enabled: bool = False

    # AI support (M7)
    ai_api_key: str = ""
    ai_model: str = ""

    # Worker
    worker_poll_seconds: float = 0.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
