"""MCP server settings loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class McpSettings(BaseSettings):
    """Settings describing how the MCP server reaches the marketplace API.

    Values are read from the ``API_HOST`` and ``API_PORT`` environment variables
    (or a local ``.env`` file). ``API_HOST`` may be a DNS name later.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_host: str = "127.0.0.1"
    api_port: int = 8000
