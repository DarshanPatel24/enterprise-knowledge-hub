"""Unit tests for the audit service action mapping."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.domain import AuditAction
from app.services.security.audit_service import AuditService


def _service() -> tuple[AuditService, MagicMock]:
    repo = MagicMock()
    return AuditService(audit_repository=repo), repo


def test_log_search_emits_search_action_and_truncates() -> None:
    service, repo = _service()
    service.log_search(user_id=1, query_summary="x" * 1000)

    kwargs = repo.log_event.call_args.kwargs
    assert kwargs["action"] == AuditAction.SEARCH
    assert len(kwargs["details"]) == 512


def test_log_access_emits_access_action() -> None:
    service, repo = _service()
    service.log_access(user_id=1, resource_id="doc-1")

    kwargs = repo.log_event.call_args.kwargs
    assert kwargs["action"] == AuditAction.ACCESS
    assert kwargs["resource_id"] == "doc-1"


def test_log_ingest_emits_ingest_action() -> None:
    service, repo = _service()
    service.log_ingest(user_id=1, document_id="doc-2")

    assert repo.log_event.call_args.kwargs["action"] == AuditAction.INGEST


def test_log_admin_emits_admin_action() -> None:
    service, repo = _service()
    service.log_admin(user_id=1, resource_type="role", resource_id="r-1")

    kwargs = repo.log_event.call_args.kwargs
    assert kwargs["action"] == AuditAction.ADMIN
    assert kwargs["resource_type"] == "role"


def test_log_crawl_emits_crawl_action() -> None:
    service, repo = _service()
    service.log_crawl(user_id=1, source_id="s-1")

    assert repo.log_event.call_args.kwargs["action"] == AuditAction.CRAWL
