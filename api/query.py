"""Query routes."""

import logging
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Request

from api.models import QueryRequest, QueryResponse
from lib.exceptions import DatabaseUnavailableError, InvalidQueryError, QueryExecutionError
from lib.oracle_client import OracleClient
from lib.query_service import execute_query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/query", tags=["query"])


def get_client(request: Request) -> OracleClient:
    """Dependency that returns the application-wide Oracle client."""
    return cast(OracleClient, request.app.state.client)


@router.post("", response_model=QueryResponse)
def run_query(
    body: QueryRequest,
    client: OracleClient = Depends(get_client),  # noqa: B008
) -> QueryResponse:
    """Execute a validated read-only SQL query and return its results."""
    try:
        result = execute_query(client, body.sql)
    except InvalidQueryError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid query: {exc}") from exc
    except QueryExecutionError as exc:
        logger.warning("Query request failed: invalid SQL")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DatabaseUnavailableError as exc:
        logger.warning("Query request failed: database unavailable")
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return QueryResponse(**result)
