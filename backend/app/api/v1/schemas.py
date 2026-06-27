"""Pydantic API schemas for the V1 surface.

These are transport contracts only; they are intentionally separate from the
domain entities to keep the API independent of internal models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Basic liveness response."""

    status: str = Field(description="Overall service status")
    app_name: str
    environment: str


class DependencyStatus(BaseModel):
    """Connectivity status for a single backing dependency."""

    name: str
    healthy: bool
    detail: str | None = None


class HealthDetailResponse(BaseModel):
    """Detailed readiness response including dependency connectivity."""

    status: str
    dependencies: list[DependencyStatus]


class UserResponse(BaseModel):
    """Public representation of a user."""

    id: int
    username: str
    email: str | None
    is_active: bool
    created_at: datetime
    roles: list[str]


class ErrorResponse(BaseModel):
    """Standard error envelope."""

    error: str
    message: str
    details: str | None = None


class DocumentResponse(BaseModel):
    """Public representation of a governed document."""

    id: int
    title: str
    source_type: str
    source_locator: str
    classification: str
    status: str
    indexed_at: datetime | None = None


class DocumentListResponse(BaseModel):
    """A page of documents."""

    items: list[DocumentResponse]
    total: int


class UploadResponse(BaseModel):
    """Result of a document upload/ingestion request."""

    document_id: int
    title: str
    status: str


class WebsiteSourceResponse(BaseModel):
    """Public representation of a registered website crawl source."""

    id: int
    base_url: str
    allowed_depth: int
    enabled: bool
    last_crawled_at: datetime | None = None


class CreateWebsiteSourceRequest(BaseModel):
    """Request to register a new website crawl source."""

    base_url: str = Field(description="HTTPS base URL to crawl")
    allowed_depth: int = Field(default=3, ge=0, le=10)
    crawl_frequency: str | None = Field(default=None, max_length=64)


class CrawlJobResponse(BaseModel):
    """Public representation of a crawl job run."""

    id: int
    source_id: int
    status: str
    start_time: datetime | None = None
    end_time: datetime | None = None
    discovered_urls_count: int
    error_log: str | None = None


class TriggerCrawlResponse(BaseModel):
    """Result of triggering an asynchronous crawl."""

    job_id: int
    status: str


class SearchRequest(BaseModel):
    """A grounded question against the enterprise knowledge base."""

    query: str = Field(min_length=1, max_length=2000, description="User question")
    top_k: int = Field(default=10, ge=1, le=50)


class CitationResponse(BaseModel):
    """A single source reference backing an answer."""

    title: str
    source_locator: str
    page_number: int | None = None
    section_name: str | None = None
    heading_path: str | None = None
    score: float


class SearchResponse(BaseModel):
    """A grounded answer with citations and confidence."""

    query: str
    answer: str
    citations: list[CitationResponse]
    confidence: float
    fallback_used: bool


class ChatMessage(BaseModel):
    """A single prior turn in a chat conversation."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    """A chat message with optional history and an optional screenshot."""

    message: str = Field(min_length=1, max_length=4000, description="User message")
    history: list[ChatMessage] = Field(default_factory=list, max_length=20)
    image_b64: str | None = Field(
        default=None,
        # ~9.5 MB decoded. The anonymous chat API is network-reachable, so this
        # bound is enforced server-side (not just by the frontend resize) to
        # cap request memory and reject oversized payloads at the boundary.
        max_length=12_800_000,
        description="Base64-encoded screenshot (no data-URI prefix).",
    )
    top_k: int = Field(default=10, ge=1, le=50)


class ChatResponse(BaseModel):
    """A grounded chat answer with citations and confidence."""

    answer: str
    citations: list[CitationResponse]
    confidence: float
    fallback_used: bool


class FolderSourceResponse(BaseModel):
    """Public representation of a registered folder source."""

    id: int
    path: str
    enabled: bool
    last_crawled_at: datetime | None = None


class CreateFolderSourceRequest(BaseModel):
    """Request to register a new monitored folder source."""

    path: str = Field(min_length=1, max_length=2048, description="Absolute folder path")
    crawl_frequency: str | None = Field(default=None, max_length=64)


class ProcessingJobResponse(BaseModel):
    """Public representation of an ingestion processing job."""

    id: int
    document_id: int | None = None
    stage: str | None = None
    status: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_log: str | None = None


class JobListResponse(BaseModel):
    """A page of processing jobs."""

    items: list[ProcessingJobResponse]
    total: int


class AuditEventResponse(BaseModel):
    """Public representation of an audit event."""

    id: int
    action: str
    resource_type: str
    resource_id: str | None = None
    user_id: int | None = None
    details: str | None = None
    timestamp: datetime


class AuditListResponse(BaseModel):
    """A page of audit events."""

    items: list[AuditEventResponse]
    total: int


# --------------------------------------------------------------------------- #
#  Admin schemas                                                                #
# --------------------------------------------------------------------------- #


class CreateUserRequest(BaseModel):
    """Payload for creating a new user account."""

    username: str
    email: str
    windows_sid: str


class SetUserActiveRequest(BaseModel):
    """Payload to activate or deactivate a user account."""

    is_active: bool


class UserListResponse(BaseModel):
    """List of users."""

    items: list[UserResponse]
    total: int


class RoleResponse(BaseModel):
    """A role record."""

    id: int
    name: str
    description: str | None = None


class AssignRoleRequest(BaseModel):
    """Payload to assign or revoke a role by id."""

    role_id: int


class FailedEventResponse(BaseModel):
    """A dead-letter event record."""

    id: int
    event_type: str
    payload: str
    error_message: str
    retry_count: int
    max_retries: int
    first_failed_at: datetime
    last_failed_at: datetime
    resolved: bool
    resolved_at: datetime | None = None


class FailedEventListResponse(BaseModel):
    """List of dead-letter events."""

    items: list[FailedEventResponse]
    total: int


class AdminMetricsResponse(BaseModel):
    """Live in-process metric counters."""

    ingestion_total: int
    ingestion_succeeded: int
    ingestion_failed: int
    search_total: int
    search_fallback: int
    crawl_total: int
    crawl_succeeded: int
    crawl_failed: int
    retry_total: int
