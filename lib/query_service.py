"""Read-only SQL query validation and execution business logic."""

from datetime import date, datetime
from decimal import Decimal
import logging
import re
import time
from typing import Any

import oracledb

from lib.exceptions import DatabaseUnavailableError, InvalidQueryError, QueryExecutionError
from lib.oracle_client import OracleClient

logger = logging.getLogger(__name__)

READ_ONLY_LEADERS = frozenset({"SELECT", "WITH"})

FORBIDDEN_KEYWORDS = frozenset(
    {
        "ALTER",
        "BEGIN",
        "CALL",
        "COMMENT",
        "COMMIT",
        "CREATE",
        "DECLARE",
        "DELETE",
        "DROP",
        "EXEC",
        "EXECUTE",
        "EXPLAIN",
        "GRANT",
        "INSERT",
        "INTO",
        "LOCK",
        "MERGE",
        "REVOKE",
        "ROLLBACK",
        "SAVEPOINT",
        "SET",
        "TRUNCATE",
        "UPDATE",
    }
)

_KEYWORD_TOKEN = re.compile(r"[A-Z0-9_$#]+")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", flags=re.DOTALL)
_LINE_COMMENT = re.compile(r"--[^\n]*")


def validate_query(sql: str) -> str:
    """Validate a read-only query and return it ready for execution.

    Only single ``SELECT`` (or ``WITH ... SELECT``) statements are accepted. DML/DDL
    keywords, multiple statements, and empty queries are rejected. A single trailing
    semicolon is stripped so the statement can be executed.
    """
    if not sql.strip():
        raise InvalidQueryError("Query must not be empty")
    cleaned = sql.rstrip()
    if cleaned.endswith(";"):
        cleaned = cleaned.rstrip(";").rstrip()
    if ";" in cleaned:
        raise InvalidQueryError("Only a single SQL statement is allowed")
    analyzed = _strip_comments(cleaned)
    if not analyzed.strip():
        raise InvalidQueryError("Query contains no SQL statement")
    tokens = _KEYWORD_TOKEN.findall(analyzed.upper())
    if not tokens or tokens[0] not in READ_ONLY_LEADERS:
        raise InvalidQueryError("Only read-only SELECT queries are allowed")
    for keyword in tokens:
        if keyword in FORBIDDEN_KEYWORDS:
            raise InvalidQueryError(f"Disallowed keyword in query: {keyword}")
    return cleaned


def execute_query(client: OracleClient, sql: str) -> dict[str, Any]:
    """Validate and execute a read-only SQL query, returning serialized rows."""
    start = time.perf_counter()
    query = validate_query(sql)
    logger.info(
        "Query request started",
        extra={"endpoint": "query", "sql": query},
    )
    try:
        result = client.execute_query(query)
    except oracledb.DatabaseError as exc:
        logger.warning(
            "Query execution failed",
            extra={
                "endpoint": "query",
                "outcome": "invalid_query",
                "duration_ms": _elapsed_ms(start),
            },
        )
        raise QueryExecutionError(str(exc)) from exc
    except oracledb.InterfaceError as exc:
        logger.warning(
            "Query execution failed",
            extra={
                "endpoint": "query",
                "outcome": "database_unavailable",
                "duration_ms": _elapsed_ms(start),
            },
        )
        raise DatabaseUnavailableError("Oracle connection lost during query execution") from exc
    rows = [[_serialize_value(value) for value in row] for row in result["rows"]]
    payload = {
        "columns": result["columns"],
        "rows": rows,
        "row_count": len(rows),
        "truncated": result["truncated"],
    }
    logger.info(
        "Query request succeeded",
        extra={
            "endpoint": "query",
            "row_count": len(rows),
            "truncated": result["truncated"],
            "outcome": "success",
            "duration_ms": _elapsed_ms(start),
        },
    )
    return payload


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _strip_comments(sql: str) -> str:
    """Return a copy of the SQL with ``--`` and ``/* */`` comments removed."""
    return _LINE_COMMENT.sub(" ", _BLOCK_COMMENT.sub(" ", sql))


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
