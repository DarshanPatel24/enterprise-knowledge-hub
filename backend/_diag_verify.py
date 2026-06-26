"""Throwaway verification: run the FIXED crawler + parser + chunker on one URL.

Read-only: does NOT write to SQL or Qdrant. Proves the render-wait fix yields
real help-text chunks instead of "Loading..." shells.
"""
from app.domain import Classification
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import HtmlParser
from app.services.ingestion.web_crawler import WebCrawler

URL = "https://docs.hexagonali.com/r/en-US/PlantState-Integrity-Installation-Guide/2025-10.1/1375050"

crawler = WebCrawler(max_depth=0, max_pages=1, rate_limit_seconds=0.0)
results = crawler.crawl(URL)
print(f"pages crawled: {len(results)}")

parser = HtmlParser()
chunker = SemanticChunker(max_tokens_per_chunk=512)

for r in results:
    parsed = parser.parse_from_string(r.html_content, source_locator=r.url, title=r.title)
    chunks = chunker.chunk_document(
        parsed,
        document_id=999,
        classification=Classification.INTERNAL,
        acl_roles=(),
        embedding_model_version=None,
    )
    print(f"\nURL: {r.url}")
    print(f"title: {parsed.title!r}")
    print(f"sections: {sum(len(p.sections) for p in parsed.pages)}  chunks: {len(chunks)}")
    print("\n--- first 3 chunk contents ---")
    for ch in chunks[:3]:
        print(f"[{ch.heading_path}] ({ch.token_count} tok)")
        print("   ", ch.content[:260].replace("\n", " "))
    joined = " ".join(ch.content.lower() for ch in chunks)
    print("\nkeyword presence:")
    for kw in ("system requirement", "hardware", "sizing", "event", "alarm", "install", "upgrade"):
        print(f"  {kw:<18}: {'YES' if kw in joined else 'no'}")
