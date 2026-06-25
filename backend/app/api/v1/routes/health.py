"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1.schemas import DependencyStatus, HealthDetailResponse, HealthResponse
from app.config import Settings
from app.core.exceptions import InfrastructureError
from app.core.logger import get_logger
from app.data.sql import connection as sql_connection
from app.data.vector import qdrant_client
from app.dependencies import get_app_settings

logger = get_logger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    """Liveness probe: confirms the API process is responsive."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.app_env,
    )


@router.get("/api/v1/health/detail", response_model=HealthDetailResponse)
def health_detail() -> HealthDetailResponse:
    """Readiness probe: checks SQL Server and Qdrant connectivity."""
    dependencies: list[DependencyStatus] = []

    try:
        sql_connection.check_connectivity()
        dependencies.append(DependencyStatus(name="sql_server", healthy=True))
    except InfrastructureError as exc:
        logger.warning("sql_server_health_check_failed", details=exc.details)
        dependencies.append(
            DependencyStatus(
                name="sql_server",
                healthy=False,
                detail="SQL Server connectivity check failed. See server logs for details.",
            )
        )

    try:
        qdrant_client.check_connectivity()
        dependencies.append(DependencyStatus(name="qdrant", healthy=True))
    except InfrastructureError as exc:
        logger.warning("qdrant_health_check_failed", details=exc.details)
        dependencies.append(
            DependencyStatus(
                name="qdrant",
                healthy=False,
                detail="Qdrant connectivity check failed. See server logs for details.",
            )
        )

    overall = "ok" if all(d.healthy for d in dependencies) else "degraded"
    return HealthDetailResponse(status=overall, dependencies=dependencies)
