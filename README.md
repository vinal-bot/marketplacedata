# marketplacedata

A small FastAPI service that connects to an Oracle Autonomous Database and exposes read-only
endpoints for a database health check, table/view column metadata, and read-only SQL queries.

## Endpoints

| Method | Path                     | Description                                              |
|--------|--------------------------|----------------------------------------------------------|
| GET    | `/health/database`       | Verifies database connectivity via `SELECT 1 FROM dual`  |
| GET    | `/schema/{table_name}`   | Returns the ordered column structure of a view or table  |
| POST   | `/query`                 | Executes a validated read-only SQL query and returns rows|

### Health check

```json
{
  "status": "healthy",
  "database": "oracle",
  "connection": "successful"
}
```

Returns `503` with a safe failure body when the database cannot be reached. Detailed errors are
logged internally only.

### Schema

```json
{
  "table_name": "SALES_ALL_VIEW",
  "column_count": 3,
  "columns": [
    {
      "column_id": 1,
      "column_name": "ORDER_ID",
      "data_type": "VARCHAR2",
      "data_length": 100,
      "data_precision": null,
      "data_scale": null,
      "nullable": false,
      "column_description": "Unique marketplace order identifier"
    }
  ]
}
```

- `404` when the table or view has no visible columns.
- `400` when the supplied name is not an Oracle-safe identifier.
- `503` when the database is unavailable.

### Query

Executes a single read-only `SELECT` (or `WITH ... SELECT`) statement against the configured
database and returns the resulting columns and rows:

```json
{
  "columns": ["SALES_SOURCE", "SALES_VALUE"],
  "rows": [["BLINKIT", 1234.5], ["ZEPTO", 987.6]],
  "row_count": 2,
  "truncated": false
}
```

- The request body is `{"sql": "<read-only query>"}`.
- Only a single `SELECT`/`WITH` statement is allowed. DML, DDL, PL/SQL, multiple statements, and
  a trailing statement separator other than one final semicolon are rejected up front with `400`.
- Execution failures (e.g. `ORA-00942: table or view does not exist`) return `400` with the
  database error message.
- Results are capped at `ORACLE_QUERY_MAX_ROWS` rows; when the cap is exceeded the response
  contains the first `ORACLE_QUERY_MAX_ROWS` rows and `truncated` is `true`.
- `503` when the database is unavailable.

## Requirements

- Python 3.10 - 3.14
- [uv](https://docs.astral.sh/uv/getting-started/installation) (or `pip` with `requirements.txt`)

## Setup

### 1. Configure the environment

```bash
cp .env.example .env
```

Fill in the values (credentials are never hard-coded and never committed):

| Variable                   | Required | Description                                      |
|----------------------------|----------|--------------------------------------------------|
| `ORACLE_USERNAME`          | yes      | Oracle database user                             |
| `ORACLE_PASSWORD`          | yes      | Oracle database password                         |
| `ORACLE_DSN`               | yes      | Connection descriptor (e.g. `(description=...)`) |
| `ORACLE_WALLET_LOCATION`   | no       | Path to the wallet directory                     |
| `ORACLE_WALLET_PASSWORD`   | no       | Wallet password, if required                     |
| `ORACLE_CONNECT_RETRY_COUNT` | no     | Pool initialization retries (default `20`)       |
| `ORACLE_CONNECT_RETRY_DELAY` | no      | Seconds between retries (default `3`)            |
| `ORACLE_POOL_MIN`          | no       | Minimum pool size (default `1`)                  |
| `ORACLE_POOL_MAX`          | no       | Maximum pool size (default `5`)                  |
| `ORACLE_POOL_INCREMENT`    | no       | Pool increment (default `1`)                     |
| `ORACLE_QUERY_MAX_ROWS`    | no       | Maximum rows returned by `/query` (default `1000`) |

### 2. Install dependencies

With `uv`:

```bash
uv sync
```

With `pip`:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Run the service

```bash
uv run uvicorn main:app --reload
```

The API is then available at <http://127.0.0.1:8000> (interactive docs at `/docs`).

## API examples

```bash
curl http://127.0.0.1:8000/health/database

curl http://127.0.0.1:8000/schema/SALES_ALL_VIEW

curl -X POST http://127.0.0.1:8000/query \
  -H "Content-Type: application/json" \
  -d '{"sql": "SELECT SALES_SOURCE, SUM(SALES_VALUE) FROM SALES_ALL_VIEW GROUP BY SALES_SOURCE"}'
```

## MCP Server

The service also exposes a [Model Context Protocol](https://modelcontextprotocol.io/) server over
streamable HTTP, mounted at `/mcp` on the same host and port as the API (no separate process).

It exposes read-only tools backed by the API endpoints (tools never touch the database directly):

| Tool                 | Description                                              |
|----------------------|----------------------------------------------------------|
| `health`             | Check whether the marketplace API is healthy             |
| `get_table_schema`   | Return the column metadata of an Oracle table or view    |
| `execute_query`      | Execute a read-only SQL query and return the rows        |

### Answering sales-data questions with the AI

An AI answering a natural-language sales question follows this flow against the MCP tools:

1. Call `get_table_schema` with `SALES_ALL_VIEW` to learn the available columns and types.
2. Generate a single read-only `SELECT`/`WITH` query from the schema and the user's question.
3. Call `execute_query` with that generated query.
4. Use the returned rows to produce the natural-language answer.

The tool definitions do not hardcode any sales queries; query generation is driven by the schema
returned by `get_table_schema` and the user's question.

The MCP server is client-agnostic (no Claude/opencode-specific configuration) and is served at:

```
http://<host>:<port>/mcp
```

### Pointing the tools at a remote API

By default the tools call the local API at `http://127.0.0.1:8000`. To point them at a different
deployment, set `API_HOST` (a hostname or DNS name) and `API_PORT` in `.env` or the environment:

```bash
API_HOST=api.example.com API_PORT=8000 uv run uvicorn main:app --reload
```

The MCP server shares the app's `ORACLE_*` configuration but has no connection settings of its
own; it always reaches the marketplace API over HTTP.

### Connecting a client

Any streamable-HTTP MCP client can connect to `http://<host>:<port>/mcp`, e.g.:

```bash
uv run mcp --help   # or your preferred MCP client
```

A plain `GET /mcp` returns `406 Not Acceptable` from the streamable HTTP endpoint until a client
performs the MCP handshake; that is expected behavior.

## Testing

Tests mock the database layer, so no live Oracle instance is required.

```bash
uv run nox -s test      # pytest on Python 3.10 - 3.14, 100% coverage
uv run pytest           # single run
```

## Project layout

```
api/                 # FastAPI routes, models, dependencies, HTTP error mapping
├── health.py
├── schema.py
├── query.py
└── models.py
lib/                 # Business logic, DB connection, SQL, retries, logging
├── oracle_client.py
├── health_service.py
├── schema_service.py
├── query_service.py
├── settings.py
├── exceptions.py
└── logging_config.py
mcp_server/          # MCP server exposing the API as read-only MCP tools
├── config.py
├── client.py
└── server.py
tests/
├── conftest.py
├── test_health.py
├── test_schema.py
├── test_query.py
└── test_mcp_server.py
main.py              # Application entry point
requirements.txt
.env.example
README.md
```

## Security notes

- The service account only needs read-only access (`SELECT`); no DDL, DML, or administrative
  privileges.
- The schema endpoint uses bind parameters; identifiers are validated against a safe character
  set.
- The `/query` endpoint only accepts a single read-only `SELECT`/`WITH` statement. DML/DDL
  keywords, multiple statements, and PL/SQL are rejected before execution.
- Passwords, DSN values, and connection details are never returned in responses or logged.

## License

MIT