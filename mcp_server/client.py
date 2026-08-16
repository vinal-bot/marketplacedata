"""Read-only HTTP client for the marketplace API."""

import logging
from typing import Any, cast
from urllib.parse import quote

import httpx

from mcp_server.config import McpSettings

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10.0


class ApiClientError(RuntimeError):
    """Base class for marketplace API client errors."""


class ApiNotFoundError(ApiClientError):
    """Raised when the API responds with HTTP 404."""


class ApiBadRequestError(ApiClientError):
    """Raised when the API responds with HTTP 400 (e.g. an invalid query)."""


class ApiUnavailableError(ApiClientError):
    """Raised when the API is unreachable or returns an unexpected status."""


class ApiClient:
    """Thin client for the read-only marketplace API endpoints."""

    def __init__(self, settings: McpSettings) -> None:
        self._base_url = f"http://{settings.api_host}:{settings.api_port}"

    def health(self) -> dict[str, Any]:
        """Return the API health check result."""
        return self._get_json("/health/database")

    def schema(self, table_name: str) -> dict[str, Any]:
        """Return the column metadata of an Oracle table or view."""
        return self._get_json(f"/schema/{quote(table_name)}")

    def query(self, sql: str) -> dict[str, Any]:
        """Execute a read-only SQL query and return its results."""
        return self._post_json("/query", {"sql": sql})

    def _get_json(self, path: str) -> dict[str, Any]:
        try:
            response = httpx.get(f"{self._base_url}{path}", timeout=REQUEST_TIMEOUT_SECONDS)
        except httpx.HTTPError as exc:
            raise ApiUnavailableError(f"Could not reach the marketplace API at {path}") from exc
        return self._decode(response)

    def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = httpx.post(
                f"{self._base_url}{path}", json=payload, timeout=REQUEST_TIMEOUT_SECONDS
            )
        except httpx.HTTPError as exc:
            raise ApiUnavailableError(f"Could not reach the marketplace API at {path}") from exc
        return self._decode(response)

    def _decode(self, response: httpx.Response) -> dict[str, Any]:
        if response.status_code == 404:
            raise ApiNotFoundError(f"Not found: {response.url}")
        if response.status_code == 400:
            raise ApiBadRequestError(_error_detail(response))
        if response.status_code != 200:
            raise ApiUnavailableError(
                f"Unexpected status code {response.status_code} from {response.url}"
            )
        return cast(dict[str, Any], response.json())


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"Bad request from {response.url}"
    if isinstance(body, dict) and "detail" in body:
        return str(body["detail"])
    return f"Bad request from {response.url}"
