"""Unit tests for document parsers and the parser dispatcher."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.exceptions import ValidationError
from app.services.ingestion.document_parser import (
    CsvParser,
    DocxParser,
    HtmlParser,
    ParserDispatcher,
)


def test_csv_parser_extracts_header_and_rows(tmp_path: Path) -> None:
    csv_file = tmp_path / "data.csv"
    csv_file.write_text("name,role\nAlice,Admin\nBob,Viewer\n", encoding="utf-8")

    parsed = CsvParser().parse(csv_file)

    section = parsed.pages[0].sections[0]
    assert section.heading == "name | role"
    assert "Alice | Admin" in section.content
    assert "Bob | Viewer" in section.content


def test_html_parser_preserves_heading_hierarchy(tmp_path: Path) -> None:
    html_file = tmp_path / "page.html"
    html_file.write_text(
        "<html><head><title>Doc</title></head><body>"
        "<h1>Title</h1><p>Intro paragraph.</p>"
        "<h2>Section</h2><p>Body paragraph.</p>"
        "</body></html>",
        encoding="utf-8",
    )

    parsed = HtmlParser().parse(html_file)

    headings = [s.heading for s in parsed.pages[0].sections]
    assert "Title" in headings
    assert "Section" in headings
    assert parsed.title == "Doc"


def test_docx_parser_reads_headings_and_paragraphs(tmp_path: Path) -> None:
    docx = pytest.importorskip("docx")
    docx_file = tmp_path / "doc.docx"
    document = docx.Document()
    document.add_heading("Chapter One", level=1)
    document.add_paragraph("First paragraph of content.")
    document.save(str(docx_file))

    parsed = DocxParser().parse(docx_file)

    sections = parsed.pages[0].sections
    assert any(s.heading == "Chapter One" for s in sections)
    assert any("First paragraph" in s.content for s in sections)


def test_dispatcher_selects_csv_parser(tmp_path: Path) -> None:
    csv_file = tmp_path / "x.csv"
    csv_file.write_text("a,b\n1,2\n", encoding="utf-8")

    parsed = ParserDispatcher().parse(csv_file)

    assert parsed.mime_type == "text/csv"


def test_dispatcher_rejects_unsupported_type(tmp_path: Path) -> None:
    odd_file = tmp_path / "thing.xyz"
    odd_file.write_text("data", encoding="utf-8")

    with pytest.raises(ValidationError):
        ParserDispatcher().parse(odd_file)


def test_dispatcher_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        ParserDispatcher().parse(tmp_path / "nope.csv")
