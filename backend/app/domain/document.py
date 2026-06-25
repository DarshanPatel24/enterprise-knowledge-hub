"""Document domain entity."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain import Classification, DocumentStatus, SourceType


@dataclass(frozen=True)
class Document:
    """A governed document record (system-of-record view).

    SQL Server is the source of truth for this entity; Qdrant holds only
    derived chunk vectors and retrieval metadata.
    """

    id: int
    title: str
    source_type: SourceType
    source_locator: str
    mime_type: str | None
    classification: Classification
    content_hash: str
    status: DocumentStatus
    embedding_model_version: str | None
    created_at: datetime
    modified_at: datetime
    indexed_at: datetime | None
