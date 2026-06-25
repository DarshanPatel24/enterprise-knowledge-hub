"""Processing job domain entity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain import JobStatus


@dataclass(frozen=True)
class ProcessingJob:
    """An ingestion processing job record (system-of-record view)."""

    id: int
    document_id: int | None
    stage: str | None
    status: JobStatus
    started_at: datetime | None
    completed_at: datetime | None
    error_log: str | None
