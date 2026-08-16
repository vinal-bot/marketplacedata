"""FastAPI application entry point."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from api.health import router as health_router
from api.query import router as query_router
from api.schema import router as schema_router
from lib.exceptions import DatabaseUnavailableError
from lib.logging_config import configure_logging, request_id_var
from lib.oracle_client import OracleClient
from lib.settings import Settings
from mcp_server.server import build_server

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    configure_logging()
    app_settings = settings if settings is not None else Settings()  # type: ignore[call-arg]

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = OracleClient(app_settings)
        try:
            client.initialize()
        except DatabaseUnavailableError:
            logger.exception(
                "Oracle connection pool initialization failed at startup; "
                "database endpoints will report unavailable"
            )
        app.state.client = client
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            client.close()

    app = FastAPI(title="Marketplace Data API", version="0.1.0", lifespan=lifespan)
    mcp, mcp_app = build_server()
    app.mount("/mcp", mcp_app)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "Request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "outcome": "success" if response.status_code < 400 else "error",
            },
        )
        response.headers["X-Request-ID"] = request_id
        request_id_var.reset(token)
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception", extra={"path": request.url.path})
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    app.include_router(health_router)
    app.include_router(schema_router)
    app.include_router(query_router)
    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000)
