"""Unit tests for folder ingestion job handlers."""

from __future__ import annotations

import queue
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from app.config import Settings
from app.jobs import ingestion_jobs
from app.services.ingestion.file_monitor import FileMonitorEvent


@pytest.fixture
def settings() -> Settings:
    return Settings()


@contextmanager
def _fake_session_scope():
    yield MagicMock()


def _patches(orchestrator: MagicMock):
    return (
        patch.object(ingestion_jobs, "session_scope", _fake_session_scope),
        patch.object(
            ingestion_jobs, "IngestionOrchestrator", return_value=orchestrator
        ),
        patch.object(
            ingestion_jobs,
            "acl_for_classification",
            return_value=(("Admin",), (1,)),
        ),
    )


def test_created_event_calls_ingest(settings: Settings) -> None:
    orchestrator = MagicMock()
    orchestrator.ingest_file.return_value = 42
    p_scope, p_orch, p_acl = _patches(orchestrator)
    with p_scope, p_orch, p_acl:
        ingestion_jobs.process_folder_event(
            FileMonitorEvent("created", r"C:\docs\a.pdf"),
            settings=settings,
            vector_store=MagicMock(),
            embedder=MagicMock(),
        )
    orchestrator.ingest_file.assert_called_once()
    orchestrator.delete_file.assert_not_called()


def test_deleted_event_calls_delete(settings: Settings) -> None:
    orchestrator = MagicMock()
    p_scope, p_orch, p_acl = _patches(orchestrator)
    with p_scope, p_orch, p_acl:
        ingestion_jobs.process_folder_event(
            FileMonitorEvent("deleted", r"C:\docs\a.pdf"),
            settings=settings,
            vector_store=MagicMock(),
            embedder=MagicMock(),
        )
    orchestrator.delete_file.assert_called_once_with(r"C:\docs\a.pdf", user_id=None)
    orchestrator.ingest_file.assert_not_called()


def test_drain_isolates_per_event_failures(settings: Settings) -> None:
    event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()
    event_queue.put(FileMonitorEvent("created", r"C:\docs\bad.pdf"))
    event_queue.put(FileMonitorEvent("created", r"C:\docs\good.pdf"))

    calls: list[str] = []

    def fake_process(event: FileMonitorEvent, **_: object) -> None:
        calls.append(event.file_path)
        if "bad" in event.file_path:
            raise RuntimeError("boom")

    with patch.object(ingestion_jobs, "process_folder_event", fake_process):
        processed = ingestion_jobs.drain_folder_events(
            event_queue,
            settings=settings,
            vector_store=MagicMock(),
            embedder=MagicMock(),
        )

    assert processed == 2
    assert calls == [r"C:\docs\bad.pdf", r"C:\docs\good.pdf"]


def test_drain_empty_queue_returns_zero(settings: Settings) -> None:
    event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()
    processed = ingestion_jobs.drain_folder_events(
        event_queue,
        settings=settings,
        vector_store=MagicMock(),
        embedder=MagicMock(),
    )
    assert processed == 0
