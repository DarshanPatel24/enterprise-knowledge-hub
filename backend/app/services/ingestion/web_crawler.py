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
from urllib.parse import ParseResult, urljoin, urlparse, urlunparse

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
        render_wait_ms: int = 15000,
        scope: str = "domain",
        page_fetcher: PageFetcher | None = None,
    ) -> None:
        self._max_depth = max_depth
        self._timeout_ms = timeout_ms
        self._rate_limit_seconds = rate_limit_seconds
        self._user_agent = user_agent
        self._max_pages = max_pages
        self._render_wait_ms = render_wait_ms
        self._scope = scope
        self._page_fetcher = page_fetcher
        # Per-crawl state (reset on each crawl); used only by 'document' scope.
        self._start_path = ""
        self._allowed_doc_slugs: set[str] = set()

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

        # Reset per-crawl 'document' scope state. When the start URL is itself a
        # reader page, seed its own document slug so its TOC topics are in scope.
        self._start_path = urlparse(start).path
        self._allowed_doc_slugs = set()
        if self._scope == "document":
            start_slug = self._doc_slug(self._start_path)
            if start_slug is not None:
                self._allowed_doc_slugs.add(start_slug)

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
                print(f"  [crawl] SKIP (fetch error) | {url}", flush=True)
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
            logger.info(
                "crawl_page_fetched",
                url=url,
                depth=depth,
                page_number=len(results),
                queued=len(queue),
            )
            print(
                f"  [crawl] page={len(results):>4}  depth={depth}  queued={len(queue):>4}  {url}",
                flush=True,
            )

            if depth >= self._max_depth:
                continue

            # In 'document' scope, the start page (a publication) defines which
            # document families are in scope: record the slug of every reader it
            # links to before deciding which children to follow.
            if self._scope == "document" and depth == 0:
                self._seed_document_slugs(url, page.links, allowed_domain)

            for href in page.links:
                child = self._normalize_url(url, href)
                if (
                    child is not None
                    and child not in visited
                    and self._link_allowed(child, allowed_domain)
                ):
                    queue.append((child, url, depth + 1))

        logger.info("crawl_complete", start_url=start_url, page_count=len(results))
        return results

    @staticmethod
    def _is_allowed(url: str, allowed_domain: str) -> bool:
        """Return True only for URLs on the same domain as the start URL."""
        return urlparse(url).netloc == allowed_domain

    def _link_allowed(self, url: str, allowed_domain: str) -> bool:
        """Decide whether a discovered link is in scope for this crawl.

        ``domain`` scope (default) follows any same-domain link. ``document``
        scope keeps the crawl inside the document(s) the start page points at:
        it follows only reader/content pages whose document slug was seeded from
        the start page (or the start reader itself) and the start publication
        page, while rejecting the portal home, search, faceted-filter traps,
        and links to other publications.
        """
        parsed = urlparse(url)
        if parsed.netloc != allowed_domain:
            return False
        if self._scope == "domain":
            return True
        # 'document' scope below.
        if self._is_trap(parsed):
            return False
        slug = self._doc_slug(parsed.path)
        if slug is not None:
            return slug in self._allowed_doc_slugs
        # A publication page is only in scope if it is the start page itself;
        # links to other publications are rejected so the crawl cannot wander.
        if parsed.path.startswith("/p/"):
            return parsed.path == self._start_path
        # Everything else (home, search, account, other sections) is out of scope.
        return False

    def _seed_document_slugs(
        self, base: str, links: tuple[str, ...], allowed_domain: str
    ) -> None:
        """Record the document slugs of every reader link on the start page.

        Logs a warning if none are found, which usually means the publication
        page exposes its documents only via JavaScript (no ``<a href>``), so
        ``document`` scope would crawl just the start page.
        """
        for href in links:
            child = self._normalize_url(base, href)
            if child is None:
                continue
            parsed = urlparse(child)
            if parsed.netloc != allowed_domain:
                continue
            slug = self._doc_slug(parsed.path)
            if slug is not None:
                self._allowed_doc_slugs.add(slug)
        if not self._allowed_doc_slugs:
            logger.warning(
                "crawl_document_scope_no_slugs",
                start_url=base,
                note=(
                    "no reader (/r/) links found on the start page; document "
                    "scope will crawl only the start page"
                ),
            )

    @staticmethod
    def _doc_slug(path: str) -> str | None:
        """Return the document slug from a Fluid Topics reader path, else None.

        Reader paths look like ``/r/<lang>/<DocSlug>/<version>/<topicId>``; the
        slug identifies the document a topic belongs to.
        """
        parts = [segment for segment in path.split("/") if segment]
        if len(parts) >= 3 and parts[0] == "r":
            return parts[2]
        return None

    @staticmethod
    def _is_trap(parsed: ParseResult) -> bool:
        """Return True for portal home / search / faceted-filter URLs.

        These generate near-infinite permutations (or navigate away from the
        document) and must never be followed in ``document`` scope.
        """
        path = parsed.path.lower()
        query = parsed.query.lower()
        if path in ("", "/"):
            return True
        if path.startswith("/search"):
            return True
        if "value-filters" in query:
            return True
        return False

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

    def _wait_for_render(self, page: object) -> None:
        """Wait for client-side rendered content on JavaScript (SPA) pages.

        Documentation portals such as Zoomin/Fluid Topics return an almost empty
        shell on ``domcontentloaded`` and inject the real article only after
        their scripts run (showing a "Loading..." placeholder meanwhile). They
        also replace the document during load, which can destroy the JS
        execution context and make a single wait throw. We therefore poll the
        body text until it becomes meaningful and non-placeholder, recovering
        from transient errors, and proceed with whatever rendered on timeout so
        a slow page never aborts the crawl.
        """
        if self._render_wait_ms <= 0:
            return
        try:
            page.wait_for_load_state("networkidle", timeout=self._timeout_ms)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001, S110 - best effort; continue to content poll
            pass

        deadline = time.monotonic() + (self._render_wait_ms / 1000.0)
        while time.monotonic() < deadline:
            try:
                text = page.inner_text("body")  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - context replaced mid-render; retry
                text = ""
            if text and len(text.strip()) > 200 and "Loading..." not in text:
                return
            try:
                page.wait_for_timeout(500)  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001 - page closed/navigated; stop waiting
                return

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
                        page.goto(
                            url,
                            timeout=crawler._timeout_ms,
                            wait_until="domcontentloaded",
                        )
                        crawler._wait_for_render(page)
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
