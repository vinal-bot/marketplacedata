"""Tests for the database health check endpoint and Oracle client."""

from collections.abc import Callable
import json
import logging
import time

from fastapi.testclient import TestClient
import oracledb
import pytest

from lib.logging_config import JsonFormatter, configure_logging, request_id_var
from lib.oracle_client import OracleClient
from lib.settings import Settings
from tests.conftest import DEFAULT_SETTINGS, FakeConnection, FakeCursor, FakePool

HEALTHY_POOL = FakePool(conn=FakeConnection(FakeCursor(rows=[(1,)])))


def test_health_database_ok(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    with test_app(HEALTHY_POOL) as client:
        response = client.get("/health/database")
    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "database": "oracle",
        "connection": "successful",
    }


def test_health_database_failed_acquire(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(acquire_error=RuntimeError("ORA-12170: TNS:Connect timeout occurred"))
    with test_app(pool) as client:
        response = client.get("/health/database")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unhealthy",
        "database": "oracle",
        "connection": "failed",
    }


def test_health_database_failed_pool_init(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    with test_app(RuntimeError("ORA-12170: TNS:Connect timeout occurred")) as client:
        response = client.get("/health/database")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unhealthy",
        "database": "oracle",
        "connection": "failed",
    }


def test_health_database_unexpected_row(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=[])))
    with test_app(pool) as client:
        response = client.get("/health/database")
    assert response.status_code == 503


def test_request_id_header_passthrough(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    with test_app(HEALTHY_POOL) as client:
        response = client.get("/health/database", headers={"X-Request-ID": "req-123"})
    assert response.headers["X-Request-ID"] == "req-123"


def test_request_id_generated_when_missing(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    with test_app(HEALTHY_POOL) as client:
        response = client.get("/health/database")
    assert response.headers["X-Request-ID"]


def test_pool_initialized_and_closed_by_lifespan(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = HEALTHY_POOL
    with test_app(pool) as client:
        response = client.get("/health/database")
    assert response.status_code == 200
    assert pool.closed is True


def test_pool_init_retries_then_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        username="u",
        password="p",
        dsn="d",
        connect_retry_count=3,
        connect_retry_delay=2,
    )
    attempts = 0
    sleeps: list[int] = []

    def create_pool(**kwargs: object) -> FakePool:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("first attempt fails")
        return FakePool()

    def sleep(seconds: float) -> None:
        sleeps.append(int(seconds))

    monkeypatch.setattr(oracledb, "create_pool", create_pool)
    monkeypatch.setattr(time, "sleep", sleep)

    client = OracleClient(settings)
    client.initialize()
    client.close()

    assert attempts == 2
    assert sleeps == [2]


def test_pool_init_passes_wallet_options(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        username="u",
        password="p",
        dsn="d",
        wallet_location="/opt/wallet",
        wallet_password="wpass",
    )
    captured: dict[str, object] = {}

    def create_pool(**kwargs: object) -> FakePool:
        captured.update(kwargs)
        return FakePool()

    monkeypatch.setattr(oracledb, "create_pool", create_pool)
    client = OracleClient(settings)
    client.initialize()
    client.close()

    assert captured["config_dir"] == "/opt/wallet"
    assert captured["wallet_password"] == "wpass"
    assert captured["user"] == "u"
    assert captured["min"] == 1
    assert captured["max"] == 5
    assert captured["increment"] == 1


def test_pool_init_wallet_without_password(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        username="u",
        password="p",
        dsn="d",
        wallet_location="/opt/wallet",
    )
    captured: dict[str, object] = {}

    def create_pool(**kwargs: object) -> FakePool:
        captured.update(kwargs)
        return FakePool()

    monkeypatch.setattr(oracledb, "create_pool", create_pool)
    client = OracleClient(settings)
    client.initialize()

    assert captured["config_dir"] == "/opt/wallet"
    assert "wallet_password" not in captured


def test_client_close_without_pool() -> None:
    client = OracleClient(DEFAULT_SETTINGS)
    client.close()


def test_settings_defaults() -> None:
    settings = Settings(username="u", password="p", dsn="d")
    assert settings.connect_retry_count == 20
    assert settings.connect_retry_delay == 3
    assert settings.pool_min == 1
    assert settings.pool_max == 5
    assert settings.pool_increment == 1
    assert settings.query_max_rows == 1000
    assert settings.wallet_location is None
    assert settings.wallet_password is None


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORACLE_USERNAME", "env_user")
    monkeypatch.setenv("ORACLE_PASSWORD", "env_pass")
    monkeypatch.setenv("ORACLE_DSN", "env_dsn")
    settings = Settings()  # type: ignore[call-arg]
    assert settings.username == "env_user"
    assert settings.password == "env_pass"
    assert settings.dsn == "env_dsn"


def test_json_formatter_extra_fields() -> None:
    record = logging.LogRecord(
        "lib.oracle_client",
        logging.INFO,
        "lib/oracle_client.py",
        42,
        "pool initialized",
        (),
        None,
    )
    record.table_name = "SALES_ALL_VIEW"
    request_id_var.set("req-abc")
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "pool initialized"
    assert payload["request_id"] == "req-abc"
    assert payload["table_name"] == "SALES_ALL_VIEW"
    assert payload["logger"] == "lib.oracle_client"


def test_configure_logging() -> None:
    configure_logging()
    root = logging.getLogger()
    assert any(
        isinstance(handler, logging.StreamHandler) and isinstance(handler.formatter, JsonFormatter)
        for handler in root.handlers
    )
