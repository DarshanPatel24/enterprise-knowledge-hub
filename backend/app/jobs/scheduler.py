"""Background scheduler for folder monitoring, recrawls, and reconciliation.

Owns the application's long-running operational jobs:

* Starts a :class:`FileMonitor` for each enabled folder source and periodically
  drains captured events into the ingestion pipeline.
* Triggers a daily website recrawl for every enabled website source.
* Runs a daily SQL <-> Qdrant reconciliation pass.

Uses APScheduler's thread-based ``BackgroundScheduler``, which pairs correctly
with the synchronous SQLAlchemy session model and runs independently of the
FastAPI event loop. Startup is best-effort: failures are logged, never fatal.
"""

from __future__ import annotations

import os
import queue

from app.config import Settings
from app.core.logger import get_logger
from app.data.sql.connection import session_scope
from app.data.vector.vector_store import VectorStore
from app.jobs.cleanup_jobs import run_cleanup
from app.jobs.crawl_jobs import _write_crawl_dead_letter, run_crawl_for_source
from app.jobs.ingestion_jobs import drain_folder_events
from app.jobs.reconciliation_jobs import reconcile_sql_qdrant
from app.repositories.folder_source_repository import FolderSourceRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.ingestion.embedding import EmbeddingService
from app.services.ingestion.file_monitor import (
    FileMonitor,
    FileMonitorEvent,
    is_supported_file,
)

logger = get_logger(__name__)


class AppScheduler:
    """Manages file monitors and scheduled background jobs."""

    def __init__(
        self,
        settings: Settings,
        vector_store: VectorStore,
        embedder: EmbeddingService | None = None,
    ) -> None:
        self._settings = settings
        self._vector_store = vector_store
        self._embedder = embedder
        self._scheduler: object | None = None
        self._monitors: list[FileMonitor] = []
        self._event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()

    def start(self) -> None:
        """Start folder monitors and register scheduled jobs."""
        from apscheduler.schedulers.background import BackgroundScheduler

        self._start_folder_monitors()

        scheduler = BackgroundScheduler()
        scheduler.add_job(
            self._drain_events,
            trigger="interval",
            seconds=self._settings.file_monitor_poll_seconds,
            id="drain_folder_events",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            self._run_website_recrawl,
            trigger="cron",
            hour=self._settings.website_recrawl_hour,
            id="website_recrawl",
        )
        scheduler.add_job(
            self._run_reconciliation,
            trigger="cron",
            hour=self._settings.reconciliation_hour,
            id="reconcile_sql_qdrant",
        )
        scheduler.add_job(
            self._run_cleanup,
            trigger="cron",
            hour=self._settings.cleanup_hour,
            id="cleanup_retention",
        )
        scheduler.start()
        self._scheduler = scheduler
        logger.info("scheduler_started", monitors=len(self._monitors))

    def stop(self) -> None:
        """Stop scheduled jobs and all folder monitors."""
        scheduler = self._scheduler
        if scheduler is not None:
            scheduler.shutdown(wait=False)  # type: ignore[attr-defined]
            self._scheduler = None
        for monitor in self._monitors:
            try:
                monitor.stop()
            except Exception as exc:  # noqa: BLE001 - best-effort shutdown
                logger.warning("file_monitor_stop_failed", error=str(exc))
        self._monitors = []
        logger.info("scheduler_stopped")

    def _start_folder_monitors(self) -> None:
        try:
            with session_scope() as session:
                folders = FolderSourceRepository(session).list_enabled()
        except Exception as exc:  # noqa: BLE001 - non-fatal at startup
            logger.warning("folder_sources_load_failed", error=str(exc))
            return

        for folder in folders:
            monitor = FileMonitor(
                debounce_seconds=self._settings.file_monitor_debounce_seconds
            )
            try:
                monitor.start(folder.path, self._event_queue)
                self._monitors.append(monitor)
                self._enqueue_existing_files(folder.path, self._event_queue)
            except Exception as exc:  # noqa: BLE001 - skip unreadable paths
                logger.warning(
                    "file_monitor_start_failed", path=folder.path, error=str(exc)
                )

    def _enqueue_existing_files(
        self, folder_path: str, event_queue: queue.Queue[FileMonitorEvent]
    ) -> int:
        """Enqueue a CREATED event for each supported file already on disk.

        Performed once at startup so files added while the service was down are
        ingested. Per-directory OSErrors are swallowed so an unreadable subtree
        never aborts the scan.
        """
        count = 0
        try:
            for root, _dirs, files in os.walk(folder_path):
                for name in files:
                    path = os.path.join(root, name)
                    if not is_supported_file(path):
                        continue
                    event_queue.put(
                        FileMonitorEvent(event_type="created", file_path=path)
                    )
                    count += 1
        except OSError as exc:
            logger.warning("startup_scan_dir_failed", path=folder_path, error=str(exc))
        logger.info("startup_scan_complete", path=folder_path, files=count)
        return count

    def _resolve_embedder(self) -> EmbeddingService | None:
        if self._embedder is not None:
            return self._embedder
        try:
            from app.dependencies import get_embedding_service

            self._embedder = get_embedding_service()
        except Exception as exc:  # noqa: BLE001 - retry on next run
            logger.warning("embedder_init_deferred", error=str(exc))
            return None
        return self._embedder

    def _drain_events(self) -> None:
        embedder = self._resolve_embedder()
        if embedder is None:
            return
        count = drain_folder_events(
            self._event_queue,
            settings=self._settings,
            vector_store=self._vector_store,
            embedder=embedder,
        )
        if count:
            logger.info("folder_events_drained", count=count)

    def _run_website_recrawl(self) -> None:
        try:
            with session_scope() as session:
                sources = WebsiteSourceRepository(session).list_enabled()
        except Exception as exc:  # noqa: BLE001 - non-fatal
            logger.warning("website_recrawl_load_failed", error=str(exc))
            return

        for source in sources:
            try:
                run_crawl_for_source(
                    source.id,
                    settings=self._settings,
                    vector_store=self._vector_store,
                )
            except Exception as exc:  # noqa: BLE001 - isolate per source
                logger.warning(
                    "website_recrawl_failed", source_id=source.id, error=str(exc)
                )
                _write_crawl_dead_letter(source.id, exc)

    def _run_reconciliation(self) -> None:
        try:
            reconcile_sql_qdrant(
                settings=self._settings, vector_store=self._vector_store
            )
        except Exception as exc:  # noqa: BLE001 - non-fatal
            logger.warning("reconciliation_failed", error=str(exc))

    def _run_cleanup(self) -> None:
        try:
            run_cleanup(settings=self._settings)
        except Exception as exc:  # noqa: BLE001 - non-fatal
            logger.warning("cleanup_failed", error=str(exc))
