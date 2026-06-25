"""Chunk domain entity."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.domain import Classification


@dataclass(frozen=True)
class Chunk:
    """A hierarchical semantic chunk derived from a document.

    Carries lineage and security metadata required for grounded, secure
    retrieval. The same `id` is used as the stable identifier in Qdrant.
    """

    id: str
    document_id: int
    section_name: str | None
    page_number: int | None
    heading_path: str | None
    hierarchy_level: int
    parent_chunk_id: str | None
    content: str
    token_count: int
    classification: Classification
    acl_roles: tuple[str, ...] = field(default_factory=tuple)
    content_hash: str | None = None
    embedding_model_version: str | None = None
