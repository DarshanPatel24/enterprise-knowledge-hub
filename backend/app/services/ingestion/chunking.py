"""Hierarchical semantic chunking.

Transforms a `ParsedDocument` into hierarchical `Chunk` entities that preserve
section, page, and heading lineage. Chunking is semantic (section-aware), not
fixed-size: long sections are split on paragraph boundaries while parent-child
relationships are retained for context expansion during retrieval.

Hierarchy levels:
- Level 0: one parent chunk per page/heading group (a structural anchor).
- Level 1: one chunk per parsed section, linked to its level-0 parent.
- Level 2: paragraph-boundary splits when a section exceeds the token budget,
  linked to their level-1 parent.
"""

from __future__ import annotations

import hashlib
import uuid

from app.domain import Classification
from app.domain.chunk import Chunk
from app.services.ingestion.document_parser import ParsedDocument, ParsedSection

# Stable namespace so chunk ids are deterministic across re-ingestion.
_CHUNK_NAMESPACE = uuid.UUID("8f0d4c2e-9b6a-4f1d-8c3a-2e1b7d6f5a40")


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _chunk_id(document_id: int, heading_path: str, content_hash: str) -> str:
    """Deterministic UUID id, valid as both a SQL key and a Qdrant point id."""
    key = f"{document_id}:{heading_path}:{content_hash}"
    return str(uuid.uuid5(_CHUNK_NAMESPACE, key))


def _token_count(text: str) -> int:
    """Approximate token count using whitespace word splitting."""
    return len(text.split())


class SemanticChunker:
    """Builds hierarchical semantic chunks from a parsed document."""

    def __init__(self, max_tokens_per_chunk: int = 512, parent_summary_tokens: int = 64) -> None:
        self._max_tokens = max_tokens_per_chunk
        self._parent_summary_tokens = parent_summary_tokens

    def chunk_document(
        self,
        parsed: ParsedDocument,
        *,
        document_id: int,
        classification: Classification,
        acl_roles: tuple[str, ...],
        embedding_model_version: str | None,
    ) -> list[Chunk]:
        """Produce the ordered list of chunks for a parsed document."""
        chunks: list[Chunk] = []
        for page in parsed.pages:
            if not page.sections:
                continue
            parent = self._build_parent_chunk(
                parsed=parsed,
                page_sections=page.sections,
                page_number=page.page_number,
                document_id=document_id,
                classification=classification,
                acl_roles=acl_roles,
                embedding_model_version=embedding_model_version,
            )
            chunks.append(parent)
            for section in page.sections:
                chunks.extend(
                    self._build_section_chunks(
                        section=section,
                        parent_id=parent.id,
                        parent_heading=parsed.title,
                        document_id=document_id,
                        classification=classification,
                        acl_roles=acl_roles,
                        embedding_model_version=embedding_model_version,
                    )
                )
        return chunks

    def _build_parent_chunk(
        self,
        *,
        parsed: ParsedDocument,
        page_sections: tuple[ParsedSection, ...],
        page_number: int | None,
        document_id: int,
        classification: Classification,
        acl_roles: tuple[str, ...],
        embedding_model_version: str | None,
    ) -> Chunk:
        heading = next((s.heading for s in page_sections if s.heading), parsed.title)
        summary_source = " ".join(s.content for s in page_sections if s.content)
        summary = " ".join(summary_source.split()[: self._parent_summary_tokens])
        content = f"{heading}\n{summary}".strip() if summary else heading
        heading_path = parsed.title if not heading else f"{parsed.title} > {heading}"
        content_hash = _content_hash(content)
        return Chunk(
            id=_chunk_id(document_id, heading_path, content_hash),
            document_id=document_id,
            section_name=heading,
            page_number=page_number,
            heading_path=heading_path,
            hierarchy_level=0,
            parent_chunk_id=None,
            content=content,
            token_count=_token_count(content),
            classification=classification,
            acl_roles=acl_roles,
            content_hash=content_hash,
            embedding_model_version=embedding_model_version,
        )

    def _build_section_chunks(
        self,
        *,
        section: ParsedSection,
        parent_id: str,
        parent_heading: str,
        document_id: int,
        classification: Classification,
        acl_roles: tuple[str, ...],
        embedding_model_version: str | None,
    ) -> list[Chunk]:
        heading = section.heading or parent_heading
        heading_path = (
            parent_heading
            if not section.heading
            else f"{parent_heading} > {section.heading}"
        )
        body = section.content.strip()
        if not body:
            return []

        # Level 1: the section as a single chunk when within budget.
        if _token_count(body) <= self._max_tokens:
            return [
                self._make_chunk(
                    content=body,
                    section_name=heading,
                    page_number=section.page_number,
                    heading_path=heading_path,
                    hierarchy_level=1,
                    parent_chunk_id=parent_id,
                    document_id=document_id,
                    classification=classification,
                    acl_roles=acl_roles,
                    embedding_model_version=embedding_model_version,
                )
            ]

        # Level 1 anchor + Level 2 paragraph splits for oversized sections.
        anchor_summary = " ".join(body.split()[: self._parent_summary_tokens])
        anchor = self._make_chunk(
            content=anchor_summary,
            section_name=heading,
            page_number=section.page_number,
            heading_path=heading_path,
            hierarchy_level=1,
            parent_chunk_id=parent_id,
            document_id=document_id,
            classification=classification,
            acl_roles=acl_roles,
            embedding_model_version=embedding_model_version,
        )
        result = [anchor]
        for piece in self._split_by_paragraph(body):
            result.append(
                self._make_chunk(
                    content=piece,
                    section_name=heading,
                    page_number=section.page_number,
                    heading_path=heading_path,
                    hierarchy_level=2,
                    parent_chunk_id=anchor.id,
                    document_id=document_id,
                    classification=classification,
                    acl_roles=acl_roles,
                    embedding_model_version=embedding_model_version,
                )
            )
        return result

    def _split_by_paragraph(self, text: str) -> list[str]:
        """Split text into chunks at paragraph boundaries within the budget."""
        paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
        pieces: list[str] = []
        current: list[str] = []
        current_tokens = 0
        for paragraph in paragraphs:
            para_tokens = _token_count(paragraph)
            if current and current_tokens + para_tokens > self._max_tokens:
                pieces.append("\n".join(current))
                current = []
                current_tokens = 0
            if para_tokens > self._max_tokens:
                # A single very long paragraph is split on word boundaries.
                pieces.extend(self._split_long_paragraph(paragraph))
                continue
            current.append(paragraph)
            current_tokens += para_tokens
        if current:
            pieces.append("\n".join(current))
        return pieces

    def _split_long_paragraph(self, paragraph: str) -> list[str]:
        words = paragraph.split()
        return [
            " ".join(words[i : i + self._max_tokens])
            for i in range(0, len(words), self._max_tokens)
        ]

    def _make_chunk(
        self,
        *,
        content: str,
        section_name: str | None,
        page_number: int | None,
        heading_path: str | None,
        hierarchy_level: int,
        parent_chunk_id: str | None,
        document_id: int,
        classification: Classification,
        acl_roles: tuple[str, ...],
        embedding_model_version: str | None,
    ) -> Chunk:
        content_hash = _content_hash(content)
        path_key = heading_path or section_name or ""
        return Chunk(
            id=_chunk_id(document_id, f"{path_key}:{hierarchy_level}", content_hash),
            document_id=document_id,
            section_name=section_name,
            page_number=page_number,
            heading_path=heading_path,
            hierarchy_level=hierarchy_level,
            parent_chunk_id=parent_chunk_id,
            content=content,
            token_count=_token_count(content),
            classification=classification,
            acl_roles=acl_roles,
            content_hash=content_hash,
            embedding_model_version=embedding_model_version,
        )
