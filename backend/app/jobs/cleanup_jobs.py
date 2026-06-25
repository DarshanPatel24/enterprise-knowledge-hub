"""Cleanup and data-retention jobs.

Runs periodic housekeeping tasks:
  - Soft-delete documents physically gone from the filesystem
  - Remove completed processing jobs older than the retention window
  - Hard-delete resolved dead-letter events older than the retention window

All functions are self-contained (accept injected deps) so they can be
exercised in unit tests against an in-memory SQLite database.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.core.logger import get_logger
from app.data.sql.connection import session_scope
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.processing_job_repository import ProcessingJobRepository

logger = get_logger(__name__)


def cleanup_old_processing_jobs(
    *,
    settings: Settings,
    cutoff: datetime | None = None,
) -> int:
    """Delete processing job rows older than ``retention_days``.

    Returns the number of rows deleted.
    """
    retention_days = settings.cleanup_retention_days
    effective_cutoff = cutoff or datetime.now(UTC) - timedelta(
        days=retention_days
    )
    deleted = 0
    try:
        with session_scope() as session:
            repo = ProcessingJobRepository(session)
            deleted = repo.delete_completed_before(effective_cutoff)
        logger.info("cleanup_processing_jobs", deleted=deleted, cutoff=effective_cutoff)
    except Exception as exc:  # noqa: BLE001 - non-fatal housekeeping
        logger.warning("cleanup_processing_jobs_failed", error=str(exc))
    return deleted


def cleanup_resolved_failed_events(
    *,
    settings: Settings,
    cutoff: datetime | None = None,
) -> int:
    """Hard-delete resolved FailedEvent rows older than the retention window.

    Returns the number of rows deleted.
    """
    retention_days = settings.cleanup_retention_days
    effective_cutoff = cutoff or datetime.now(UTC) - timedelta(
        days=retention_days
    )
    deleted = 0
    try:
        with session_scope() as session:
            repo = FailedEventRepository(session)
            deleted = repo.delete_resolved_before(effective_cutoff)
        logger.info("cleanup_failed_events", deleted=deleted, cutoff=effective_cutoff)
    except Exception as exc:  # noqa: BLE001 - non-fatal housekeeping
        logger.warning("cleanup_failed_events_failed", error=str(exc))
    return deleted


def run_cleanup(*, settings: Settings) -> None:
    """Run all retention cleanup tasks sequentially."""
    logger.info("cleanup_run_start")
    cleanup_old_processing_jobs(settings=settings)
    cleanup_resolved_failed_events(settings=settings)
    logger.info("cleanup_run_complete")
