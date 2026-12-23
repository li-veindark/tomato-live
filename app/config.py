"""All settings come from environment variables (or a local .env file).

Secrets have no defaults on purpose: the app refuses to start without them,
so a deployment can never run with a made-up secret.
"""

from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Postgres. The URL is built from these parts, so the password may contain
    # any character (@ : / # %) without breaking the URL.
    postgres_user: str = "tomato"
    postgres_password: str = "tomato"
    postgres_db: str = "tomato"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    # Optional full URL, e.g. from a hosting provider. If set, it wins over the
    # parts above, and special characters in its password must be %-encoded.
    database_url: str = ""

    redis_url: str = "redis://localhost:6379/0"

    # Secrets (required)
    jwt_secret: str
    webhook_secret: str  # brief: must be whsec_aiopen_r2_test on the deployment

    # Payments: webhook amount / divisor = rupees. 1 if the provider sends rupees,
    # 100 if it sends paise. The brief doesn't state the unit; TODO: confirm with the organisers.
    payment_amount_divisor: Decimal = Field(default=Decimal("1"), gt=0)

    # Test hooks: POST /api/eval/actors only works when this is true
    eval_enabled: bool = False

    # AI support (M7)
    ai_api_key: str = ""
    ai_model: str = ""

    # Worker
    worker_poll_seconds: float = 0.5

    @property
    def sqlalchemy_url(self) -> str | URL:
        """DATABASE_URL if given, else a URL built safely from the POSTGRES_* parts."""
        if self.database_url:
            return self.database_url
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
