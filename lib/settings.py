"""Application settings loaded from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Oracle database connection settings.

    Credentials are read from the ``ORACLE_*`` environment variables (or a local ``.env`` file).
    """

    model_config = SettingsConfigDict(env_file=".env", env_prefix="ORACLE_", extra="ignore")

    username: str
    password: str
    dsn: str
    wallet_location: str | None = None
    wallet_password: str | None = None
    connect_retry_count: int = Field(default=20, ge=1)
    connect_retry_delay: int = Field(default=3, ge=0)
    pool_min: int = Field(default=1, ge=1)
    pool_max: int = Field(default=5, ge=1)
    pool_increment: int = Field(default=1, ge=1)
    query_max_rows: int = Field(default=1000, ge=1)
