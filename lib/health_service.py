"""Database health check business logic."""

import logging
import time

from lib.exceptions import DatabaseUnavailableError
from lib.oracle_client import OracleClient

logger = logging.getLogger(__name__)


def check_database(client: OracleClient) -> dict[str, str]:
    """Verify database connectivity and return a safe health result."""
    start = time.perf_counter()
    try:
        client.check_health()
    except DatabaseUnavailableError:
        logger.warning(
            "Database health check failed",
            extra={
                "endpoint": "health.database",
                "outcome": "failed",
                "duration_ms": _elapsed_ms(start),
            },
        )
        raise
    logger.info(
        "Database health check succeeded",
        extra={
            "endpoint": "health.database",
            "outcome": "success",
            "duration_ms": _elapsed_ms(start),
        },
    )
    return {"status": "healthy", "database": "oracle", "connection": "successful"}


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
