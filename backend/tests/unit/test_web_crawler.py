"""Unit tests for the breadth-first web crawler.

The Playwright-backed fetcher is replaced with an in-memory page fetcher so the
BFS logic (depth limits, domain enforcement, dedup, error tolerance) is tested
deterministically without launching a browser.
"""

from __future__ import annotations

from structlog.testing import capture_logs

from app.services.ingestion.web_crawler import FetchedPage, WebCrawler


def _fetcher(pages: dict[str, FetchedPage]):
    def fetch(url: str) -> FetchedPage:
        if url not in pages:
            raise RuntimeError(f"navigation failed: {url}")
        return pages[url]

    return fetch


def _crawler(fetch, **kwargs) -> WebCrawler:
    defaults = dict(
        max_depth=3,
        timeout_ms=1000,
        rate_limit_seconds=0,
        max_pages=100,
        page_fetcher=fetch,
    )
    defaults.update(kwargs)
    return WebCrawler(**defaults)


def test_bfs_discovers_linked_pages_within_domain() -> None:
    pages = {
        "https://site.test/": FetchedPage(
            html="<h1>Home</h1>",
            title="Home",
            links=("/a", "https://site.test/b"),
        ),
        "https://site.test/a": FetchedPage(html="<h1>A</h1>", title="A", links=()),
        "https://site.test/b": FetchedPage(html="<h1>B</h1>", title="B", links=()),
    }
    crawler = _crawler(_fetcher(pages))

    results = crawler.crawl("https://site.test/")

    urls = {r.url for r in results}
    assert urls == {
        "https://site.test/",
        "https://site.test/a",
        "https://site.test/b",
    }


def test_external_domains_are_not_followed() -> None:
    pages = {
        "https://site.test/": FetchedPage(
            html="<h1>Home</h1>",
            title="Home",
            links=("https://evil.test/x", "/internal"),
        ),
        "https://site.test/internal": FetchedPage(
            html="<h1>I</h1>", title="I", links=()
        ),
    }
    crawler = _crawler(_fetcher(pages))

    results = crawler.crawl("https://site.test/")

    urls = {r.url for r in results}
    assert urls == {"https://site.test/", "https://site.test/internal"}
    assert all("evil.test" not in u for u in urls)


def test_depth_limit_is_enforced() -> None:
    pages = {
        "https://site.test/": FetchedPage(html="h", title="0", links=("/one",)),
        "https://site.test/one": FetchedPage(html="h", title="1", links=("/two",)),
        "https://site.test/two": FetchedPage(html="h", title="2", links=("/three",)),
        "https://site.test/three": FetchedPage(html="h", title="3", links=()),
    }
    crawler = _crawler(_fetcher(pages), max_depth=1)

    results = crawler.crawl("https://site.test/")

    urls = {r.url for r in results}
    assert urls == {"https://site.test/", "https://site.test/one"}


def test_navigation_error_skips_page_and_continues() -> None:
    pages = {
        "https://site.test/": FetchedPage(
            html="h", title="Home", links=("/broken", "/ok")
        ),
        # "/broken" intentionally absent -> fetcher raises.
        "https://site.test/ok": FetchedPage(html="h", title="OK", links=()),
    }
    crawler = _crawler(_fetcher(pages))

    results = crawler.crawl("https://site.test/")

    urls = {r.url for r in results}
    assert urls == {"https://site.test/", "https://site.test/ok"}


def test_duplicate_links_are_visited_once() -> None:
    pages = {
        "https://site.test/": FetchedPage(
            html="h", title="Home", links=("/a", "/a", "https://site.test/a#frag")
        ),
        "https://site.test/a": FetchedPage(html="h", title="A", links=("/",)),
    }
    crawler = _crawler(_fetcher(pages))

    results = crawler.crawl("https://site.test/")

    assert [r.url for r in results].count("https://site.test/a") == 1
    assert [r.url for r in results].count("https://site.test/") == 1


def test_max_pages_budget_is_respected() -> None:
    pages = {
        "https://site.test/": FetchedPage(
            html="h", title="Home", links=("/a", "/b", "/c")
        ),
        "https://site.test/a": FetchedPage(html="h", title="A", links=()),
        "https://site.test/b": FetchedPage(html="h", title="B", links=()),
        "https://site.test/c": FetchedPage(html="h", title="C", links=()),
    }
    crawler = _crawler(_fetcher(pages), max_pages=2)

    results = crawler.crawl("https://site.test/")

    assert len(results) == 2


# --------------------------------------------------------------------------- #
# 'document' scope
# --------------------------------------------------------------------------- #
def _fluidtopics_pages() -> dict[str, FetchedPage]:
    """A Fluid Topics-like portal: one publication that links to two reader
    documents, plus out-of-scope traps and a second publication."""
    return {
        # Start publication page: links to its two documents' reader pages,
        # plus a search trap, the home page, and another publication.
        "https://docs.test/p/PASDashboard": FetchedPage(
            html="h",
            title="PAS Dashboard",
            links=(
                "/r/en-US/Release-Notes/2025-8/1001",
                "/r/en-US/User-Guide/2025-8/2001",
                "/search?query=anything",
                "/",
                "/p/PASOTI",
            ),
        ),
        # Release Notes document: a topic that links to a deeper topic in the
        # same document and to a faceted-filter trap.
        "https://docs.test/r/en-US/Release-Notes/2025-8/1001": FetchedPage(
            html="h",
            title="Release Notes",
            links=(
                "/r/en-US/Release-Notes/2025-8/1002",
                "/r/en-US/Release-Notes/2025-8/1003?value-filters=foo",
            ),
        ),
        "https://docs.test/r/en-US/Release-Notes/2025-8/1002": FetchedPage(
            html="h", title="RN Topic 2", links=()
        ),
        # User Guide document: another in-scope document.
        "https://docs.test/r/en-US/User-Guide/2025-8/2001": FetchedPage(
            html="h",
            title="User Guide",
            links=("/r/en-US/User-Guide/2025-8/2002",),
        ),
        "https://docs.test/r/en-US/User-Guide/2025-8/2002": FetchedPage(
            html="h", title="UG Topic 2", links=()
        ),
        # Out-of-scope pages that must never be fetched in 'document' scope.
        "https://docs.test/search?query=anything": FetchedPage(
            html="h", title="Search", links=()
        ),
        "https://docs.test/": FetchedPage(html="h", title="Home", links=()),
        "https://docs.test/p/PASOTI": FetchedPage(
            html="h",
            title="PAS OTI",
            links=("/r/en-US/Other-Doc/2025-8/9001",),
        ),
        "https://docs.test/r/en-US/Other-Doc/2025-8/9001": FetchedPage(
            html="h", title="Other Doc", links=()
        ),
    }


def test_document_scope_follows_only_in_document_pages() -> None:
    crawler = _crawler(_fetcher(_fluidtopics_pages()), scope="document")

    results = crawler.crawl("https://docs.test/p/PASDashboard")

    urls = {r.url for r in results}
    assert urls == {
        "https://docs.test/p/PASDashboard",
        "https://docs.test/r/en-US/Release-Notes/2025-8/1001",
        "https://docs.test/r/en-US/Release-Notes/2025-8/1002",
        "https://docs.test/r/en-US/User-Guide/2025-8/2001",
        "https://docs.test/r/en-US/User-Guide/2025-8/2002",
    }


def test_document_scope_blocks_traps_and_other_publications() -> None:
    crawler = _crawler(_fetcher(_fluidtopics_pages()), scope="document")

    results = crawler.crawl("https://docs.test/p/PASDashboard")

    urls = {r.url for r in results}
    # Home, search, faceted-filter trap, the other publication, and that
    # publication's document are all out of scope.
    assert "https://docs.test/" not in urls
    assert "https://docs.test/search?query=anything" not in urls
    assert "https://docs.test/p/PASOTI" not in urls
    assert "https://docs.test/r/en-US/Other-Doc/2025-8/9001" not in urls
    assert all("value-filters" not in u for u in urls)


def test_domain_scope_still_follows_everything_same_domain() -> None:
    crawler = _crawler(_fetcher(_fluidtopics_pages()), scope="domain")

    results = crawler.crawl("https://docs.test/p/PASDashboard")

    urls = {r.url for r in results}
    # Default 'domain' scope is unchanged: it wanders into the other
    # publication and its document, which 'document' scope blocks.
    assert "https://docs.test/p/PASOTI" in urls
    assert "https://docs.test/r/en-US/Other-Doc/2025-8/9001" in urls


def test_document_scope_warns_when_no_reader_links_seeded() -> None:
    """A publication whose document links are JS-only (no <a href>) yields no
    slugs; the crawler should warn and crawl just the start page."""
    pages = {
        "https://docs.test/p/PASDashboard": FetchedPage(
            html="h", title="PAS Dashboard", links=("/p/PASOTI", "/")
        ),
        "https://docs.test/p/PASOTI": FetchedPage(html="h", title="OTI", links=()),
        "https://docs.test/": FetchedPage(html="h", title="Home", links=()),
    }
    crawler = _crawler(_fetcher(pages), scope="document")

    with capture_logs() as logs:
        results = crawler.crawl("https://docs.test/p/PASDashboard")

    urls = {r.url for r in results}
    assert urls == {"https://docs.test/p/PASDashboard"}
    assert any(entry["event"] == "crawl_document_scope_no_slugs" for entry in logs)
