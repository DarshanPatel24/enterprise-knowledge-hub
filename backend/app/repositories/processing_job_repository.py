"""Processing job repository: lifecycle tracking for ingestion runs."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import ProcessingJobModel
from app.domain import JobStatus
from app.domain.job import ProcessingJob


class ProcessingJobRepository:
    """Read/write access to ingestion processing job records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, document_id: int | None, stage: str) -> int:
        """Create a running job for a document stage and return its id."""
        model = ProcessingJobModel(
            document_id=document_id,
            status=JobStatus.RUNNING.value,
            stage=stage,
            started_at=datetime.now(UTC),
        )
        self._session.add(model)
        self._session.flush()
        return model.id

    def update_stage(self, job_id: int, stage: str) -> None:
        """Advance the job to a new processing stage."""
        model = self._session.get(ProcessingJobModel, job_id)
        if model is not None:
            model.stage = stage
            self._session.flush()

    def mark_succeeded(self, job_id: int) -> None:
        """Mark a job as successfully completed."""
        model = self._session.get(ProcessingJobModel, job_id)
        if model is not None:
            model.status = JobStatus.SUCCEEDED.value
            model.completed_at = datetime.now(UTC)
            self._session.flush()

    def mark_failed(self, job_id: int, error_log: str) -> None:
        """Mark a job as failed with a sanitized error summary."""
        model = self._session.get(ProcessingJobModel, job_id)
        if model is not None:
            model.status = JobStatus.FAILED.value
            model.completed_at = datetime.now(UTC)
            model.error_log = error_log[:2000]
            self._session.flush()

    def list_recent(self, limit: int = 50) -> list[ProcessingJob]:
        """Return the most recent processing jobs, newest first."""
        stmt = (
            select(ProcessingJobModel)
            .order_by(ProcessingJobModel.id.desc())
            .limit(limit)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def delete_completed_before(self, cutoff: datetime) -> int:
        """Hard-delete completed/failed jobs with ``completed_at`` before *cutoff*.

        Returns the count of deleted rows.
        """
        stmt = select(ProcessingJobModel).where(
            ProcessingJobModel.completed_at < cutoff,
            ProcessingJobModel.status.in_(
                [JobStatus.SUCCEEDED.value, JobStatus.FAILED.value]
            ),
        )
        rows = self._session.execute(stmt).scalars().all()
        for row in rows:
            self._session.delete(row)
        self._session.flush()
        return len(rows)

    def _to_domain(self, model: ProcessingJobModel) -> ProcessingJob:
        return ProcessingJob(
            id=model.id,
            document_id=model.document_id,
            stage=model.stage,
            status=JobStatus(model.status),
            started_at=model.started_at,
            completed_at=model.completed_at,
            error_log=model.error_log,
        )
