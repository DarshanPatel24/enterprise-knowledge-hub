"""Unit tests for the scheduler's startup folder scan."""

from __future__ import annotations

import queue
from unittest.mock import MagicMock, patch

from app.config import Settings
from app.jobs.scheduler import AppScheduler
from app.services.ingestion.file_monitor import FileMonitorEvent


def _scheduler() -> AppScheduler:
    return AppScheduler(settings=Settings(), vector_store=MagicMock())


def test_enqueue_existing_supported_files() -> None:
    walk_result = [
        ("C:/docs", ["sub"], ["a.pdf", "notes.txt", "b.docx"]),
        ("C:/docs/sub", [], ["c.xlsx"]),
    ]
    event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()

    with patch("app.jobs.scheduler.os.walk", return_value=walk_result):
        count = _scheduler()._enqueue_existing_files("C:/docs", event_queue)

    assert count == 3
    enqueued = []
    while not event_queue.empty():
        enqueued.append(event_queue.get_nowait())
    assert all(e.event_type == "created" for e in enqueued)
    paths = {e.file_path for e in enqueued}
    assert any(p.endswith("a.pdf") for p in paths)
    assert not any(p.endswith("notes.txt") for p in paths)


def test_enqueue_handles_empty_directory() -> None:
    event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()
    with patch("app.jobs.scheduler.os.walk", return_value=[("C:/docs", [], [])]):
        count = _scheduler()._enqueue_existing_files("C:/docs", event_queue)
    assert count == 0
    assert event_queue.empty()


def test_enqueue_swallows_oserror() -> None:
    event_queue: queue.Queue[FileMonitorEvent] = queue.Queue()

    def _walk(_path: str):
        yield ("C:/docs", [], ["a.pdf"])
        raise OSError("permission denied")

    with patch("app.jobs.scheduler.os.walk", side_effect=_walk):
        # Should not raise despite the OSError mid-iteration.
        count = _scheduler()._enqueue_existing_files("C:/docs", event_queue)

    assert count == 1
