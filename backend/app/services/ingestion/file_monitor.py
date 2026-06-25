"""Recursive folder monitoring for incremental reindexing.

Watches a configured root directory (recursively) and emits debounced events
for supported file types. This component only detects and enqueues filesystem
changes; the actual ingest/delete work is performed by the ingestion
orchestrator, driven by the jobs layer. It is intentionally decoupled from the
web application lifecycle.
"""

from __future__ import annotations

import queue
import time
from dataclasses import dataclass
from typing import Literal

from app.core.logger import get_logger

logger = get_logger(__name__)

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
        ".csv",
        ".html",
        ".htm",
        ".png",
        ".jpg",
        ".jpeg",
        ".tiff",
    }
)

EventType = Literal["created", "modified", "deleted"]


@dataclass(frozen=True)
class FileMonitorEvent:
    """A debounced filesystem change for a supported file."""

    event_type: EventType
    file_path: str


def is_supported_file(path: str) -> bool:
    """Return True when the path has a supported file extension."""
    lowered = path.lower()
    return any(lowered.endswith(ext) for ext in SUPPORTED_EXTENSIONS)


class FileMonitor:
    """Watches a directory tree and enqueues debounced ingestion events."""

    def __init__(self, debounce_seconds: float = 1.0) -> None:
        self._debounce_seconds = debounce_seconds
        self._observer: object | None = None
        self._last_seen: dict[str, float] = {}

    def start(self, watch_path: str, event_queue: queue.Queue[FileMonitorEvent]) -> None:
        """Begin watching ``watch_path`` recursively, enqueuing events."""
        try:
            from watchdog.events import FileSystemEventHandler  # type: ignore[import-untyped]
            from watchdog.observers import Observer  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise RuntimeError("watchdog is not installed") from exc

        monitor = self

        class _Handler(FileSystemEventHandler):  # type: ignore[misc]
            def on_created(self, event: object) -> None:
                monitor._handle(event, "created", event_queue)

            def on_modified(self, event: object) -> None:
                monitor._handle(event, "modified", event_queue)

            def on_deleted(self, event: object) -> None:
                monitor._handle(event, "deleted", event_queue)

            def on_moved(self, event: object) -> None:
                monitor._handle_moved(event, event_queue)

        observer = Observer()
        observer.schedule(_Handler(), watch_path, recursive=True)
        observer.start()
        self._observer = observer
        logger.info("file_monitor_started", path=watch_path)

    def stop(self) -> None:
        """Stop watching and release resources."""
        observer = self._observer
        if observer is not None:
            observer.stop()  # type: ignore[attr-defined]
            observer.join()  # type: ignore[attr-defined]
            self._observer = None
            logger.info("file_monitor_stopped")

    def _handle(
        self,
        event: object,
        event_type: EventType,
        event_queue: queue.Queue[FileMonitorEvent],
    ) -> None:
        if getattr(event, "is_directory", False):
            return
        path = str(getattr(event, "src_path", ""))
        self._enqueue(event_type, path, event_queue)

    def _handle_moved(
        self,
        event: object,
        event_queue: queue.Queue[FileMonitorEvent],
    ) -> None:
        if getattr(event, "is_directory", False):
            return
        src = str(getattr(event, "src_path", ""))
        dest = str(getattr(event, "dest_path", ""))
        self._enqueue("deleted", src, event_queue)
        self._enqueue("created", dest, event_queue)

    def _enqueue(
        self,
        event_type: EventType,
        path: str,
        event_queue: queue.Queue[FileMonitorEvent],
    ) -> None:
        if not path or not is_supported_file(path):
            return
        if self._is_duplicate(event_type, path):
            return
        event_queue.put(FileMonitorEvent(event_type=event_type, file_path=path))
        logger.info("file_event_enqueued", event_type=event_type, path=path)

    def _is_duplicate(self, event_type: EventType, path: str) -> bool:
        key = f"{event_type}:{path}"
        now = time.monotonic()
        last = self._last_seen.get(key)
        self._last_seen[key] = now
        return last is not None and (now - last) < self._debounce_seconds
