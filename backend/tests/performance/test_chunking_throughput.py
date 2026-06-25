"""Performance baseline for hierarchical semantic chunking.

Guards against regressions that would make ingestion chunking pathologically
slow. The threshold is generous so it stays stable across CI hardware.
"""

from __future__ import annotations

import time

import pytest

from app.domain import Classification
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import (
    ParsedDocument,
    ParsedPage,
    ParsedSection,
)


def _synthetic_document() -> ParsedDocument:
    body = " ".join(f"word{i}" for i in range(200))
    sections = tuple(
        ParsedSection(heading=f"Section {n}", level=1, content=body)
        for n in range(10)
    )
    return ParsedDocument(
        title="Large Handbook",
        source_locator="C:/docs/large.pdf",
        mime_type="application/pdf",
        pages=(ParsedPage(page_number=1, sections=sections),),
    )


@pytest.mark.performance
def test_chunking_throughput_under_threshold() -> None:
    parsed = _synthetic_document()
    chunker = SemanticChunker(max_tokens_per_chunk=512)

    start = time.perf_counter()
    chunks = chunker.chunk_document(
        parsed,
        document_id=1,
        classification=Classification.INTERNAL,
        acl_roles=("Admin",),
        embedding_model_version="bge-m3",
    )
    elapsed = time.perf_counter() - start

    assert chunks
    assert elapsed < 0.5, f"chunking took {elapsed:.3f}s (threshold 0.5s)"
