"""Folder ingestion job entry points.

Processes filesystem change events captured by the file monitor: new and
modified files are ingested, deleted files have their vectors and chunks
removed. Each handler owns a fresh transactional session (runs outside the
request scope) and isolates per-event failures so a single bad file never
aborts the batch.
"""

from __future__ import annotations

import json
import queue
from pathlib import Path

from app.config import Settings
from app.core.logger import get_logger
from app.data.sql.connection import session_scope
from app.data.vector.vector_store import VectorStore
from app.domain import Classification, SourceType
from app.jobs._helpers import acl_for_classification
from app.repositories.audit_repository import AuditRepository
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.processing_job_repository import ProcessingJobRepository
from app.repositories.role_repository import RoleRepository
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import ParserDispatcher
from app.services.ingestion.embedding import EmbeddingService
from app.services.ingestion.file_monitor import FileMonitorEvent
from app.services.ingestion.ingestion_orchestrator import IngestionOrchestrator
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


def process_folder_event(
    event: FileMonitorEvent,
    *,
    settings: Settings,
    vector_store: VectorStore,
    embedder: EmbeddingService,
) -> None:
    """Process a single folder change event (ingest or delete)."""
    classification = Classification(settings.default_document_classification)

    with session_scope() as session:
        orchestrator = IngestionOrchestrator(
            parser=ParserDispatcher(),
            chunker=SemanticChunker(
                max_tokens_per_chunk=settings.max_tokens_per_chunk
            ),
            embedder=embedder,
            document_repository=DocumentRepository(session),
            chunk_repository=ChunkRepository(session),
            job_repository=ProcessingJobRepository(session),
            vector_store=vector_store,
            audit_service=AuditService(audit_repository=AuditRepository(session)),
        )

        if event.event_type == "deleted":
            orchestrator.delete_file(event.file_path, user_id=None)
            logger.info("folder_event_deleted", path=event.file_path)
            return

        role_repo = RoleRepository(session)
        acl_role_names, acl_role_ids = acl_for_classification(
            classification, role_repo
        )
        document_id = orchestrator.ingest_file(
            Path(event.file_path),
            title=Path(event.file_path).stem,
            classification=classification,
            acl_role_names=acl_role_names,
            acl_role_ids=acl_role_ids,
            source_type=SourceType.FILE,
            user_id=None,
            mime_type=None,
        )
        logger.info(
            "folder_event_ingested",
            path=event.file_path,
            document_id=document_id,
            event_type=event.event_type,
        )


def drain_folder_events(
    event_queue: queue.Queue[FileMonitorEvent],
    *,
    settings: Settings,
    vector_store: VectorStore,
    embedder: EmbeddingService,
    max_per_run: int = 20,
) -> int:
    """Process up to ``max_per_run`` queued folder events; return the count.

    Per-event failures are logged and isolated so the batch continues.
    """
    processed = 0
    for _ in range(max_per_run):
        try:
            event = event_queue.get_nowait()
        except queue.Empty:
            break
        try:
            process_folder_event(
                event,
                settings=settings,
                vector_store=vector_store,
                embedder=embedder,
            )
        except Exception as exc:  # noqa: BLE001 - isolate per-event failures
            logger.warning(
                "folder_event_failed",
                path=event.file_path,
                event_type=event.event_type,
                error=str(exc),
            )
            try:
                with session_scope() as _session:
                    FailedEventRepository(_session).create(
                        event_type="folder_ingest",
                        payload_json=json.dumps(
                            {
                                "file_path": event.file_path,
                                "event_type": event.event_type,
                            }
                        ),
                        error_message=str(exc),
                    )
            except Exception as dl_exc:  # noqa: BLE001 - dead-letter write is best-effort
                logger.warning("dead_letter_write_failed", error=str(dl_exc))
        finally:
            processed += 1
    return processed
