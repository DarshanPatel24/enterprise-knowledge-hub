"""Multi-format document parsing.

Each parser converts a source file into a normalized `ParsedDocument` made of
`ParsedPage` and `ParsedSection` value objects that preserve heading structure
and page numbers. Heavy third-party libraries are imported lazily inside each
parser so the module loads even when an optional dependency is absent; a
missing library surfaces as an `InfrastructureError` only when that format is
actually parsed.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.core.exceptions import InfrastructureError, ValidationError
from app.core.logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class ParsedSection:
    """A logical section of content under a heading."""

    heading: str | None
    level: int
    content: str
    page_number: int | None = None


@dataclass(frozen=True)
class ParsedPage:
    """A page (or page-equivalent unit such as a slide or sheet)."""

    page_number: int | None
    sections: tuple[ParsedSection, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ParsedDocument:
    """A normalized, structure-preserving representation of a source file."""

    title: str
    source_locator: str
    mime_type: str | None
    pages: tuple[ParsedPage, ...] = field(default_factory=tuple)

    @property
    def is_empty(self) -> bool:
        """True when no extractable content was found."""
        return not any(p.sections for p in self.pages)


@runtime_checkable
class DocumentParser(Protocol):
    """Contract implemented by every format-specific parser."""

    def supports(self, extension: str, mime_type: str | None) -> bool:
        """Return True if this parser can handle the given file type."""
        ...

    def parse(self, file_path: Path) -> ParsedDocument:
        """Parse the file into a normalized document."""
        ...


def _title_from_path(file_path: Path) -> str:
    return file_path.stem


class PdfParser:
    """PDF parser backed by PyMuPDF with OCR fallback for scanned pages."""

    _EXTENSIONS = frozenset({".pdf"})

    def __init__(self, ocr_min_chars: int = 16) -> None:
        self._ocr_min_chars = ocr_min_chars

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS or mime_type == "application/pdf"

    def parse(self, file_path: Path) -> ParsedDocument:
        try:
            import fitz  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "PyMuPDF is not installed", details=str(exc)
            ) from exc

        pages: list[ParsedPage] = []
        with fitz.open(file_path) as doc:
            for index, page in enumerate(doc, start=1):
                text = page.get_text("text").strip()
                if len(text) < self._ocr_min_chars:
                    text = self._ocr_page(page).strip()
                if not text:
                    continue
                sections = _sections_from_text_blocks(text, page_number=index)
                pages.append(ParsedPage(page_number=index, sections=tuple(sections)))
        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="application/pdf",
            pages=tuple(pages),
        )

    def _ocr_page(self, page: object) -> str:
        try:
            import easyocr  # type: ignore[import-untyped]  # noqa: F401 - availability probe
            import numpy as np  # type: ignore[import-untyped]
        except ImportError:  # pragma: no cover - environment dependent
            return ""
        pixmap = page.get_pixmap(dpi=200)  # type: ignore[attr-defined]
        image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
            pixmap.height, pixmap.width, pixmap.n
        )
        reader = _get_ocr_reader()
        if reader is None:
            return ""
        results = reader.readtext(image, detail=0)
        return "\n".join(results)


class DocxParser:
    """DOCX parser using python-docx; detects headings via paragraph styles."""

    _EXTENSIONS = frozenset({".docx"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS

    def parse(self, file_path: Path) -> ParsedDocument:
        try:
            import docx  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "python-docx is not installed", details=str(exc)
            ) from exc

        document = docx.Document(str(file_path))
        sections: list[ParsedSection] = []
        current_heading: str | None = None
        current_level = 0
        buffer: list[str] = []

        def flush() -> None:
            if buffer or current_heading:
                sections.append(
                    ParsedSection(
                        heading=current_heading,
                        level=current_level,
                        content="\n".join(buffer).strip(),
                        page_number=None,
                    )
                )

        for para in document.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style else ""
            if style.startswith("heading"):
                flush()
                buffer = []
                current_heading = text
                current_level = _heading_level_from_style(style)
            else:
                buffer.append(text)
        flush()

        for table in document.tables:
            rows = [
                " | ".join(cell.text.strip() for cell in row.cells)
                for row in table.rows
            ]
            if any(rows):
                sections.append(
                    ParsedSection(
                        heading="Table",
                        level=1,
                        content="\n".join(rows),
                        page_number=None,
                    )
                )

        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            pages=(ParsedPage(page_number=None, sections=tuple(sections)),),
        )


class PptxParser:
    """PPTX parser using python-pptx; each slide becomes one page."""

    _EXTENSIONS = frozenset({".pptx"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS

    def parse(self, file_path: Path) -> ParsedDocument:
        try:
            from pptx import Presentation  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "python-pptx is not installed", details=str(exc)
            ) from exc

        presentation = Presentation(str(file_path))
        pages: list[ParsedPage] = []
        for index, slide in enumerate(presentation.slides, start=1):
            texts = [
                shape.text.strip()
                for shape in slide.shapes
                if getattr(shape, "has_text_frame", False) and shape.text.strip()
            ]
            if not texts:
                continue
            heading = texts[0]
            body = "\n".join(texts[1:]) if len(texts) > 1 else ""
            sections = (
                ParsedSection(
                    heading=heading, level=1, content=body, page_number=index
                ),
            )
            pages.append(ParsedPage(page_number=index, sections=sections))
        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            pages=tuple(pages),
        )


class XlsxParser:
    """XLSX parser using openpyxl; each sheet becomes one page."""

    _EXTENSIONS = frozenset({".xlsx"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS

    def parse(self, file_path: Path) -> ParsedDocument:
        try:
            from openpyxl import load_workbook  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "openpyxl is not installed", details=str(exc)
            ) from exc

        workbook = load_workbook(
            filename=str(file_path), read_only=True, data_only=True
        )
        pages: list[ParsedPage] = []
        for index, sheet in enumerate(workbook.worksheets, start=1):
            rows = [
                " | ".join("" if cell is None else str(cell) for cell in row)
                for row in sheet.iter_rows(values_only=True)
            ]
            rows = [r for r in rows if r.strip(" |")]
            if not rows:
                continue
            sections = (
                ParsedSection(
                    heading=sheet.title,
                    level=1,
                    content="\n".join(rows),
                    page_number=index,
                ),
            )
            pages.append(ParsedPage(page_number=index, sections=sections))
        workbook.close()
        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            pages=tuple(pages),
        )


class CsvParser:
    """CSV parser using the standard library; headers form the section name."""

    _EXTENSIONS = frozenset({".csv"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS or mime_type == "text/csv"

    def parse(self, file_path: Path) -> ParsedDocument:
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            rows = [
                " | ".join(cell.strip() for cell in row) for row in reader if any(row)
            ]
        heading = rows[0] if rows else None
        body = "\n".join(rows[1:]) if len(rows) > 1 else ""
        sections = (
            ParsedSection(heading=heading, level=1, content=body, page_number=None),
        )
        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="text/csv",
            pages=(ParsedPage(page_number=None, sections=sections),),
        )


class HtmlParser:
    """HTML parser using BeautifulSoup; preserves h1-h4 heading hierarchy."""

    _EXTENSIONS = frozenset({".html", ".htm"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS or mime_type == "text/html"

    def parse(self, file_path: Path) -> ParsedDocument:
        markup = file_path.read_text(encoding="utf-8", errors="replace")
        return self.parse_from_string(
            markup, source_locator=str(file_path), title=_title_from_path(file_path)
        )

    def parse_from_string(
        self, markup: str, *, source_locator: str, title: str | None = None
    ) -> ParsedDocument:
        """Parse raw HTML markup (used by the web crawler, no temp file)."""
        try:
            from bs4 import BeautifulSoup  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise InfrastructureError(
                "beautifulsoup4 is not installed", details=str(exc)
            ) from exc

        soup = BeautifulSoup(markup, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        # Strip obvious site chrome (nav, header, footer, search) so the main
        # article text is not drowned out by boilerplate that repeats on every
        # page of a documentation portal.
        for tag in soup(["nav", "header", "footer", "aside"]):
            tag.decompose()

        # Prefer the main article region when the page exposes one; this keeps
        # table-of-contents and breadcrumb noise out of the chunks.
        content_root = (
            soup.find("main")
            or soup.find(attrs={"role": "main"})
            or soup.find("article")
            or soup.body
            or soup
        )

        sections: list[ParsedSection] = []
        current_heading: str | None = None
        current_level = 0
        buffer: list[str] = []
        heading_tags = {"h1": 1, "h2": 2, "h3": 3, "h4": 4}

        def flush() -> None:
            if buffer or current_heading:
                sections.append(
                    ParsedSection(
                        heading=current_heading,
                        level=current_level,
                        content="\n".join(buffer).strip(),
                        page_number=None,
                    )
                )

        body = content_root
        for element in body.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
            text = element.get_text(" ", strip=True)
            if not text:
                continue
            if element.name in heading_tags:
                flush()
                buffer = []
                current_heading = text
                current_level = heading_tags[element.name]
            else:
                buffer.append(text)
        flush()

        if not sections:
            text = soup.get_text(" ", strip=True)
            if text:
                sections.append(ParsedSection(heading=None, level=0, content=text))

        resolved_title = title
        if soup.title and soup.title.string:
            resolved_title = soup.title.string.strip()
        if not resolved_title:
            resolved_title = source_locator

        return ParsedDocument(
            title=resolved_title,
            source_locator=source_locator,
            mime_type="text/html",
            pages=(ParsedPage(page_number=None, sections=tuple(sections)),),
        )


class ImageParser:
    """Image parser using EasyOCR; the whole image becomes one section."""

    _EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".tiff", ".bmp"})

    def supports(self, extension: str, mime_type: str | None) -> bool:
        return extension.lower() in self._EXTENSIONS or (
            mime_type is not None and mime_type.startswith("image/")
        )

    def parse(self, file_path: Path) -> ParsedDocument:
        reader = _get_ocr_reader()
        if reader is None:  # pragma: no cover - environment dependent
            raise InfrastructureError("EasyOCR is not installed")
        results = reader.readtext(str(file_path), detail=0)
        content = "\n".join(results).strip()
        sections = (
            (ParsedSection(heading=None, level=0, content=content),) if content else ()
        )
        return ParsedDocument(
            title=_title_from_path(file_path),
            source_locator=str(file_path),
            mime_type="image/*",
            pages=(ParsedPage(page_number=1, sections=sections),),
        )


class ParserDispatcher:
    """Selects the appropriate parser for a file by extension and MIME type."""

    def __init__(self, parsers: list[DocumentParser] | None = None) -> None:
        self._parsers: list[DocumentParser] = parsers or [
            PdfParser(),
            DocxParser(),
            PptxParser(),
            XlsxParser(),
            CsvParser(),
            HtmlParser(),
            ImageParser(),
        ]

    def parse(self, file_path: Path, mime_type: str | None = None) -> ParsedDocument:
        """Parse a file using the first parser that supports its type."""
        if not file_path.exists():
            raise ValidationError("File does not exist", details=str(file_path))
        extension = file_path.suffix
        for parser in self._parsers:
            if parser.supports(extension, mime_type):
                logger.info(
                    "parser_selected",
                    parser=type(parser).__name__,
                    extension=extension,
                )
                return parser.parse(file_path)
        raise ValidationError(
            "Unsupported file type", details=f"extension={extension} mime={mime_type}"
        )


# --- Internal helpers -------------------------------------------------------

_OCR_READER: object | None = None


def _get_ocr_reader() -> object | None:
    """Lazily build and cache a single EasyOCR reader instance."""
    global _OCR_READER
    if _OCR_READER is not None:
        return _OCR_READER
    try:
        import easyocr  # type: ignore[import-untyped]
    except ImportError:  # pragma: no cover - environment dependent
        return None
    logger.info(
        "ocr_reader_loading",
        note="first run downloads EasyOCR detection+recognition models (~64MB)",
    )
    _OCR_READER = easyocr.Reader(["en"], gpu=False)
    logger.info("ocr_reader_loaded")
    return _OCR_READER


def _heading_level_from_style(style: str) -> int:
    """Map a docx/html heading style name to a numeric level (1-based)."""
    digits = "".join(ch for ch in style if ch.isdigit())
    return int(digits) if digits else 1


def _sections_from_text_blocks(
    text: str, page_number: int | None
) -> list[ParsedSection]:
    """Split a page's plain text into sections using simple heading heuristics.

    A line is treated as a heading when it is short, title-like, and not
    terminated by sentence punctuation. This keeps PDF structure without a
    fixed-size split.
    """
    sections: list[ParsedSection] = []
    current_heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        if buffer or current_heading:
            sections.append(
                ParsedSection(
                    heading=current_heading,
                    level=1 if current_heading else 0,
                    content="\n".join(buffer).strip(),
                    page_number=page_number,
                )
            )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _looks_like_heading(line):
            flush()
            buffer = []
            current_heading = line
        else:
            buffer.append(line)
    flush()
    if not sections:
        sections.append(
            ParsedSection(
                heading=None, level=0, content=text.strip(), page_number=page_number
            )
        )
    return sections


def _looks_like_heading(line: str) -> bool:
    """Heuristic: short, non-sentence lines are likely headings."""
    if len(line) > 80:
        return False
    if line.endswith((".", "!", "?", ",", ";", ":")):
        return False
    word_count = len(line.split())
    return 1 <= word_count <= 10
