"""FastAPI application entry point.

Wires logging, CORS, exception handling, correlation IDs, lifespan resource
management (SQL + Qdrant), and the V1 routers. Keeps business logic out of the
transport layer.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.v1.routes import chat as chat_routes
from app.api.v1.routes import health as health_routes

# Anonymous chat-only deployment: document/source/search/jobs/audit/admin
# routers are intentionally not imported or registered. Their modules remain in
# the codebase and are exercised by the offline ingestion tooling.
from app.config import get_settings
from app.core.exceptions import (
    AppError,
    InfrastructureError,
    NotFoundError,
    RepositoryError,
    SecurityError,
    ValidationError,
)
from app.core.logger import configure_logging, get_logger, set_correlation_id
from app.data.sql.connection import dispose_engine, init_engine
from app.data.vector.qdrant_client import dispose_qdrant, init_qdrant

logger = get_logger(__name__)

_STATUS_BY_ERROR: dict[type[AppError], int] = {
    ValidationError: 400,
    SecurityError: 403,
    NotFoundError: 404,
    RepositoryError: 500,
    InfrastructureError: 503,
}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize and dispose backing resources around the app lifecycle."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("startup_begin", app=settings.app_name, env=settings.app_env)
    # Initialize clients lazily; connectivity is validated via health endpoint.
    try:
        init_engine(settings)
    except Exception as exc:  # noqa: BLE001 - non-fatal at startup
        logger.warning("sql_init_deferred", error=str(exc))
    try:
        init_qdrant(settings)
    except Exception as exc:  # noqa: BLE001 - non-fatal at startup
        logger.warning("qdrant_init_deferred", error=str(exc))
    try:
        from app.dependencies import get_embedding_service
        embedder = get_embedding_service()
        embedder.preload()
    except Exception as exc:  # noqa: BLE001 - non-fatal at startup
        logger.warning("embedding_preload_deferred", error=str(exc))
    scheduler = None
    if settings.scheduler_enabled:
        try:
            from app.data.vector.qdrant_client import get_qdrant
            from app.data.vector.vector_store import VectorStore
            from app.jobs.scheduler import AppScheduler

            scheduler = AppScheduler(settings, VectorStore(get_qdrant(), settings))
            scheduler.start()
        except Exception as exc:  # noqa: BLE001 - non-fatal at startup
            logger.warning("scheduler_start_deferred", error=str(exc))
            scheduler = None
    logger.info("startup_complete")
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.stop()
        dispose_engine()
        dispose_qdrant()
        logger.info("shutdown_complete")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Assigns a correlation ID to each request for traceable logging."""

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        correlation_id = request.headers.get("X-Correlation-Id") or str(uuid.uuid4())
        set_correlation_id(correlation_id)
        # BaseHTTPMiddleware re-raises endpoint exceptions through call_next,
        # bypassing FastAPI's @app.exception_handler callbacks. Catch here so
        # every unhandled exception still yields a structured JSON response
        # instead of a raw, unstructured 500.
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary handler
            logger.error(
                "unhandled_request_error",
                error_type=type(exc).__name__,
                details=str(exc),
                exc_info=True,
            )
            response = JSONResponse(
                status_code=503,
                content={
                    "error": "UnexpectedError",
                    "message": "An unexpected error occurred. Please try again.",
                    "details": str(exc),
                },
            )
        response.headers["X-Correlation-Id"] = correlation_id
        return response


def create_app() -> FastAPI:
    """Application factory."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        status_code = _STATUS_BY_ERROR.get(type(exc), 500)
        logger.warning(
            "app_error",
            error_type=type(exc).__name__,
            message=exc.message,
            status_code=status_code,
        )
        return JSONResponse(
            status_code=status_code,
            content={
                "error": type(exc).__name__,
                "message": exc.message,
                "details": exc.details,
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        """Catch-all for any exception not already handled as AppError.

        Prevents raw Python tracebacks reaching the client when infrastructure
        dependencies (model loading, Qdrant, SQL) raise unexpected errors.
        """
        logger.error(
            "unexpected_error",
            error_type=type(exc).__name__,
            details=str(exc),
            exc_info=True,
        )
        return JSONResponse(
            status_code=503,
            content={
                "error": "UnexpectedError",
                "message": "An unexpected error occurred. Please try again.",
                "details": str(exc),
            },
        )

    # Anonymous chat-only deployment: only health and chat are exposed.
    # Document/source/search/jobs/audit/admin routers and the offline
    # ingestion scheduler are intentionally not registered here. Ingestion is
    # run out-of-band via scripts/ingest.py.
    app.include_router(health_routes.router)
    app.include_router(chat_routes.router)
    return app


app = create_app()
