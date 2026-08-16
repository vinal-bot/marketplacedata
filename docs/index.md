# `marketplacedata` User Guide

## Installation

First, [install `uv`](https://docs.astral.sh/uv/getting-started/installation):

=== "macOS and Linux"

    ```bash
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

=== "Windows"

    ```powershell
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    ```

Then install the package and its dependencies:

```bash
uv sync
```

## Project Layout

The package is organized into two subpackages:

- `marketplacedata.lib` - core business logic, utility functions, and internal modules.
- `marketplacedata.api` - interface endpoints, routers, and application entry points.

## API Endpoints

| Method | Path                     | Description                                              |
|--------|--------------------------|----------------------------------------------------------|
| GET    | `/health/database`       | Verifies database connectivity via `SELECT 1 FROM dual`  |
| GET    | `/schema/{table_name}`   | Returns the ordered column structure of a view or table  |
| POST   | `/query`                 | Executes a validated read-only SQL query and returns rows|

The `/query` endpoint accepts a JSON body `{"sql": "<read-only query>"}` and only allows a single
`SELECT`/`WITH` statement. DML, DDL, PL/SQL, and multiple statements are rejected with `400`
before execution. Results are capped at `ORACLE_QUERY_MAX_ROWS` rows.

## Answering sales-data questions

The service is designed to be driven by an AI through the MCP server at `/mcp`:

1. Call the `get_table_schema` tool with `SALES_ALL_VIEW` to learn the available columns.
2. Generate a single read-only query from the schema and the user's question.
3. Call the `execute_query` tool to run it.
4. Use the returned rows to answer the user in natural language.

No sales queries are hardcoded; they are always generated from the schema and the question.