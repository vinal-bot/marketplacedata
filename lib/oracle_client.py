"""Oracle Autonomous Database client with connection pooling."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import time
from typing import Any

import oracledb

from lib.exceptions import DatabaseUnavailableError
from lib.settings import Settings

logger = logging.getLogger(__name__)

HEALTH_SQL = "SELECT 1 FROM dual"

SCHEMA_SQL = """SELECT
    c.COLUMN_ID,
    c.COLUMN_NAME,
    c.DATA_TYPE,
    c.DATA_LENGTH,
    c.DATA_PRECISION,
    c.DATA_SCALE,
    c.NULLABLE,
    cc.COMMENTS AS COLUMN_DESCRIPTION
FROM USER_TAB_COLUMNS c
LEFT JOIN USER_COL_COMMENTS cc
    ON c.TABLE_NAME = cc.TABLE_NAME
    AND c.COLUMN_NAME = cc.COLUMN_NAME
WHERE c.TABLE_NAME = :table_name
ORDER BY c.COLUMN_ID"""

_SCHEMA_COLUMNS = (
    "COLUMN_ID",
    "COLUMN_NAME",
    "DATA_TYPE",
    "DATA_LENGTH",
    "DATA_PRECISION",
    "DATA_SCALE",
    "NULLABLE",
    "COLUMN_DESCRIPTION",
)


class OracleClient:
    """Owns a reusable Oracle connection pool.

    All SQL executed by this client is read-only.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: Any = None

    @property
    def max_rows(self) -> int:
        """Maximum number of rows a query may return."""
        return self._settings.query_max_rows

    def initialize(self) -> None:
        """Create the connection pool, retrying according to the configured settings."""
        settings = self._settings
        attempts = 0
        while True:
            try:
                self._pool = oracledb.create_pool(
                    user=settings.username,
                    password=settings.password,
                    dsn=settings.dsn,
                    min=settings.pool_min,
                    max=settings.pool_max,
                    increment=settings.pool_increment,
                    **_wallet_options(settings),
                )
                logger.info(
                    "Oracle connection pool initialized",
                    extra={"pool_max": settings.pool_max},
                )
                return
            except Exception as exc:
                attempts += 1
                logger.exception(
                    "Oracle connection pool initialization failed",
                    extra={"attempt": attempts, "retry_count": settings.connect_retry_count},
                )
                if attempts >= settings.connect_retry_count:
                    raise DatabaseUnavailableError(
                        "Oracle connection pool could not be initialized"
                    ) from exc
                time.sleep(settings.connect_retry_delay)

    def close(self) -> None:
        """Close the connection pool, if one was created."""
        if self._pool is not None:
            self._pool.close()
            self._pool = None
            logger.info("Oracle connection pool closed")

    def check_health(self) -> bool:
        """Execute the minimal read-only validation query ``SELECT 1 FROM dual``."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(HEALTH_SQL)
            row = cursor.fetchone()
            cursor.close()
        if row is None or row[0] != 1:
            raise DatabaseUnavailableError("Health query returned an unexpected result")
        return True

    def get_table_columns(self, table_name: str) -> list[dict[str, Any]]:
        """Return the ordered column metadata for a table or view using a bind parameter."""
        with self._connection() as conn:
            cursor = conn.cursor()
            cursor.execute(SCHEMA_SQL, {"table_name": table_name})
            rows = cursor.fetchall()
            cursor.close()
        return [dict(zip(_SCHEMA_COLUMNS, row, strict=False)) for row in rows]

    def execute_query(self, sql: str) -> dict[str, Any]:
        """Execute a read-only query, capping the number of rows returned.

        Returns the result column names, the fetched rows, and whether the result was
        truncated at the configured ``query_max_rows`` limit.
        """
        with self._connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(sql)
                columns = [description[0] for description in cursor.description]
                rows = cursor.fetchmany(self.max_rows + 1)
            finally:
                cursor.close()
        truncated = len(rows) > self.max_rows
        if truncated:
            rows = rows[: self.max_rows]
        return {"columns": columns, "rows": rows, "truncated": truncated}

    @contextmanager
    def _connection(self) -> Iterator[Any]:
        """Acquire a connection from the pool and always release it."""
        if self._pool is None:
            raise DatabaseUnavailableError("Oracle connection pool is not initialized")
        try:
            conn = self._pool.acquire()
        except Exception as exc:
            raise DatabaseUnavailableError("Could not acquire Oracle connection") from exc
        try:
            yield conn
        finally:
            self._pool.release(conn)


def _wallet_options(settings: Settings) -> dict[str, str]:
    options: dict[str, str] = {}
    if settings.wallet_location is not None:
        options["config_dir"] = settings.wallet_location
        if settings.wallet_password is not None:
            options["wallet_password"] = settings.wallet_password
    return options
