"""Recursive website crawler backed by Playwright.

Performs a breadth-first crawl of an approved site, enforcing same-domain
restrictions, depth limits, a page budget, and polite rate limiting. The
crawler only discovers and fetches pages; parsing, chunking, and embedding are
handled downstream by the crawl orchestrator.

Page fetching is abstracted behind a callable so the BFS logic can be unit
tested without launching a real browser.

``scope`` values
----------------
domain (default)
    Follow any same-domain link.  Good for general sites.
document
    Restrict to the content subtree rooted at the start URL.  At depth-0 the
    crawler scans the start page for links that are *deeper* in the URL path
    hierarchy; those deeper paths define the allowed prefix set.  This keeps a
    portal/TOC page from spilling into unrelated sections while still crawling
    all topics within a document family — and it works for *any* site layout,
    not just Fluid Topics.
"""

from __future__ import annotations

import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import ParseResult, urljoin, urlparse, urlunparse

from app.core.logger import get_logger

logger = get_logger(__name__)

# Regex identifying auto-generated leaf identifiers in URL path segments.
# Stripped when deriving a scope prefix so the prefix covers a document
# *family* rather than a single topic page.
#   - purely numeric  (Fluid Topics topic IDs: 1406726)
#   - standard UUID   (550e8400-e29b-41d4-a716-446655440000)
#   - long hex hash, 32+ chars (content-addressable slugs)
_LEAF_ID_RE = re.compile(
    r'^\d+$'
    r'|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    r'|^[0-9a-fA-F]{32,}$'
)

# Path prefixes that reliably indicate non-content utility pages. Used by
# _is_trap() in 'document' scope to prevent following auth/search/nav pages.
_NON_CONTENT_PREFIXES: tuple[str, ...] = (
    "/search",
    "/login", "/logout",
    "/signin", "/signout", "/signup",
    "/register", "/registration",
    "/cart", "/checkout",
    "/account", "/profile",
    "/auth",
    "/tag", "/tags",
    "/category", "/categories",
)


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
        # Per-crawl state (reset on each crawl(); used only in 'document' scope).
        # _allowed_scope_prefixes holds path prefixes (each ending with '/') that
        # are considered in-scope.  Initialised from the start URL's own subtree
        # and extended at depth-0 with deeper links discovered on the start page.
        self._start_path = ""
        self._allowed_scope_prefixes: set[str] = set()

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

        # Reset per-crawl 'document' scope state.  Always seed the start URL's
        # own path prefix so that a content page used directly as the start URL
        # (rather than a portal/TOC page) immediately has a valid scope.
        self._start_path = urlparse(start).path
        self._allowed_scope_prefixes = set()
        if self._scope == "document":
            self._allowed_scope_prefixes.add(self._path_prefix(self._start_path))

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

            # In 'document' scope, scan the start page at depth-0 to discover
            # which deeper content trees should be in scope.  Links that are
            # deeper in the URL hierarchy than the start URL are treated as
            # content entries and their path prefixes are added to the allowlist.
            # This works for any site structure (not just Fluid Topics) because
            # content links from a portal/TOC page are almost always deeper than
            # the portal page itself.
            if self._scope == "document" and depth == 0:
                self._seed_scope_prefixes(url, page.links, allowed_domain)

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

        ``domain`` scope (default) follows any same-domain link.

        ``document`` scope restricts the crawl to the content subtree built from
        two sources:

        1. The start URL's own path prefix (via :meth:`_path_prefix`), so a
           content page used directly as a start URL stays within its document
           family.
        2. Deeper-path prefixes seeded from the start page at depth-0 via
           :meth:`_seed_scope_prefixes`.  This handles portal/TOC pages (like
           Fluid Topics ``/p/...``) that link to a different URL tree for their
           actual content.

        Common utility pages (home, search, login, faceted filters, etc.) are
        always rejected via :meth:`_is_trap` regardless of path prefix.
        """
        parsed = urlparse(url)
        if parsed.netloc != allowed_domain:
            return False
        if self._scope == "domain":
            return True
        # 'document' scope: reject traps first, then check prefix allowlist.
        if self._is_trap(parsed):
            return False
        path = parsed.path
        return any(
            path == prefix.rstrip("/") or path.startswith(prefix)
            for prefix in self._allowed_scope_prefixes
        )

    def _seed_scope_prefixes(
        self, base: str, links: tuple[str, ...], allowed_domain: str
    ) -> None:
        """Extend the scope allowlist with content subtrees found on the start page.

        For each same-domain link on the start page that is *deeper* in the URL
        hierarchy than the start URL itself, the link's path prefix (see
        :meth:`_path_prefix`) is added to ``_allowed_scope_prefixes``.  This
        lets a portal or TOC page define its own content tree without any
        site-specific configuration: deeper links are content, same-depth or
        shallower links are navigation.

        Logs a warning (event ``crawl_document_scope_no_slugs``) when no deeper
        content links are found — usually because the page renders its document
        list via JavaScript with no ``<a href>`` elements, or the start URL is
        already a leaf page.  In that case only pages within the start URL's
        own path prefix are crawled.
        """
        start_depth = len([s for s in self._start_path.split("/") if s])
        prefixes_before = len(self._allowed_scope_prefixes)

        for href in links:
            child = self._normalize_url(base, href)
            if child is None:
                continue
            parsed = urlparse(child)
            if parsed.netloc != allowed_domain:
                continue
            if self._is_trap(parsed):
                continue
            child_depth = len([s for s in parsed.path.split("/") if s])
            if child_depth <= start_depth:
                # Same depth or shallower → navigation/sibling, not content.
                continue
            prefix = self._path_prefix(parsed.path)
            # Only add prefixes with at least two meaningful path segments to
            # avoid accidentally allowing the entire site via a root-level prefix.
            if len([s for s in prefix.split("/") if s]) >= 2:
                self._allowed_scope_prefixes.add(prefix)

        if len(self._allowed_scope_prefixes) == prefixes_before:
            logger.warning(
                "crawl_document_scope_no_slugs",
                start_url=base,
                note=(
                    "no deeper content links found on the start page; document "
                    "scope will crawl only pages within the start URL path prefix"
                ),
            )

    @staticmethod
    def _path_prefix(path: str) -> str:
        """Derive a scope path prefix from a URL path.

        Strips the last path segment when it looks like an auto-generated leaf
        identifier (purely numeric, a UUID, or a long hex hash — see
        ``_LEAF_ID_RE``), then returns the remaining path with a trailing slash.
        This ensures the prefix represents a *document family* rather than a
        single topic page, so BFS can follow sibling topics without each one
        needing to be individually seeded.

        Examples::

            /r/en-US/Release-Notes/2025-8/1001  →  /r/en-US/Release-Notes/2025-8/
            /p/PASDashboard                     →  /p/PASDashboard/
            /docs/api/v2                        →  /docs/api/v2/
            /                                   →  /
        """
        parts = [s for s in path.split("/") if s]
        if not parts:
            return "/"
        # Strip a trailing leaf-ID segment so the prefix covers the whole family.
        if len(parts) > 1 and _LEAF_ID_RE.match(parts[-1]):
            parts = parts[:-1]
        return "/" + "/".join(parts) + "/"

    @staticmethod
    def _is_trap(parsed: ParseResult) -> bool:
        """Return True for URLs that are clearly non-content utility pages.

        Covers portal home pages, common authentication/account/search paths,
        and URL patterns that generate near-infinite permutations (faceted
        filters, excessively long query strings).  Applied only in ``document``
        scope — ``domain`` scope follows any same-domain URL.
        """
        path = parsed.path.lower()
        query = parsed.query.lower()
        # Portal home / empty path.
        if path in ("", "/"):
            return True
        # Common non-content path prefixes.  Match at exact segment boundary to
        # avoid trapping pages with similar names (e.g. /searching, /tags-guide).
        for prefix in _NON_CONTENT_PREFIXES:
            if path == prefix or path.startswith(prefix + "/"):
                return True
        # Fluid Topics faceted-filter trap (near-infinite permutations).
        if "value-filters" in query:
            return True
        # Very long query strings are a sign of filter/sort spam.
        if len(parsed.query) > 300:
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
