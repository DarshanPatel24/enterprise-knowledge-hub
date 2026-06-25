"""Crawl job repository: lifecycle tracking for website crawl runs."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import CrawlJobModel
from app.domain import JobStatus
from app.domain.website_source import CrawlJob


class CrawlJobRepository:
    """Read/write access to crawl job records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, source_id: int) -> int:
        """Create a queued crawl job and return its id."""
        model = CrawlJobModel(source_id=source_id, status=JobStatus.QUEUED.value)
        self._session.add(model)
        self._session.flush()
        return model.id

    def mark_running(self, job_id: int) -> None:
        """Mark a crawl job as running with a start time."""
        model = self._session.get(CrawlJobModel, job_id)
        if model is not None:
            model.status = JobStatus.RUNNING.value
            model.start_time = datetime.now(UTC)
            self._session.flush()

    def mark_succeeded(self, job_id: int, discovered_urls_count: int) -> None:
        """Mark a crawl job as successfully completed."""
        model = self._session.get(CrawlJobModel, job_id)
        if model is not None:
            model.status = JobStatus.SUCCEEDED.value
            model.end_time = datetime.now(UTC)
            model.discovered_urls_count = discovered_urls_count
            self._session.flush()

    def mark_failed(self, job_id: int, error_log: str) -> None:
        """Mark a crawl job as failed with a sanitized error summary."""
        model = self._session.get(CrawlJobModel, job_id)
        if model is not None:
            model.status = JobStatus.FAILED.value
            model.end_time = datetime.now(UTC)
            model.error_log = error_log[:2000]
            self._session.flush()

    def list_by_source(self, source_id: int) -> list[CrawlJob]:
        """Return all crawl jobs for a source, newest first."""
        stmt = (
            select(CrawlJobModel)
            .where(CrawlJobModel.source_id == source_id)
            .order_by(CrawlJobModel.id.desc())
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def _to_domain(self, model: CrawlJobModel) -> CrawlJob:
        return CrawlJob(
            id=model.id,
            source_id=model.source_id,
            status=JobStatus(model.status),
            start_time=model.start_time,
            end_time=model.end_time,
            discovered_urls_count=model.discovered_urls_count,
            error_log=model.error_log,
        )
