"""Schema routes."""

import logging
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Request

from api.models import SchemaResponse
from lib.exceptions import DatabaseUnavailableError, InvalidTableNameError, TableNotFoundError
from lib.oracle_client import OracleClient
from lib.schema_service import get_schema

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/schema", tags=["schema"])


def get_client(request: Request) -> OracleClient:
    """Dependency that returns the application-wide Oracle client."""
    return cast(OracleClient, request.app.state.client)


@router.get("", response_model=SchemaResponse)
def table_schema_by_query(
    table_name: str,
    client: OracleClient = Depends(get_client),  # noqa: B008
) -> SchemaResponse:
    """Return the ordered column structure of an Oracle view or table."""
    return _schema_result(table_name, client)


@router.get("/{table_name}", response_model=SchemaResponse)
def table_schema(table_name: str, client: OracleClient = Depends(get_client)) -> SchemaResponse:  # noqa: B008
    """Return the ordered column structure of an Oracle view or table."""
    return _schema_result(table_name, client)


def _schema_result(table_name: str, client: OracleClient) -> SchemaResponse:
    try:
        result = get_schema(client, table_name)
    except InvalidTableNameError as exc:
        raise HTTPException(
            status_code=400, detail=f"Invalid table or view name: {table_name}"
        ) from exc
    except TableNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail=f"Table or view not found: {table_name.upper()}"
        ) from exc
    except DatabaseUnavailableError as exc:
        logger.warning("Schema request failed: database unavailable")
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return SchemaResponse(**result)
