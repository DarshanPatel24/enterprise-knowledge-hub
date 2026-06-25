"""Folder source domain entity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FolderSource:
    """A monitored filesystem folder registered as an ingestion source."""

    id: int
    path: str
    enabled: bool
    crawl_frequency: str | None
    last_crawled_at: datetime | None
