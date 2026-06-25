"""Domain enums and shared value objects.

Pure domain layer: no framework imports. These values are the canonical
vocabulary used across services, repositories, and API schemas.
"""

from __future__ import annotations

from enum import Enum


class Classification(str, Enum):
    """Security classification levels for documents and chunks."""

    PUBLIC = "Public"
    INTERNAL = "Internal"
    CONFIDENTIAL = "Confidential"
    RESTRICTED = "Restricted"


class SourceType(str, Enum):
    """Origin of an ingested document."""

    FILE = "File"
    SHAREPOINT = "SharePoint"
    WEBSITE = "Website"
    UPLOAD = "Upload"


class DocumentStatus(str, Enum):
    """Lifecycle status of a document in the system of record."""

    PENDING = "Pending"
    PROCESSING = "Processing"
    INDEXED = "Indexed"
    FAILED = "Failed"
    DELETED = "Deleted"


class JobStatus(str, Enum):
    """Lifecycle status for processing and crawl jobs."""

    QUEUED = "Queued"
    RUNNING = "Running"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"


class AuditAction(str, Enum):
    """Auditable action categories."""

    SEARCH = "Search"
    ACCESS = "Access"
    INGEST = "Ingest"
    CRAWL = "Crawl"
    ADMIN = "Admin"
