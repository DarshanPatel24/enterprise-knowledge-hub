"""Website source and crawl job domain entities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain import JobStatus


@dataclass(frozen=True)
class WebsiteSource:
    """An approved website registered for recursive crawling."""

    id: int
    base_url: str
    allowed_depth: int
    enabled: bool
    crawl_frequency: str | None
    last_crawled_at: datetime | None


@dataclass(frozen=True)
class CrawlJob:
    """A single crawl run against a website source."""

    id: int
    source_id: int
    status: JobStatus
    start_time: datetime | None
    end_time: datetime | None
    discovered_urls_count: int
    error_log: str | None
