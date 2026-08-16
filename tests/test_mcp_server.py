"""Tests for the MCP server package."""

import asyncio
from collections.abc import Callable
import json
from typing import cast

from fastapi.testclient import TestClient
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent
import pytest

from mcp_server.client import ApiBadRequestError, ApiClient, ApiNotFoundError, ApiUnavailableError
from mcp_server.config import McpSettings
import mcp_server.server
from mcp_server.server import build_server
from tests.conftest import FakePool


class FakeResponse:
    """Minimal stand-in for an httpx.Response."""

    def __init__(self, status_code: int, payload: dict[str, object]) -> None:
        self.status_code = status_code
        self.url = "http://127.0.0.1:8000/test"
        self._payload = payload

    def json(self) -> dict[str, object]:
        return self._payload


class FakeApiClient:
    """Duck-typed stand-in for mcp_server.server.client."""

    def health(self) -> dict[str, object]:
        return {"status": "healthy"}

    def schema(self, table_name: str) -> dict[str, object]:
        return {"table_name": table_name.upper(), "column_count": 1, "columns": []}

    def query(self, sql: str) -> dict[str, object]:
        return {"columns": [], "rows": [], "row_count": 0, "truncated": False, "sql": sql}


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("API_HOST", raising=False)
    monkeypatch.delenv("API_PORT", raising=False)
    settings = McpSettings()
    assert settings.api_host == "127.0.0.1"
    assert settings.api_port == 8000


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_HOST", "api.example.com")
    monkeypatch.setenv("API_PORT", "9000")
    settings = McpSettings()
    assert settings.api_host == "api.example.com"
    assert settings.api_port == 9000


def test_health_success(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        assert url == "http://127.0.0.1:8000/health/database"
        return FakeResponse(200, {"status": "healthy"})

    monkeypatch.setattr(httpx, "get", fake_get)
    client = ApiClient(McpSettings())
    assert client.health() == {"status": "healthy"}


def test_schema_success(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"table_name": "SALES_ALL_VIEW", "column_count": 2, "columns": []}

    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        assert url == "http://127.0.0.1:8000/schema/SALES_ALL_VIEW"
        return FakeResponse(200, payload)

    monkeypatch.setattr(httpx, "get", fake_get)
    client = ApiClient(McpSettings())
    assert client.schema("SALES_ALL_VIEW") == payload


def test_query_success(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        "columns": ["SALES_SOURCE"],
        "rows": [["BLINKIT", 100.0]],
        "row_count": 1,
        "truncated": False,
    }

    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        assert url == "http://127.0.0.1:8000/query"
        assert kwargs["json"] == {"sql": "SELECT SALES_SOURCE FROM SALES_ALL_VIEW"}
        return FakeResponse(200, payload)

    monkeypatch.setattr(httpx, "post", fake_post)
    client = ApiClient(McpSettings())
    assert client.query("SELECT SALES_SOURCE FROM SALES_ALL_VIEW") == payload


def test_query_bad_request_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        return FakeResponse(400, {"detail": "Invalid query: Disallowed keyword in query: DROP"})

    monkeypatch.setattr(httpx, "post", fake_post)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiBadRequestError, match="Disallowed keyword in query"):
        client.query("SELECT 1 FROM dual")


def test_query_bad_request_missing_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        return FakeResponse(400, {"message": "nope"})

    monkeypatch.setattr(httpx, "post", fake_post)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiBadRequestError, match="Bad request from"):
        client.query("SELECT 1 FROM dual")


def test_query_bad_request_non_json(monkeypatch: pytest.MonkeyPatch) -> None:
    class NonJsonResponse:
        status_code = 400
        url = "http://127.0.0.1:8000/query"

        def json(self) -> dict[str, object]:
            raise ValueError("not json")

    def fake_post(url: str, **kwargs: object) -> NonJsonResponse:
        return NonJsonResponse()

    monkeypatch.setattr(httpx, "post", fake_post)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiBadRequestError, match="Bad request from"):
        client.query("SELECT 1 FROM dual")


def test_query_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", fake_post)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiUnavailableError):
        client.query("SELECT 1 FROM dual")


def test_not_found_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        return FakeResponse(404, {})

    monkeypatch.setattr(httpx, "get", fake_get)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiNotFoundError):
        client.health()


def test_unexpected_status_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        return FakeResponse(503, {})

    monkeypatch.setattr(httpx, "get", fake_get)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiUnavailableError):
        client.health()


def test_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kwargs: object) -> FakeResponse:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "get", fake_get)
    client = ApiClient(McpSettings())
    with pytest.raises(ApiUnavailableError):
        client.health()


def call_tool(mcp: FastMCP, name: str, arguments: dict[str, object]) -> dict[str, object]:
    """Invoke an MCP tool and return its structured JSON result."""
    result = cast(
        tuple[list[TextContent], dict[str, object]],
        asyncio.run(mcp.call_tool(name, arguments)),
    )
    return cast(dict[str, object], json.loads(result[0][0].text))


def test_health_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.server, "client", FakeApiClient())
    mcp, _ = build_server()
    assert call_tool(mcp, "health", {}) == {"status": "healthy"}


def test_get_table_schema_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.server, "client", FakeApiClient())
    mcp, _ = build_server()
    result = call_tool(mcp, "get_table_schema", {"table_name": "sales_all_view"})
    assert result == {"table_name": "SALES_ALL_VIEW", "column_count": 1, "columns": []}


def test_execute_query_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.server, "client", FakeApiClient())
    mcp, _ = build_server()
    result = call_tool(mcp, "execute_query", {"sql": "SELECT SALES_SOURCE FROM SALES_ALL_VIEW"})
    assert result["sql"] == "SELECT SALES_SOURCE FROM SALES_ALL_VIEW"
    assert result["row_count"] == 0


def test_sales_data_flow_through_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server.server, "client", FakeApiClient())
    mcp, _ = build_server()

    schema = call_tool(mcp, "get_table_schema", {"table_name": "SALES_ALL_VIEW"})
    assert schema["table_name"] == "SALES_ALL_VIEW"

    sql = (
        "SELECT SALES_SOURCE, SUM(SALES_VALUE) AS TOTAL FROM SALES_ALL_VIEW GROUP BY SALES_SOURCE"
    )
    data = call_tool(mcp, "execute_query", {"sql": sql})
    assert data["sql"] == sql


def test_mcp_endpoint_mounted(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    headers = {"Host": "127.0.0.1:8000"}
    pool = FakePool()
    with test_app(pool) as client:
        response = client.get("/mcp", headers=headers)
        unknown_response = client.get("/nope", headers=headers)
    assert response.status_code == 406
    assert unknown_response.status_code == 404
