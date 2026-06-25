"""Processing job inspection endpoints (read-only).

Thin HTTP layer exposing recent ingestion processing jobs for operational
visibility. No business logic lives here.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.v1.schemas import JobListResponse, ProcessingJobResponse
from app.core.exceptions import SecurityError
from app.core.security import Principal
from app.dependencies import get_current_principal, get_processing_job_repository
from app.domain.job import ProcessingJob
from app.repositories.processing_job_repository import ProcessingJobRepository

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def _require_principal(principal: Principal | None) -> Principal:
    if principal is None:
        raise SecurityError("Authentication required")
    return principal


def _to_response(job: ProcessingJob) -> ProcessingJobResponse:
    return ProcessingJobResponse(
        id=job.id,
        document_id=job.document_id,
        stage=job.stage,
        status=job.status.value,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_log=job.error_log,
    )


@router.get("", response_model=JobListResponse)
def list_jobs(
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal | None = Depends(get_current_principal),
    job_repo: ProcessingJobRepository = Depends(get_processing_job_repository),
) -> JobListResponse:
    """List the most recent ingestion processing jobs, newest first."""
    _require_principal(principal)
    jobs = job_repo.list_recent(limit)
    items = [_to_response(j) for j in jobs]
    return JobListResponse(items=items, total=len(items))
