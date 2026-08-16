"""Table and view schema business logic."""

import logging
import re
import time
from typing import Any

from lib.exceptions import InvalidTableNameError, TableNotFoundError
from lib.oracle_client import OracleClient

logger = logging.getLogger(__name__)

SAFE_IDENTIFIER = re.compile(r"^[A-Z0-9_$#]+$")


def validate_table_name(table_name: str) -> str:
    """Validate a table or view name and return it uppercased.

    Only Oracle-safe identifiers are allowed: uppercase letters, numbers, underscores, dollar
    signs, and hash signs.
    """
    upper = table_name.upper()
    if not SAFE_IDENTIFIER.fullmatch(upper):
        raise InvalidTableNameError(f"Invalid table or view name: {table_name!r}")
    return upper


def get_schema(client: OracleClient, table_name: str) -> dict[str, Any]:
    """Return the ordered column metadata for a table or view."""
    start = time.perf_counter()
    upper = validate_table_name(table_name)
    logger.info(
        "Schema request started",
        extra={"endpoint": "schema", "table_name": upper},
    )
    rows = client.get_table_columns(upper)
    if not rows:
        logger.warning(
            "Schema request returned no columns",
            extra={
                "endpoint": "schema",
                "table_name": upper,
                "outcome": "not_found",
                "duration_ms": _elapsed_ms(start),
            },
        )
        raise TableNotFoundError(f"No columns found for table or view: {upper}")
    columns = [_map_column(row) for row in rows]
    logger.info(
        "Schema request succeeded",
        extra={
            "endpoint": "schema",
            "table_name": upper,
            "column_count": len(columns),
            "outcome": "success",
            "duration_ms": _elapsed_ms(start),
        },
    )
    return {"table_name": upper, "column_count": len(columns), "columns": columns}


def _map_column(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "column_id": row["COLUMN_ID"],
        "column_name": row["COLUMN_NAME"],
        "data_type": row["DATA_TYPE"],
        "data_length": row["DATA_LENGTH"],
        "data_precision": row["DATA_PRECISION"],
        "data_scale": row["DATA_SCALE"],
        "nullable": row["NULLABLE"] == "Y",
        "column_description": row["COLUMN_DESCRIPTION"],
    }


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
