"""Health check routes."""

import logging
from typing import cast

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from api.models import HealthResponse
from lib.exceptions import DatabaseUnavailableError
from lib.health_service import check_database
from lib.oracle_client import OracleClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


def get_client(request: Request) -> OracleClient:
    """Dependency that returns the application-wide Oracle client."""
    return cast(OracleClient, request.app.state.client)


@router.get("/database", response_model=HealthResponse)
def database_health(
    client: OracleClient = Depends(get_client),  # noqa: B008
) -> HealthResponse | JSONResponse:
    """Verify that the application can connect to the Oracle database."""
    try:
        result = check_database(client)
    except DatabaseUnavailableError:
        logger.warning("Health check failed: database unavailable")
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "database": "oracle", "connection": "failed"},
        )
    return HealthResponse(**result)
