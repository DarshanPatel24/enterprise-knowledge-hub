"""Unit tests for the breadth-first web crawler.

The Playwright-backed fetcher is replaced with an in-memory page fetcher so the
BFS logic (depth limits, domain enforcement, dedup, error tolerance) is tested
deterministically without launching a browser.
"""

from __future__ import annotations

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
            html="<h1>Home</h1>", title="Home",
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
            html="<h1>Home</h1>", title="Home",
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
