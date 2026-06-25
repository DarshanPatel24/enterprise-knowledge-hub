"""Unit tests for the hierarchical semantic chunker."""

from __future__ import annotations

from app.domain import Classification
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import (
    ParsedDocument,
    ParsedPage,
    ParsedSection,
)

_ACL = ("Admin", "Analyst")


def _doc(*sections: ParsedSection, page_number: int | None = 1) -> ParsedDocument:
    return ParsedDocument(
        title="Handbook",
        source_locator="C:/docs/handbook.pdf",
        mime_type="application/pdf",
        pages=(ParsedPage(page_number=page_number, sections=tuple(sections)),),
    )


def _chunk(parsed: ParsedDocument, max_tokens: int = 512):
    chunker = SemanticChunker(max_tokens_per_chunk=max_tokens)
    return chunker.chunk_document(
        parsed,
        document_id=42,
        classification=Classification.INTERNAL,
        acl_roles=_ACL,
        embedding_model_version="bge-m3",
    )


def test_parent_chunk_created_at_level_zero() -> None:
    parsed = _doc(ParsedSection(heading="Overview", level=1, content="Intro text."))
    chunks = _chunk(parsed)

    parents = [c for c in chunks if c.hierarchy_level == 0]
    assert len(parents) == 1
    assert parents[0].parent_chunk_id is None
    assert parents[0].section_name == "Overview"


def test_section_chunk_links_to_parent() -> None:
    parsed = _doc(ParsedSection(heading="Overview", level=1, content="Intro text."))
    chunks = _chunk(parsed)

    parent = next(c for c in chunks if c.hierarchy_level == 0)
    level1 = [c for c in chunks if c.hierarchy_level == 1]
    assert level1
    assert all(c.parent_chunk_id == parent.id for c in level1)


def test_oversized_section_splits_into_level_two() -> None:
    long_body = "\n".join(f"Paragraph {i} " + "word " * 60 for i in range(10))
    parsed = _doc(ParsedSection(heading="Details", level=1, content=long_body))
    chunks = _chunk(parsed, max_tokens=50)

    level2 = [c for c in chunks if c.hierarchy_level == 2]
    anchors = [c for c in chunks if c.hierarchy_level == 1]
    assert level2, "expected level-2 paragraph splits"
    assert anchors
    assert all(c.parent_chunk_id == anchors[0].id for c in level2)
    assert all(c.token_count <= 50 for c in level2)


def test_heading_path_breadcrumb_constructed() -> None:
    parsed = _doc(ParsedSection(heading="Security", level=1, content="Policy."))
    chunks = _chunk(parsed)

    level1 = next(c for c in chunks if c.hierarchy_level == 1)
    assert level1.heading_path == "Handbook > Security"


def test_metadata_propagated_to_all_chunks() -> None:
    parsed = _doc(ParsedSection(heading="A", level=1, content="Body."), page_number=3)
    chunks = _chunk(parsed)

    assert chunks
    for chunk in chunks:
        assert chunk.classification is Classification.INTERNAL
        assert chunk.acl_roles == _ACL
        assert chunk.document_id == 42
        assert chunk.content_hash is not None
        assert chunk.embedding_model_version == "bge-m3"


def test_chunk_ids_are_deterministic() -> None:
    parsed = _doc(ParsedSection(heading="A", level=1, content="Body."))
    first = _chunk(parsed)
    second = _chunk(parsed)

    assert [c.id for c in first] == [c.id for c in second]


def test_empty_sections_produce_no_chunks() -> None:
    parsed = ParsedDocument(
        title="Empty",
        source_locator="C:/docs/empty.pdf",
        mime_type="application/pdf",
        pages=(ParsedPage(page_number=1, sections=()),),
    )
    assert _chunk(parsed) == []
