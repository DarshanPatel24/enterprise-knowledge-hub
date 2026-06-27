"""Unit tests for crawl job assembly.

These guard the wiring contract of ``run_crawl_for_source``: the crawler must
be constructed with the per-source ``allowed_depth`` (from the manifest), not
the global ``crawler_max_depth`` setting, and a missing source must fail fast.
External collaborators are patched so no database, browser, or model is needed.
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import NotFoundError
from app.domain.website_source import WebsiteSource
from app.jobs import crawl_jobs


def _source(allowed_depth: int) -> WebsiteSource:
    return WebsiteSource(
        id=1,
        base_url="https://site.test/",
        allowed_depth=allowed_depth,
        enabled=True,
        crawl_frequency=None,
        last_crawled_at=None,
    )


def _settings() -> MagicMock:
    settings = MagicMock()
    settings.default_document_classification = "Internal"
    settings.crawler_max_depth = 3
    settings.crawler_timeout_ms = 30000
    settings.crawler_rate_limit_seconds = 0.5
    settings.crawler_user_agent = "UA"
    settings.crawler_max_pages_per_run = 500
    settings.crawler_render_wait_ms = 8000
    settings.max_tokens_per_chunk = 512
    return settings


def _patch_common(
    monkeypatch: pytest.MonkeyPatch, ws_repo: MagicMock
) -> dict[str, object]:
    @contextmanager
    def fake_scope():  # noqa: ANN202 - test helper
        yield MagicMock()

    captured: dict[str, object] = {}

    class FakeCrawler:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    orchestrator = MagicMock()
    orchestrator.run_crawl.return_value = 42

    monkeypatch.setattr(crawl_jobs, "session_scope", fake_scope)
    monkeypatch.setattr(crawl_jobs, "WebsiteSourceRepository", lambda session: ws_repo)
    monkeypatch.setattr(
        crawl_jobs, "acl_for_classification", lambda *a, **k: (("Admin",), (1,))
    )
    monkeypatch.setattr(crawl_jobs, "WebCrawler", FakeCrawler)
    monkeypatch.setattr(crawl_jobs, "get_embedding_service", lambda: MagicMock())
    monkeypatch.setattr(crawl_jobs, "CrawlOrchestrator", lambda **k: orchestrator)
    monkeypatch.setattr(crawl_jobs, "SourceCleanupService", lambda **k: MagicMock())
    return captured


def test_crawler_uses_per_source_depth(monkeypatch: pytest.MonkeyPatch) -> None:
    ws_repo = MagicMock()
    ws_repo.get_by_id.return_value = _source(allowed_depth=7)
    captured = _patch_common(monkeypatch, ws_repo)

    job_id = crawl_jobs.run_crawl_for_source(
        1, settings=_settings(), vector_store=MagicMock()
    )

    assert job_id == 42
    # Per-source depth (7) is honored, NOT the global ceiling (3).
    assert captured["max_depth"] == 7


def test_missing_source_raises_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    ws_repo = MagicMock()
    ws_repo.get_by_id.return_value = None
    _patch_common(monkeypatch, ws_repo)

    with pytest.raises(NotFoundError):
        crawl_jobs.run_crawl_for_source(
            99, settings=_settings(), vector_store=MagicMock()
        )
