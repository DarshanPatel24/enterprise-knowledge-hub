"""Audit service: high-level audit event emission.

Wraps the audit repository with intent-revealing methods for each governed
action category. Never logs secrets or full document contents.
"""

from __future__ import annotations

from app.domain import AuditAction
from app.repositories.audit_repository import AuditRepository


class AuditService:
    """Emits structured audit events for governed actions."""

    def __init__(self, audit_repository: AuditRepository) -> None:
        self._audit = audit_repository

    def log_search(
        self, user_id: int | None, query_summary: str, ip_address: str | None = None
    ) -> None:
        """Record a search action (query summary only, never full content)."""
        self._audit.log_event(
            action=AuditAction.SEARCH,
            resource_type="search",
            user_id=user_id,
            details=query_summary[:512],
            ip_address=ip_address,
        )

    def log_access(
        self, user_id: int | None, resource_id: str, ip_address: str | None = None
    ) -> None:
        """Record an access action against a specific resource."""
        self._audit.log_event(
            action=AuditAction.ACCESS,
            resource_type="document",
            user_id=user_id,
            resource_id=resource_id,
            ip_address=ip_address,
        )

    def log_ingest(self, user_id: int | None, document_id: str, details: str | None = None) -> None:
        """Record an ingestion action."""
        self._audit.log_event(
            action=AuditAction.INGEST,
            resource_type="document",
            user_id=user_id,
            resource_id=document_id,
            details=details,
        )

    def log_admin(
        self, user_id: int | None, resource_type: str, resource_id: str, details: str | None = None
    ) -> None:
        """Record an administrative action."""
        self._audit.log_event(
            action=AuditAction.ADMIN,
            resource_type=resource_type,
            user_id=user_id,
            resource_id=resource_id,
            details=details,
        )

    def log_crawl(
        self, user_id: int | None, source_id: str, details: str | None = None
    ) -> None:
        """Record a website crawl action against a source."""
        self._audit.log_event(
            action=AuditAction.CRAWL,
            resource_type="website_source",
            user_id=user_id,
            resource_id=source_id,
            details=details,
        )
