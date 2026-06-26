"""Throwaway probe: find a Playwright wait strategy that renders Hexagon docs.

Read-only network probe against one PSI page. Prints how much real text each
strategy yields so we can pick the right ingestion fix.
"""
from playwright.sync_api import sync_playwright

URL = "https://docs.hexagonali.com/r/en-US/PlantState-Integrity-Installation-Guide/2025-10.1/1375050"


def text_len(page):
    body = page.inner_text("body")
    return len(body), body[:300].replace("\n", " ")


with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(user_agent="EnterpriseKnowledgeHub/1.0")

    print("=== 1) domcontentloaded (current behaviour) ===")
    p = ctx.new_page()
    p.goto(URL, wait_until="domcontentloaded", timeout=45000)
    n, s = text_len(p)
    print(f"   text len={n}\n   snippet={s!r}")
    p.close()

    print("\n=== 2) networkidle ===")
    p = ctx.new_page()
    try:
        p.goto(URL, wait_until="networkidle", timeout=45000)
    except Exception as exc:
        print("   networkidle timed out:", exc)
    n, s = text_len(p)
    print(f"   text len={n}\n   snippet={s!r}")
    p.close()

    print("\n=== 3) wait for content to stop saying 'Loading' ===")
    p = ctx.new_page()
    p.goto(URL, wait_until="domcontentloaded", timeout=45000)
    try:
        # Wait until the body no longer contains the Loading placeholder.
        p.wait_for_function(
            "() => { const t = document.body.innerText || ''; "
            "return t.length > 500 && !t.includes('Loading...'); }",
            timeout=30000,
        )
        print("   condition met")
    except Exception as exc:
        print("   wait_for_function timed out:", exc)
    n, s = text_len(p)
    print(f"   text len={n}\n   snippet={s!r}")

    # Probe how many in-page topic links exist (table of contents).
    hrefs = p.eval_on_selector_all(
        "a[href]", "els => els.map(e => e.getAttribute('href'))"
    )
    same = [h for h in hrefs if h and ("/r/en-US/" in h or h.startswith("/"))]
    print(f"\n   total <a href> = {len(hrefs)}; topic-ish links = {len(same)}")
    print("   sample links:", same[:10])

    # Is the content inside an iframe?
    frames = p.frames
    print(f"\n   frame count = {len(frames)}")
    for f in frames[1:]:
        try:
            ft = f.inner_text("body")
            print(f"     frame url={f.url[:80]} text_len={len(ft)}")
        except Exception:
            pass
    p.close()
    browser.close()
