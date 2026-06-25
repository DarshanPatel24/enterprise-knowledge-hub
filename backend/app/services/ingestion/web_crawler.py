"""Recursive website crawler backed by Playwright.

Performs a breadth-first crawl of an approved site, enforcing same-domain
restrictions, depth limits, a page budget, and polite rate limiting. The
crawler only discovers and fetches pages; parsing, chunking, and embedding are
handled downstream by the crawl orchestrator.

Page fetching is abstracted behind a callable so the BFS logic can be unit
tested without launching a real browser.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse, urlunparse

from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class FetchedPage:
    """Raw output of fetching a single URL."""

    html: str
    title: str | None
    links: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CrawlResult:
    """A discovered page with its lineage in the crawl graph."""

    url: str
    title: str | None
    html_content: str
    parent_url: str | None
    depth: int


PageFetcher = Callable[[str], FetchedPage]


class WebCrawler:
    """Breadth-first, same-domain recursive crawler with depth/page limits."""

    def __init__(
        self,
        *,
        max_depth: int = 3,
        timeout_ms: int = 30000,
        rate_limit_seconds: float = 0.5,
        user_agent: str = "EnterpriseKnowledgeHub/1.0",
        max_pages: int = 500,
        page_fetcher: PageFetcher | None = None,
    ) -> None:
        self._max_depth = max_depth
        self._timeout_ms = timeout_ms
        self._rate_limit_seconds = rate_limit_seconds
        self._user_agent = user_agent
        self._max_pages = max_pages
        self._page_fetcher = page_fetcher

    def crawl(self, start_url: str) -> list[CrawlResult]:
        """Crawl from ``start_url`` and return all discovered pages."""
        if self._page_fetcher is not None:
            return self._run_bfs(start_url, self._page_fetcher)
        with self._playwright_fetcher() as fetch:
            return self._run_bfs(start_url, fetch)

    def _run_bfs(self, start_url: str, fetch: PageFetcher) -> list[CrawlResult]:
        allowed_domain = urlparse(start_url).netloc
        start = self._normalize_url(start_url, start_url)
        if start is None:
            return []

        queue: deque[tuple[str, str | None, int]] = deque([(start, None, 0)])
        visited: set[str] = set()
        results: list[CrawlResult] = []

        while queue and len(results) < self._max_pages:
            url, parent, depth = queue.popleft()
            if url in visited:
                continue
            visited.add(url)

            if self._rate_limit_seconds > 0:
                time.sleep(self._rate_limit_seconds)

            try:
                page = fetch(url)
            except Exception as exc:  # noqa: BLE001 - skip bad page, continue crawl
                logger.warning("crawl_page_failed", url=url, error=str(exc))
                continue

            results.append(
                CrawlResult(
                    url=url,
                    title=page.title,
                    html_content=page.html,
                    parent_url=parent,
                    depth=depth,
                )
            )

            if depth >= self._max_depth:
                continue
            for href in page.links:
                child = self._normalize_url(url, href)
                if (
                    child is not None
                    and child not in visited
                    and self._is_allowed(child, allowed_domain)
                ):
                    queue.append((child, url, depth + 1))

        logger.info("crawl_complete", start_url=start_url, page_count=len(results))
        return results

    @staticmethod
    def _is_allowed(url: str, allowed_domain: str) -> bool:
        """Return True only for URLs on the same domain as the start URL."""
        return urlparse(url).netloc == allowed_domain

    @staticmethod
    def _normalize_url(base: str, href: str) -> str | None:
        """Resolve a possibly-relative href, dropping fragments and non-HTTP."""
        if not href:
            return None
        absolute = urljoin(base, href.strip())
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https"):
            return None
        # Drop fragments; keep path and query for stable identity.
        normalized = parsed._replace(fragment="")
        return urlunparse(normalized)

    def _playwright_fetcher(self):  # noqa: ANN202 - context manager factory
        """Return a context manager yielding a Playwright-backed fetcher."""
        crawler = self

        class _Session:
            def __enter__(self) -> PageFetcher:
                try:
                    from playwright.sync_api import (  # type: ignore[import-untyped]
                        sync_playwright,
                    )
                except ImportError as exc:  # pragma: no cover - environment dependent
                    raise RuntimeError("playwright is not installed") from exc
                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch(headless=True)
                self._context = self._browser.new_context(
                    user_agent=crawler._user_agent
                )

                def fetch(url: str) -> FetchedPage:
                    page = self._context.new_page()
                    try:
                        page.goto(url, timeout=crawler._timeout_ms, wait_until="domcontentloaded")
                        html = page.content()
                        title = page.title()
                        hrefs = page.eval_on_selector_all(
                            "a[href]", "els => els.map(e => e.getAttribute('href'))"
                        )
                        links = tuple(h for h in hrefs if h)
                        return FetchedPage(html=html, title=title, links=links)
                    finally:
                        page.close()

                return fetch

            def __exit__(self, *_exc: object) -> None:
                self._context.close()
                self._browser.close()
                self._pw.stop()

        return _Session()
