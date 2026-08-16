"""Tests for the schema endpoint."""

from collections.abc import Callable

from fastapi.testclient import TestClient
import pytest

from tests.conftest import FakeConnection, FakeCursor, FakePool

ROWS = [
    (1, "ORDER_ID", "VARCHAR2", 100, None, None, "Y", "Unique marketplace order identifier"),
    (2, "AMOUNT", "NUMBER", 22, 10, 2, "N", None),
]


def test_schema_success(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=ROWS)))
    with test_app(pool) as client:
        response = client.get("/schema/SALES_ALL_VIEW")
    assert response.status_code == 200
    body = response.json()
    assert body["table_name"] == "SALES_ALL_VIEW"
    assert body["column_count"] == 2
    assert body["columns"][0] == {
        "column_id": 1,
        "column_name": "ORDER_ID",
        "data_type": "VARCHAR2",
        "data_length": 100,
        "data_precision": None,
        "data_scale": None,
        "nullable": True,
        "column_description": "Unique marketplace order identifier",
    }
    assert body["columns"][1]["nullable"] is False
    assert body["columns"][1]["column_description"] is None


def test_schema_lowercase_input_uppercased(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=ROWS)))
    with test_app(pool) as client:
        response = client.get("/schema/sales_all_view")
    assert response.status_code == 200
    assert response.json()["table_name"] == "SALES_ALL_VIEW"


def test_schema_query_param(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=ROWS)))
    with test_app(pool) as client:
        response = client.get("/schema", params={"table_name": "SALES_ALL_VIEW"})
    assert response.status_code == 200
    assert response.json()["table_name"] == "SALES_ALL_VIEW"


def test_schema_query_param_unknown_view_404(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=[])))
    with test_app(pool) as client:
        response = client.get("/schema", params={"table_name": "UNKNOWN_VIEW"})
    assert response.status_code == 404


def test_schema_uses_bind_parameter(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=ROWS)))
    with test_app(pool) as client:
        response = client.get("/schema/SALES_ALL_VIEW")
    assert response.status_code == 200
    sql, params = pool.operations[0]
    assert ":table_name" in sql
    assert params == {"table_name": "SALES_ALL_VIEW"}


@pytest.mark.parametrize(
    "bad_name",
    ["invalid-name", "has space", "bad'quote", "select *"],
)
def test_schema_invalid_name_400(
    test_app: Callable[[FakePool | Exception], TestClient],
    bad_name: str,
) -> None:
    pool = FakePool()
    with test_app(pool) as client:
        response = client.get(f"/schema/{bad_name}")
    assert response.status_code == 400
    assert pool.operations == []


def test_schema_unknown_view_404(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=[])))
    with test_app(pool) as client:
        response = client.get("/schema/UNKNOWN_VIEW")
    assert response.status_code == 404


def test_schema_database_unavailable_503(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(acquire_error=RuntimeError("ORA-12170: TNS:Connect timeout occurred"))
    with test_app(pool) as client:
        response = client.get("/schema/SALES_ALL_VIEW")
    assert response.status_code == 503


def test_schema_unexpected_error_500(
    test_app: Callable[..., TestClient],
) -> None:
    pool = FakePool(conn=FakeConnection(FakeCursor(fetch_error=RuntimeError("boom"))))
    with test_app(pool, raise_server_exceptions=False) as client:
        response = client.get("/schema/SALES_ALL_VIEW")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
