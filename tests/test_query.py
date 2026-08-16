"""Tests for the query endpoint and query service."""

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
import oracledb
import pytest
from typing_extensions import override

from lib.exceptions import DatabaseUnavailableError, InvalidQueryError, QueryExecutionError
from lib.oracle_client import OracleClient
from lib.query_service import _serialize_value, execute_query, validate_query
from lib.settings import Settings
from main import create_app
from tests.conftest import DEFAULT_SETTINGS, FakeConnection, FakeCursor, FakePool

DESCRIPTION = [("SALES_SOURCE",), ("SALES_VALUE",), ("SALES_DATE",)]

SALES_ROWS: list[tuple[object, ...]] = [
    ("BLINKIT", Decimal("1234.50"), datetime(2024, 1, 15, 10, 30, 0)),
    ("ZEPTO", Decimal("987.60"), datetime(2024, 1, 15, 11, 0, 0)),
]

SCHEMA_ROWS: list[tuple[object, ...]] = [
    (1, "SALES_SOURCE", "VARCHAR2", 7, None, None, "Y", "Source platform for the sale"),
    (2, "SALES_DATE", "DATE", 7, None, None, "Y", "Date the sale was recorded"),
    (3, "SALES_VALUE", "NUMBER", 22, None, None, "Y", "Total sales value"),
]


def query_pool(rows: list[tuple[object, ...]] | None = None) -> FakePool:
    return FakePool(
        conn=FakeConnection(FakeCursor(rows=rows or SALES_ROWS, description=DESCRIPTION))
    )


def test_query_success(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    sql = (
        "SELECT SALES_SOURCE, SUM(SALES_VALUE), MAX(SALES_DATE) "
        "FROM SALES_ALL_VIEW GROUP BY SALES_SOURCE"
    )
    with test_app(query_pool()) as client:
        response = client.post("/query", json={"sql": sql})
    assert response.status_code == 200
    body = response.json()
    assert body["columns"] == ["SALES_SOURCE", "SALES_VALUE", "SALES_DATE"]
    assert body["rows"] == [
        ["BLINKIT", 1234.5, "2024-01-15 10:30:00"],
        ["ZEPTO", 987.6, "2024-01-15 11:00:00"],
    ]
    assert body["row_count"] == 2
    assert body["truncated"] is False


def test_query_executes_validated_sql(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = query_pool()
    with test_app(pool) as client:
        response = client.post("/query", json={"sql": "SELECT * FROM SALES_ALL_VIEW;"})
    assert response.status_code == 200
    sql, params = pool.operations[0]
    assert sql == "SELECT * FROM SALES_ALL_VIEW"
    assert params is None


@pytest.mark.parametrize(
    ("bad_sql", "detail"),
    [
        ("", "Query must not be empty"),
        ("   ", "Query must not be empty"),
        ("-- just a comment\n", "Query contains no SQL statement"),
        ("/* only a block comment */", "Query contains no SQL statement"),
        ("UPDATE SALES_ALL_VIEW SET SALES_QTY = 0", "Only read-only SELECT queries are allowed"),
        ("SELECT 1 FROM dual; SELECT 2 FROM dual", "Only a single SQL statement is allowed"),
        (
            "INSERT INTO SALES_ALL_VIEW (ORDER_ID) VALUES (1)",
            "Only read-only SELECT queries are allowed",
        ),
        ("SELECT * FROM SALES_ALL_VIEW FOR UPDATE", "Disallowed keyword in query: UPDATE"),
        ("DELETE FROM SALES_ALL_VIEW", "Only read-only SELECT queries are allowed"),
        ("EXPLAIN PLAN FOR SELECT 1 FROM dual", "Only read-only SELECT queries are allowed"),
    ],
)
def test_query_validation_400(
    test_app: Callable[[FakePool | Exception], TestClient],
    bad_sql: str,
    detail: str,
) -> None:
    pool = query_pool()
    with test_app(pool) as client:
        response = client.post("/query", json={"sql": bad_sql})
    assert response.status_code == 400
    assert response.json() == {"detail": f"Invalid query: {detail}"}
    assert pool.operations == []


def test_query_with_comments_and_hints_allowed(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    sql = "/* hint */ SELECT -- a comment\n SALES_SOURCE FROM SALES_ALL_VIEW"
    with test_app(query_pool()) as client:
        response = client.post("/query", json={"sql": sql})
    assert response.status_code == 200


def test_query_with_cte_allowed(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    sql = (
        "WITH totals AS ("
        "SELECT SALES_SOURCE, SUM(SALES_VALUE) AS V FROM SALES_ALL_VIEW GROUP BY SALES_SOURCE"
        ") SELECT * FROM totals"
    )
    with test_app(query_pool()) as client:
        response = client.post("/query", json={"sql": sql})
    assert response.status_code == 200


def test_query_database_unavailable_503(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(acquire_error=RuntimeError("ORA-12170: TNS:Connect timeout occurred"))
    with test_app(pool) as client:
        response = client.post("/query", json={"sql": "SELECT 1 FROM dual"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_query_database_error_400(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(
        conn=FakeConnection(
            FakeCursor(
                execute_error=oracledb.DatabaseError("ORA-00942: table or view does not exist"),
                description=DESCRIPTION,
            )
        )
    )
    with test_app(pool) as client:
        response = client.post("/query", json={"sql": "SELECT * FROM MISSING_VIEW"})
    assert response.status_code == 400
    assert response.json() == {"detail": "ORA-00942: table or view does not exist"}


def test_query_interface_error_503(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    pool = FakePool(
        conn=FakeConnection(
            FakeCursor(
                execute_error=oracledb.InterfaceError("ORA-03114: not connected to ORACLE"),
                description=DESCRIPTION,
            )
        )
    )
    with test_app(pool) as client:
        response = client.post("/query", json={"sql": "SELECT 1 FROM dual"})
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}


def test_query_truncated_at_max_rows(
    patch_create_pool: Callable[[FakePool | Exception], FakePool | Exception],
) -> None:
    rows = [("A",), ("B",), ("C",)]
    pool = FakePool(conn=FakeConnection(FakeCursor(rows=rows, description=[("SALES_SOURCE",)])))
    patch_create_pool(pool)
    settings = Settings(
        username="u",
        password="p",
        dsn="d",
        connect_retry_count=2,
        connect_retry_delay=0,
        query_max_rows=2,
    )
    with TestClient(create_app(settings=settings)) as client:
        response = client.post("/query", json={"sql": "SELECT SALES_SOURCE FROM SALES_ALL_VIEW"})
    assert response.status_code == 200
    body = response.json()
    assert body["rows"] == [["A"], ["B"]]
    assert body["row_count"] == 2
    assert body["truncated"] is True


def test_validate_query_strips_trailing_semicolon() -> None:
    assert validate_query("SELECT 1 FROM dual;") == "SELECT 1 FROM dual"


def test_validate_query_rejects_none() -> None:
    with pytest.raises(InvalidQueryError):
        validate_query("")


def test_serialize_value() -> None:
    assert _serialize_value(datetime(2024, 1, 15, 10, 30, 0)) == "2024-01-15 10:30:00"
    assert _serialize_value(date(2024, 1, 15)) == "2024-01-15"
    assert _serialize_value(Decimal("12.50")) == 12.5
    assert _serialize_value("text") == "text"
    assert _serialize_value(None) is None
    assert _serialize_value(42) == 42


def test_execute_query_db_error() -> None:
    pool = FakePool(
        conn=FakeConnection(
            FakeCursor(execute_error=oracledb.DatabaseError("ORA-00904: invalid identifier"))
        )
    )
    client = OracleClient(DEFAULT_SETTINGS)
    client._pool = pool
    with pytest.raises(QueryExecutionError) as exc_info:
        execute_query(client, "SELECT * FROM SALES_ALL_VIEW")
    assert "ORA-00904" in str(exc_info.value)


def test_execute_query_interface_error() -> None:
    pool = FakePool(
        conn=FakeConnection(
            FakeCursor(execute_error=oracledb.InterfaceError("ORA-03114: not connected to ORACLE"))
        )
    )
    client = OracleClient(DEFAULT_SETTINGS)
    client._pool = pool
    with pytest.raises(DatabaseUnavailableError):
        execute_query(client, "SELECT 1 FROM dual")


def test_execute_query_success() -> None:
    client = OracleClient(DEFAULT_SETTINGS)
    client._pool = query_pool()
    result = execute_query(
        client, "SELECT SALES_SOURCE, SALES_VALUE, SALES_DATE FROM SALES_ALL_VIEW"
    )
    assert result["columns"] == ["SALES_SOURCE", "SALES_VALUE", "SALES_DATE"]
    assert result["row_count"] == 2
    assert result["truncated"] is False
    assert result["rows"][0][0] == "BLINKIT"
    assert isinstance(result["rows"][0][1], float)


class FlowCursor(FakeCursor):
    """Returns schema rows for schema requests and data rows for data queries."""

    def __init__(
        self,
        schema_rows: list[tuple[Any, ...]],
        data_rows: list[tuple[Any, ...]],
    ) -> None:
        super().__init__(rows=data_rows, description=[("SALES_SOURCE",), ("SALES_VALUE",)])
        self._schema_rows = schema_rows
        self._data_rows = data_rows

    @override
    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        super().execute(sql, params)
        if "USER_TAB_COLUMNS" in sql.upper():
            self._rows = self._schema_rows
        else:
            self._rows = self._data_rows


def test_sales_data_flow_end_to_end(
    test_app: Callable[[FakePool | Exception], TestClient],
) -> None:
    data_rows = [("BLINKIT", Decimal("1234.50")), ("ZEPTO", Decimal("987.60"))]
    pool = FakePool(conn=FakeConnection(FlowCursor(SCHEMA_ROWS, data_rows)))
    with test_app(pool) as client:
        schema_response = client.get("/schema/SALES_ALL_VIEW")
        assert schema_response.status_code == 200
        schema = schema_response.json()
        columns = [column["column_name"] for column in schema["columns"]]
        assert schema["column_count"] == len(columns)
        assert "SALES_SOURCE" in columns
        assert "SALES_VALUE" in columns

        sql = (
            "SELECT SALES_SOURCE, SUM(SALES_VALUE) AS TOTAL "
            "FROM SALES_ALL_VIEW GROUP BY SALES_SOURCE"
        )
        query_response = client.post("/query", json={"sql": sql})
        assert query_response.status_code == 200
        data = query_response.json()
        assert data["columns"] == ["SALES_SOURCE", "SALES_VALUE"]
        assert data["rows"] == [["BLINKIT", 1234.5], ["ZEPTO", 987.6]]
        assert data["row_count"] == 2
