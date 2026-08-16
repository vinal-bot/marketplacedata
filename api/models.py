"""API request and response models."""

from typing import Any

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Database health check response."""

    status: str
    database: str
    connection: str


class ColumnMetadata(BaseModel):
    """Metadata for a single column of a table or view."""

    column_id: int
    column_name: str
    data_type: str
    data_length: int
    data_precision: int | None = None
    data_scale: int | None = None
    nullable: bool
    column_description: str | None = None


class SchemaResponse(BaseModel):
    """Schema response for a table or view."""

    table_name: str
    column_count: int
    columns: list[ColumnMetadata]


class QueryRequest(BaseModel):
    """Request body for executing a read-only SQL query."""

    sql: str


class QueryResponse(BaseModel):
    """Result of executing a read-only SQL query."""

    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
