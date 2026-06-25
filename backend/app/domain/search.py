"""Search domain entities."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain import Classification, SourceType


@dataclass(frozen=True)
class SearchCandidate:
    """A retrieval candidate carrying content plus citation metadata.

    Produced by hybrid retrieval after security pre-filtering and rank fusion;
    consumed by reranking, context assembly, and citation packaging.
    """

    chunk_id: str
    document_id: int
    content: str
    score: float
    section_name: str | None
    page_number: int | None
    heading_path: str | None
    hierarchy_level: int
    parent_chunk_id: str | None
    classification: Classification
    title: str
    source_locator: str
    source_type: SourceType
