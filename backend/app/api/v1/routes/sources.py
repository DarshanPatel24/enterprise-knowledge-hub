"""Website source management endpoints (register, list, delete, crawl, jobs).

Thin HTTP layer: validates input, resolves the caller, delegates crawling to a
background job, and maps domain entities to response schemas. No business logic
lives here.
"""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, Response

from app.api.v1.schemas import (
    CrawlJobResponse,
    CreateFolderSourceRequest,
    CreateWebsiteSourceRequest,
    FolderSourceResponse,
    TriggerCrawlResponse,
    WebsiteSourceResponse,
)
from app.config import Settings
from app.core.exceptions import NotFoundError, SecurityError, ValidationError
from app.core.logger import get_logger
from app.core.security import Principal
from app.data.vector.vector_store import VectorStore
from app.dependencies import (
    get_app_settings,
    get_crawl_job_repository,
    get_current_principal,
    get_folder_source_repository,
    get_source_cleanup_service,
    get_user_repository,
    get_vector_store,
    get_website_source_repository,
)
from app.domain import JobStatus
from app.domain.folder_source import FolderSource
from app.domain.website_source import CrawlJob, WebsiteSource
from app.jobs.crawl_jobs import run_crawl_for_source
from app.repositories.crawl_job_repository import CrawlJobRepository
from app.repositories.folder_source_repository import FolderSourceRepository
from app.repositories.user_repository import UserRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.ingestion.source_cleanup import SourceCleanupService

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/sources", tags=["sources"])


def _require_principal(principal: Principal | None) -> Principal:
    if principal is None:
        raise SecurityError("Authentication required")
    return principal


def _resolve_user_id(principal: Principal, user_repo: UserRepository) -> int | None:
    user = user_repo.get_by_username(principal.username)
    return user.id if user else None


def _to_source_response(source: WebsiteSource) -> WebsiteSourceResponse:
    return WebsiteSourceResponse(
        id=source.id,
        base_url=source.base_url,
        allowed_depth=source.allowed_depth,
        enabled=source.enabled,
        last_crawled_at=source.last_crawled_at,
    )


def _to_job_response(job: CrawlJob) -> CrawlJobResponse:
    return CrawlJobResponse(
        id=job.id,
        source_id=job.source_id,
        status=job.status.value,
        start_time=job.start_time,
        end_time=job.end_time,
        discovered_urls_count=job.discovered_urls_count,
        error_log=job.error_log,
    )


def _to_folder_response(source: FolderSource) -> FolderSourceResponse:
    return FolderSourceResponse(
        id=source.id,
        path=source.path,
        enabled=source.enabled,
        last_crawled_at=source.last_crawled_at,
    )


@router.get("/websites", response_model=list[WebsiteSourceResponse])
def list_websites(
    principal: Principal | None = Depends(get_current_principal),
    source_repo: WebsiteSourceRepository = Depends(get_website_source_repository),
) -> list[WebsiteSourceResponse]:
    """List all registered website crawl sources."""
    _require_principal(principal)
    return [_to_source_response(s) for s in source_repo.list_all()]


@router.post("/websites", response_model=WebsiteSourceResponse, status_code=201)
def create_website(
    request: CreateWebsiteSourceRequest,
    principal: Principal | None = Depends(get_current_principal),
    source_repo: WebsiteSourceRepository = Depends(get_website_source_repository),
) -> WebsiteSourceResponse:
    """Register a new website crawl source (HTTPS only)."""
    _require_principal(principal)
    parsed = urlparse(request.base_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationError(
            "base_url must be an absolute HTTPS URL", details=request.base_url
        )
    if source_repo.get_by_base_url(request.base_url) is not None:
        raise ValidationError("Website source already exists", details=request.base_url)
    source = source_repo.create(
        base_url=request.base_url,
        allowed_depth=request.allowed_depth,
        crawl_frequency=request.crawl_frequency,
    )
    return _to_source_response(source)


@router.delete("/websites/{source_id}", status_code=204, response_class=Response)
def delete_website(
    source_id: int,
    principal: Principal | None = Depends(get_current_principal),
    user_repo: UserRepository = Depends(get_user_repository),
    source_repo: WebsiteSourceRepository = Depends(get_website_source_repository),
    cleanup: SourceCleanupService = Depends(get_source_cleanup_service),
) -> Response:
    """Remove a website source and hard-delete all of its crawled content.

    Deleting a source cascades to the pages it crawled: their documents, chunks,
    and vectors are removed from SQL and Qdrant so no orphaned content lingers.
    """
    caller = _require_principal(principal)
    if source_repo.get_by_id(source_id) is None:
        raise NotFoundError(
            "Website source not found", details=f"source_id={source_id}"
        )
    cleanup.purge_website_source(source_id, user_id=_resolve_user_id(caller, user_repo))
    return Response(status_code=204)


@router.post(
    "/websites/{source_id}/crawl",
    response_model=TriggerCrawlResponse,
    status_code=202,
)
def trigger_crawl(
    source_id: int,
    background_tasks: BackgroundTasks,
    principal: Principal | None = Depends(get_current_principal),
    settings: Settings = Depends(get_app_settings),
    vector_store: VectorStore = Depends(get_vector_store),
    user_repo: UserRepository = Depends(get_user_repository),
    source_repo: WebsiteSourceRepository = Depends(get_website_source_repository),
) -> TriggerCrawlResponse:
    """Trigger an asynchronous crawl of a registered website source."""
    caller = _require_principal(principal)
    source = source_repo.get_by_id(source_id)
    if source is None:
        raise NotFoundError(
            "Website source not found", details=f"source_id={source_id}"
        )
    user_id = _resolve_user_id(caller, user_repo)
    background_tasks.add_task(
        run_crawl_for_source,
        source_id,
        settings=settings,
        vector_store=vector_store,
        user_id=user_id,
    )
    logger.info("crawl_triggered", source_id=source_id, user_id=user_id)
    return TriggerCrawlResponse(job_id=0, status=JobStatus.QUEUED.value)


@router.get("/websites/{source_id}/jobs", response_model=list[CrawlJobResponse])
def list_crawl_jobs(
    source_id: int,
    principal: Principal | None = Depends(get_current_principal),
    source_repo: WebsiteSourceRepository = Depends(get_website_source_repository),
    crawl_job_repo: CrawlJobRepository = Depends(get_crawl_job_repository),
) -> list[CrawlJobResponse]:
    """List crawl jobs for a website source, newest first."""
    _require_principal(principal)
    if source_repo.get_by_id(source_id) is None:
        raise NotFoundError(
            "Website source not found", details=f"source_id={source_id}"
        )
    return [_to_job_response(j) for j in crawl_job_repo.list_by_source(source_id)]


@router.get("/folders", response_model=list[FolderSourceResponse])
def list_folders(
    principal: Principal | None = Depends(get_current_principal),
    folder_repo: FolderSourceRepository = Depends(get_folder_source_repository),
) -> list[FolderSourceResponse]:
    """List all registered folder sources."""
    _require_principal(principal)
    return [_to_folder_response(s) for s in folder_repo.list_all()]


@router.post("/folders", response_model=FolderSourceResponse, status_code=201)
def create_folder(
    request: CreateFolderSourceRequest,
    principal: Principal | None = Depends(get_current_principal),
    folder_repo: FolderSourceRepository = Depends(get_folder_source_repository),
) -> FolderSourceResponse:
    """Register a new monitored folder source."""
    _require_principal(principal)
    path = request.path.strip()
    if not path:
        raise ValidationError("path must not be empty")
    if folder_repo.get_by_path(path) is not None:
        raise ValidationError("Folder source already exists", details=path)
    source = folder_repo.create(path=path, crawl_frequency=request.crawl_frequency)
    return _to_folder_response(source)


@router.delete("/folders/{source_id}", status_code=204, response_class=Response)
def delete_folder(
    source_id: int,
    principal: Principal | None = Depends(get_current_principal),
    folder_repo: FolderSourceRepository = Depends(get_folder_source_repository),
) -> Response:
    """Remove a registered folder source."""
    _require_principal(principal)
    if folder_repo.get_by_id(source_id) is None:
        raise NotFoundError("Folder source not found", details=f"source_id={source_id}")
    folder_repo.delete(source_id)
    return Response(status_code=204)
