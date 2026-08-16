"""Shared test fixtures and database-layer fakes."""

from collections.abc import Callable
import os
from typing import Any

os.environ.setdefault("ORACLE_USERNAME", "test_user")
os.environ.setdefault("ORACLE_PASSWORD", "test_password")
os.environ.setdefault("ORACLE_DSN", "test_dsn")

from fastapi.testclient import TestClient
import oracledb
import pytest

from lib.settings import Settings
from main import create_app

DEFAULT_SETTINGS = Settings(
    username="test_user",
    password="test_password",
    dsn="test_dsn",
    connect_retry_count=2,
    connect_retry_delay=0,
)


class FakeCursor:
    """Records SQL executions and returns configured rows."""

    def __init__(
        self,
        rows: list[tuple[Any, ...]] | None = None,
        fetch_error: Exception | None = None,
        execute_error: Exception | None = None,
        description: list[Any] | None = None,
    ) -> None:
        self._rows = rows or []
        self._fetch_error = fetch_error
        self._execute_error = execute_error
        self.description = description
        self.executed: list[tuple[str, dict[str, Any] | None]] = []

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        if self._execute_error is not None:
            raise self._execute_error
        self.executed.append((sql, params))

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._fetch_error is not None:
            raise self._fetch_error
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        if self._fetch_error is not None:
            raise self._fetch_error
        return self._rows

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        if self._fetch_error is not None:
            raise self._fetch_error
        return self._rows[:size]

    def close(self) -> None:
        pass


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> FakeCursor:
        return self._cursor


class FakePool:
    """Duck-typed stand-in for an oracledb connection pool."""

    def __init__(
        self,
        conn: FakeConnection | None = None,
        acquire_error: Exception | None = None,
    ) -> None:
        self._conn = conn or FakeConnection(FakeCursor(rows=[(1,)]))
        self._acquire_error = acquire_error
        self.closed = False
        self.released: list[FakeConnection] = []

    def acquire(self) -> FakeConnection:
        if self._acquire_error is not None:
            raise self._acquire_error
        return self._conn

    def release(self, conn: FakeConnection) -> None:
        self.released.append(conn)

    def close(self) -> None:
        self.closed = True

    @property
    def operations(self) -> list[tuple[str, dict[str, Any] | None]]:
        return self._conn._cursor.executed


@pytest.fixture
def patch_create_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[FakePool | Exception], FakePool | Exception]:
    """Replace oracledb.create_pool with a fake that returns a pool or raises an error."""

    def _patch(pool_or_error: FakePool | Exception) -> FakePool | Exception:
        def create_pool(**kwargs: Any) -> FakePool:
            if isinstance(pool_or_error, Exception):
                raise pool_or_error
            return pool_or_error

        monkeypatch.setattr(oracledb, "create_pool", create_pool)
        return pool_or_error

    return _patch


@pytest.fixture
def test_app(
    patch_create_pool: Callable[[FakePool | Exception], FakePool | Exception],
) -> Callable[..., TestClient]:
    """Build a TestClient whose Oracle pool is replaced by the given fake."""

    def _make(
        pool_or_error: FakePool | Exception, raise_server_exceptions: bool = True
    ) -> TestClient:
        patch_create_pool(pool_or_error)
        return TestClient(
            create_app(settings=DEFAULT_SETTINGS),
            raise_server_exceptions=raise_server_exceptions,
        )

    return _make
