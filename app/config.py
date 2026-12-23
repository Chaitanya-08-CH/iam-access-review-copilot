"""Settings read from the environment. The app does not start if a required value is missing."""

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32


def _long_enough(value: SecretStr) -> SecretStr:
    if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
        raise ValueError(f"must be at least {MIN_SECRET_LENGTH} characters")
    return value


def _is_postgresql(value: SecretStr) -> SecretStr:
    if not value.get_secret_value().startswith("postgresql+psycopg://"):
        raise ValueError("must start with postgresql+psycopg://")
    return value


class Settings(BaseSettings):
    # hide_input_in_errors keeps secret values out of start-up error messages.
    model_config = SettingsConfigDict(
        hide_input_in_errors=True, extra="ignore", env_ignore_empty=True
    )

    database_url: Annotated[SecretStr, AfterValidator(_is_postgresql)]
    secret_key: Annotated[SecretStr, AfterValidator(_long_enough)]
    cookie_secure: bool = True
    dormant_days: int = Field(default=90, ge=1)
    # AI drafts are off unless all three are set.
    ai_provider: Literal["anthropic"] | None = None
    ai_model: str | None = None
    ai_api_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    return Settings()
